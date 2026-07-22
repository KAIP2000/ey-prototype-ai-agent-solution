"""Agent runtime adapter. Tool dispatch stays bounded at the gateway policy boundary."""

import re
from typing import Optional

from app.auth.context import AuthContext
from app.agents.gemini import GeminiProvider
from app.memory.session_memory import SessionMemory
from app.observability.langsmith import LangSmithTracer
from app.schemas.chat import ChatRequest, ChatResponse
from app.skills.escalation import build_escalation_summary
from app.tools.gateway import AcmeToolGateway
from app.observability.tracing import trace_id


class AcmeAgent:
    """Bounded runtime adapter for Microsoft Agent Framework tool orchestration.

    The Agent Framework package is the runtime dependency for production extension;
    this v1 adapter deliberately owns deterministic routing so every tool call remains
    auditable and policy-checked before a model can request it.
    """
    def __init__(self, gateway: AcmeToolGateway, memory: Optional[SessionMemory] = None, llm: Optional[GeminiProvider] = None, tracer: Optional[LangSmithTracer] = None):
        self.gateway = gateway
        self.memory = memory or SessionMemory()
        self.llm = llm or GeminiProvider()
        self.tracer = tracer or LangSmithTracer()

    async def chat(self, user: AuthContext, request: ChatRequest) -> ChatResponse:
        trace = trace_id()
        customer_name = request.customer_context or self._customer_from_message(request.message)
        if not customer_name:
            result = ChatResponse(answer="Please name Client X, Client Y, or Client Z so I can look up the account.", trace_id=trace, allowed_actions=self.allowed_actions(user))
            await self.memory.append(request.session_id, {"message": request.message, "tool_calls": []})
            self.tracer.record(trace, "acme_chat", {"message": request.message}, result.model_dump())
            return result
        customer = await self.gateway.invoke(user, "customer.lookup", name_or_id=customer_name)
        issues = await self.gateway.invoke(user, "issues.open", customer_id=customer.id)
        calls = ["customer.lookup", "issues.open"]
        citations = [f"customer:{customer.id}", *[f"issue:{issue.id}" for issue in issues]]
        if "escalat" in request.message.lower():
            summaries = [await self.gateway.invoke(user, "issue.summary", issue_id=issue.id) for issue in issues]
            calls.extend("issue.summary" for _ in summaries)
            result = build_escalation_summary(customer, issues, summaries)
            answer = result.model_dump_json()
        elif issues:
            answer = f"{customer.name} has {len(issues)} open issue(s): " + ", ".join(f"#{issue.id} {issue.title} ({issue.priority})" for issue in issues) + "."
            if self.llm.api_key:
                grounded_context = "\n".join(f"Issue #{issue.id}: {issue.title}; {issue.status}; {issue.priority}" for issue in issues)
                answer = await self.llm.generate(f"Give a brief customer-operations response using only these records for {customer.name}:\n{grounded_context}")
        else:
            answer = f"{customer.name} has no open issues."
        await self.gateway.audit(user, "chat", request.session_id)
        await self.memory.append(request.session_id, {"message": request.message, "customer": customer.name, "tool_calls": calls, "citations": citations})
        response = ChatResponse(answer=answer, citations=citations, tool_calls=calls, trace_id=trace, allowed_actions=self.allowed_actions(user))
        self.tracer.record(trace, "acme_chat", {"message": request.message, "session_id": request.session_id}, response.model_dump())
        return response

    @staticmethod
    def _customer_from_message(message: str) -> Optional[str]:
        found = re.search(r"client\s+[xyz]", message, re.IGNORECASE)
        return found.group(0).title() if found else None

    @staticmethod
    def allowed_actions(user: AuthContext) -> list[str]:
        from app.policies.auth_policies import can_create_next_action, can_update_issue
        actions = ["read_customer"]
        if can_update_issue(user): actions.append("update_issue")
        if can_create_next_action(user): actions.append("create_next_action")
        return actions
