"""LLM-routed agent with bounded, audited tool orchestration."""

import json
from typing import TYPE_CHECKING, Any, Optional
from urllib.parse import quote

from app.agents.gemini import GeminiProvider
from app.agents.router import SkillRouter
from app.agents.tool_selector import LLMToolSelector
from app.auth.context import AuthContext
from app.memory.session_memory import SessionMemory
from app.observability.langsmith import LangSmithTracer
from app.observability.tracing import trace_id
from app.policies.auth_policies import can_review_approval
from app.schemas.chat import ChatRequest, ChatResponse
from app.skills import (
    Customer360Skill, CustomerEscalationSummarySkill, CustomerHealthCheckSkill,
    CustomerOutreachApprovalSkill, EscalationApprovalSkill, ExecutiveBriefingSkill,
    IssueTriageSkill, IssueUpdateSkill, NextActionCreateSkill,
)
from app.skills.base import SkillExecutionService

if TYPE_CHECKING:
    from app.schemas.dev_config import RuntimeConfiguration


class AcmeAgent:
    """Select and run reusable workflows behind the gateway policy boundary."""

    def __init__(
        self, gateway: Any, memory: Optional[SessionMemory] = None,
        llm: Optional[GeminiProvider] = None, tracer: Optional[LangSmithTracer] = None,
        runtime_config: Optional["RuntimeConfiguration"] = None,
    ):
        self.gateway = gateway
        self.memory = memory or SessionMemory()
        self.llm = llm or GeminiProvider()
        self.tracer = tracer or LangSmithTracer()
        self.runtime_config = runtime_config
        self.selector = LLMToolSelector(self.llm, runtime_config)
        self.last_decision = None
        self.executor = SkillExecutionService(gateway, self.tracer)

    def _skills(self, selected_tools: list[str]) -> dict[str, Any]:
        def scoped(skill_name: str) -> Any:
            if hasattr(self.gateway, "for_skill"):
                return self.gateway.for_skill(skill_name, selected_tools)
            return self.gateway

        return {
            "customer_escalation_summary": CustomerEscalationSummarySkill(
                scoped("customer_escalation_summary"), self.llm,
            ),
            "customer_360": Customer360Skill(scoped("customer_360"), self.llm),
            "executive_briefing": ExecutiveBriefingSkill(
                scoped("executive_briefing"), self.llm,
            ),
            "customer_health_check": CustomerHealthCheckSkill(
                scoped("customer_health_check"), self.llm,
            ),
            "issue_triage": IssueTriageSkill(scoped("issue_triage"), self.llm),
            "issue_update": IssueUpdateSkill(scoped("issue_update")),
            "next_action_create": NextActionCreateSkill(scoped("next_action_create")),
            "customer_outreach_approval": CustomerOutreachApprovalSkill(
                scoped("customer_outreach_approval"), self.llm,
            ),
            "escalation_approval": EscalationApprovalSkill(
                scoped("escalation_approval"), self.llm,
            ),
        }

    async def chat(self, user: AuthContext, request: ChatRequest) -> ChatResponse:
        memory_session_id = self._memory_session_id(user, request.session_id)
        history = await self.memory.recent(memory_session_id)
        previous_customer = self._customer_from_history(history)
        decision = await self.selector.select(
            request.message, request.customer_context, previous_customer,
        )
        self.last_decision = decision
        intent = decision.skill_name
        skills = self._skills(decision.selected_tools)
        issue_id = decision.arguments.get("issue_id")
        customer_name = decision.arguments.get("customer_name")

        if intent == "issue_update":
            if issue_id is None:
                return self._guidance(
                    "Please include an issue ID, for example “Update issue #2 to resolved "
                    "with note: Customer confirmed recovery.”",
                )
            status = decision.arguments.get("status")
            if not status:
                return self._guidance(
                    "Please include the new status: open, in progress, resolved, or closed.",
                )
            update_text = decision.arguments.get("update_text")
            if not update_text:
                return self._guidance(
                    "Please include an update note explaining the status change.",
                )
            input_data = {
                "issue_id": issue_id, "status": status, "update_text": update_text,
            }
            run = await self.executor.run(
                user, intent, input_data,
                lambda: skills[intent].execute(
                    user, issue_id, status, update_text,
                ),
            )
        elif intent == "next_action_create":
            if issue_id is None:
                return self._guidance(
                    "Please include an issue ID and recommendation, for example “Create a "
                    "next action for issue #2: Schedule the RCA review.”",
                )
            recommendation = decision.arguments.get("recommendation")
            if not recommendation:
                return self._guidance(
                    "Please include the recommended next action after the issue ID.",
                )
            input_data = {
                "issue_id": issue_id, "recommendation": recommendation,
            }
            run = await self.executor.run(
                user, intent, input_data,
                lambda: skills[intent].execute(
                    user, issue_id, recommendation,
                ),
            )
        elif intent == "issue_triage":
            if issue_id is None:
                return self._guidance("Please include an issue ID, for example “Triage issue #2.”")
            input_data = {"issue_id": issue_id}
            run = await self.executor.run(
                user, intent, input_data,
                lambda: skills[intent].execute(user, issue_id),
            )
        elif intent:
            if not customer_name:
                return self._guidance("Please provide a customer name so I can run that skill.")
            input_data: dict[str, Any] = {"customer_name": customer_name}
            if intent == "customer_outreach_approval":
                topic = decision.arguments.get("topic", "current account status")
                if not topic:
                    return self._guidance("Please include an outreach topic.")
                input_data["topic"] = topic
                operation = lambda: skills[intent].execute(user, customer_name, topic)
            else:
                operation = lambda: skills[intent].execute(user, customer_name)
            run = await self.executor.run(user, intent, input_data, operation)
        else:
            return await self._open_issue_response(
                user, request, customer_name, memory_session_id,
            )

        approval = run.result.get("approval") if isinstance(run.result, dict) else None
        answer = await self._answer_for_run(run.skill_name, run.result)
        await self.gateway.audit(user, "chat", request.session_id)
        await self.memory.append(memory_session_id, {
            "message": request.message, "customer": customer_name, "skill_name": run.skill_name,
            "planned_tools": decision.selected_tools, "tool_calls": run.tool_calls,
            "citations": run.citations, "execution_id": run.execution_id,
            "trace_id": run.trace_id, "answer": answer,
        })
        return ChatResponse(
            answer=answer, citations=run.citations,
            planned_tools=decision.selected_tools, tool_calls=run.tool_calls,
            trace_id=run.trace_id, allowed_actions=self.allowed_actions(user),
            skill_name=run.skill_name, structured_result=run.result,
            execution_id=run.execution_id, duration_ms=run.duration_ms, approval=approval,
        )

    async def _open_issue_response(
        self, user: AuthContext, request: ChatRequest, customer_name: str | None,
        memory_session_id: str,
    ) -> ChatResponse:
        trace = trace_id()
        if not customer_name:
            return self._guidance("Please provide a customer name or ask for one of the available skills.")
        customer = await self.gateway.invoke(user, "customer.lookup", name_or_id=customer_name)
        issues = await self.gateway.invoke(user, "issues.open", customer_id=customer.id)
        calls = ["customer.lookup", "issues.open"]
        citations = [f"customer:{customer.id}", *[f"issue:{issue.id}" for issue in issues]]
        answer = (
            f"{customer.name} has {len(issues)} open issue(s): "
            + ", ".join(f"#{issue.id} {issue.title} ({issue.priority})" for issue in issues) + "."
            if issues else f"{customer.name} has no open issues."
        )
        await self.gateway.audit(user, "chat", request.session_id)
        await self.memory.append(memory_session_id, {
            "message": request.message, "customer": customer.name,
            "tool_calls": calls, "citations": citations, "answer": answer,
        })
        response = ChatResponse(
            answer=answer, citations=citations,
            planned_tools=self.last_decision.selected_tools if self.last_decision else calls,
            tool_calls=calls, trace_id=trace,
            allowed_actions=self.allowed_actions(user),
        )
        self.tracer.record(trace, "acme_chat", {"message": request.message}, response.model_dump(mode="json"))
        return response

    def _guidance(self, answer: str) -> ChatResponse:
        return ChatResponse(answer=answer, trace_id=trace_id())

    def _intent(self, message: str) -> str | None:
        return SkillRouter(self.runtime_config).route(message).skill_name

    @staticmethod
    def _customer_from_message(message: str) -> Optional[str]:
        return SkillRouter.customer_from_message(message)

    @staticmethod
    def _customer_from_history(history: list[dict[str, Any]]) -> str | None:
        for item in reversed(history):
            customer = item.get("customer")
            if isinstance(customer, str) and customer:
                return customer
        return None

    @staticmethod
    def _memory_session_id(user: AuthContext, session_id: str) -> str:
        return f"{quote(user.subject, safe='')}:{quote(session_id, safe='')}"

    @staticmethod
    def _issue_id(message: str) -> int | None:
        return SkillRouter().route(message).arguments.get("issue_id")

    @staticmethod
    def _outreach_topic(message: str) -> str:
        return SkillRouter.outreach_topic(message)

    @staticmethod
    def _answer_for(skill_name: str, result: dict[str, Any]) -> str:
        if skill_name == "customer_health_check":
            return (
                f"Health score: {result['score']}/100 ({result['classification'].title()}). "
                f"{result['recommendation']}"
            )
        if skill_name in {"customer_outreach_approval", "escalation_approval"}:
            approval = result.get("approval", {})
            payload = approval.get("payload", {}) if isinstance(approval, dict) else {}
            if skill_name == "customer_outreach_approval":
                return (
                    f"{result['summary']}\n\n"
                    f"Recipient: {payload.get('to') or 'Not available'}\n"
                    f"Subject: {payload.get('subject') or 'Not available'}\n"
                    f"ARR: ${float(payload.get('arr_usd', 0)):,.2f}\n"
                    f"Health: {payload.get('health_score', 'N/A')}/100 "
                    f"({str(payload.get('health_classification', 'unknown')).title()})\n"
                    f"Open issues: {payload.get('open_issue_count', 0)}\n"
                    f"Next step: {payload.get('recommended_next_steps', 'Review and approve the draft.')}"
                )
            plan = payload.get("plan", [])
            plan_text = "\n".join(f"- {item}" for item in plan) if isinstance(plan, list) else str(plan)
            return (
                f"{result['summary']}\n\n"
                f"Risk level: {str(payload.get('risk_level', 'unknown')).title()}\n"
                f"ARR: ${float(payload.get('arr_usd', 0)):,.2f}\n"
                f"Active issues: {len(payload.get('active_issue_ids', []))}\n"
                f"Proposed actions:\n{plan_text}"
            )
        if skill_name == "customer_escalation_summary":
            missing = result.get("missing_information", [])
            missing_text = ", ".join(missing) if missing else "None"
            return (
                f"{result['executive_summary']}\n\n"
                f"Risk level: {str(result['risk_level']).title()}\n"
                f"Recommended next action: {result['recommended_next_action']}\n"
                f"Missing information: {missing_text}"
            )
        return json.dumps(result, indent=2)

    async def _answer_for_run(
        self, skill_name: str, result: dict[str, Any],
    ) -> str:
        fallback = self._answer_for(skill_name, result)
        if (
            self.runtime_config is None or not self.runtime_config.model.enabled
            or not self.llm.api_key
        ):
            return fallback
        skill = self.runtime_config.skills.get(skill_name)
        if skill is None:
            return fallback
        template = (
            skill.prompt_template
            or self.runtime_config.prompts.skill_templates.get(skill_name, "")
        )
        if not template:
            return fallback
        grounded = json.dumps(result, indent=2, default=str)
        prompt = (
            f"{self.runtime_config.prompts.global_system}\n\n"
            f"{template.replace('{result}', grounded)}"
        )
        try:
            answer = await self.llm.generate(prompt)
            return answer.strip() or fallback
        except Exception:
            return fallback

    @staticmethod
    def allowed_actions(user: AuthContext) -> list[str]:
        from app.policies.auth_policies import can_create_next_action, can_update_issue
        actions = ["read_customer", "run_skills", "create_approval"]
        if can_update_issue(user):
            actions.append("update_issue")
        if can_create_next_action(user):
            actions.append("create_next_action")
        if can_review_approval(user):
            actions.append("review_approval")
        if "admin" in user.roles:
            actions.append("manage_dev_config")
        return actions
