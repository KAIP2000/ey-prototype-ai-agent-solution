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
            return self.deterministic_router.route(
                message, customer_context, previous_customer,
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
            "should handle the user's request. The workflow's allowed_tools are the only "
            "tools it can invoke; authorization is enforced separately. Do not answer the "
            "business question. Return only a decision matching the supplied JSON schema.\n\n"
            "Use skill_name=null only when the user is simply asking to list open issues; "
            "that bounded path invokes customer.lookup followed by issues.open. Extract "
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
            reason=model_decision.reason or "model_selected",
        )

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
