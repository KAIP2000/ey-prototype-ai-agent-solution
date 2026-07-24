"""Schema-constrained LLM selection of the next reusable workflow and tool path."""

import json
from typing import Any

from pydantic import BaseModel, Field

from app.agents.router import RouterDecision, SkillRouter
from app.schemas.dev_config import RuntimeConfiguration


class ModelRoutingArguments(BaseModel):
    customer_name: str | None = Field(default=None, max_length=200)
    issue_id: int | None = Field(default=None, ge=1)
    status: str | None = Field(default=None, max_length=40)
    update_text: str | None = Field(default=None, max_length=8000)
    recommendation: str | None = Field(default=None, max_length=8000)
    topic: str | None = Field(default=None, max_length=1000)


class ModelRoutingDecision(BaseModel):
    skill_name: str | None = Field(
        default=None,
        description=(
            "The reusable workflow to invoke. Use null only for a basic request to list "
            "a customer's open issues."
        ),
    )
    arguments: ModelRoutingArguments = Field(default_factory=ModelRoutingArguments)
    selected_tools: list[str] = Field(
        default_factory=list,
        description=(
            "The exact MCP capabilities the agent plans to use. Select only tools "
            "advertised for the chosen workflow and include no unnecessary tools."
        ),
    )
    reason: str = Field(default="", max_length=1000)


class LLMToolSelector:
    """Ask the configured model to choose a bounded workflow and validate its decision."""

    def __init__(
        self, llm: Any, configuration: RuntimeConfiguration | None,
        deterministic_router: SkillRouter | None = None,
    ):
        self.llm = llm
        self.configuration = configuration
        self.deterministic_router = deterministic_router or SkillRouter(configuration)

    async def select(
        self, message: str, customer_context: str | None = None,
        previous_customer: str | None = None,
    ) -> RouterDecision:
        # No-key mode is intentionally limited to local demos/tests. Once the runtime
        # model is enabled, provider failures propagate rather than bypassing LLM routing.
        if (
            self.configuration is None
            or not self.configuration.model.enabled
        ):
            decision = self.deterministic_router.route(
                message, customer_context, previous_customer,
            )
            return decision.model_copy(
                update={"selected_tools": self._deterministic_tools(decision.skill_name)},
            )
        if not getattr(self.llm, "api_key", None):
            raise RuntimeError(
                "The enabled model requires its configured API key for tool selection",
            )

        enabled_skills = {
            name: skill for name, skill in self.configuration.skills.items()
            if skill.enabled
        }
        catalog = [
            {
                "skill_name": name,
                "description": skill.description,
                "allowed_tools": [
                    tool for tool in skill.allowed_tools
                    if tool in self.configuration.tools
                    and self.configuration.tools[tool].enabled
                ],
            }
            for name, skill in enabled_skills.items()
        ]
        prompt = (
            f"{self.configuration.prompts.global_system}\n\n"
            "You are the tool-selection agent. Decide which single reusable workflow "
            "should handle the user's request and explicitly select the MCP tools needed "
            "to complete it. The workflow's allowed_tools are the only tools it can invoke; "
            "authorization is enforced separately. Select the smallest sufficient tool set, "
            "do not select unrelated tools, and do not answer the business question. Return "
            "only a decision matching the supplied JSON schema.\n\n"
            "Use skill_name=null only when the user is simply asking to list open issues; "
            "for that request select customer.lookup and issues.open. For issue triage, "
            "select issue.lookup plus issue.summary or issue.updates; select "
            "next_actions.lookup only when existing actions would improve the answer. Extract "
            "only arguments supported by the selected workflow. Do not invent customer "
            "names, issue IDs, status changes, notes, or requested recommendations.\n\n"
            f"Available workflows:\n{json.dumps(catalog, indent=2)}\n\n"
            f"Explicit customer context: {customer_context or 'none'}\n"
            f"Most recent session customer: {previous_customer or 'none'}\n"
            f"User request: {message}"
        )
        raw = await self.llm.generate_json(
            prompt, ModelRoutingDecision.model_json_schema(),
        )
        model_decision = ModelRoutingDecision.model_validate(raw)
        if (
            model_decision.skill_name is not None
            and model_decision.skill_name not in enabled_skills
        ):
            raise ValueError(
                f"Model selected an unavailable workflow: {model_decision.skill_name}",
            )
        selected_tools = self._validate_tool_plan(
            model_decision.skill_name,
            model_decision.selected_tools,
            enabled_skills,
        )

        arguments = model_decision.arguments.model_dump(exclude_none=True)
        customer = (
            arguments.get("customer_name") or customer_context or previous_customer
        )
        if customer:
            arguments["customer_name"] = customer
        arguments = self._arguments_for(model_decision.skill_name, arguments)
        return RouterDecision(
            skill_name=model_decision.skill_name,
            arguments=arguments,
            selected_tools=selected_tools,
            reason=model_decision.reason or "model_selected",
        )

    def _deterministic_tools(self, skill_name: str | None) -> list[str]:
        if skill_name is None:
            return ["customer.lookup", "issues.open"]
        if self.configuration is None:
            return []
        skill = self.configuration.skills.get(skill_name)
        if skill is None:
            return []
        return [
            name for name in skill.allowed_tools
            if name in self.configuration.tools
            and self.configuration.tools[name].enabled
        ]

    def _validate_tool_plan(
        self,
        skill_name: str | None,
        selected_tools: list[str],
        enabled_skills: dict[str, Any],
    ) -> list[str]:
        if len(selected_tools) != len(set(selected_tools)):
            raise ValueError("Model tool plan contains duplicate tools")
        if skill_name is None:
            allowed = {"customer.lookup", "issues.open"}
            required = allowed
        else:
            workflow_allowed = set(enabled_skills[skill_name].allowed_tools)
            allowed = {
                name for name in workflow_allowed
                if name in self.configuration.tools
                and self.configuration.tools[name].enabled
            }
            required = (
                {"issue.lookup"} if skill_name == "issue_triage" else allowed
            )
        workflow_allowed = (
            {"customer.lookup", "issues.open"}
            if skill_name is None
            else set(enabled_skills[skill_name].allowed_tools)
        )
        unknown = set(selected_tools).difference(workflow_allowed)
        if unknown:
            raise ValueError(
                f"Model selected tools outside the workflow allowlist: {sorted(unknown)}",
            )
        disabled = {
            name for name in selected_tools
            if name not in self.configuration.tools
            or not self.configuration.tools[name].enabled
        }
        if disabled:
            raise ValueError(f"Model selected disabled tools: {sorted(disabled)}")
        missing = required.difference(selected_tools)
        if missing:
            raise ValueError(f"Model tool plan is missing required tools: {sorted(missing)}")
        if (
            skill_name == "issue_triage"
            and not {"issue.summary", "issue.updates"}.intersection(selected_tools)
        ):
            raise ValueError(
                "Issue triage requires issue.summary or issue.updates",
            )
        return selected_tools

    @staticmethod
    def _arguments_for(
        skill_name: str | None, arguments: dict[str, Any],
    ) -> dict[str, Any]:
        allowed = {
            None: {"customer_name"},
            "issue_triage": {"issue_id"},
            "issue_update": {"issue_id", "status", "update_text"},
            "next_action_create": {"issue_id", "recommendation"},
            "customer_outreach_approval": {"customer_name", "topic"},
        }
        permitted = allowed.get(skill_name, {"customer_name"})
        return {key: value for key, value in arguments.items() if key in permitted}
