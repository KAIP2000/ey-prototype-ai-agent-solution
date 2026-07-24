from typing import Any

from app.auth.context import AuthContext
from app.schemas.skill import IssueTriageResult
from app.skills.base import SkillOutcome


class IssueTriageSkill:
    name = "issue_triage"

    def __init__(self, gateway: Any, llm: Any = None):
        self.gateway = gateway
        self.llm = llm

    async def execute(self, user: AuthContext, issue_id: int) -> SkillOutcome:
        issue = await self.gateway.invoke(user, "issue.lookup", issue_id=issue_id)
        summary = await self.gateway.invoke(user, "issue.summary", issue_id=issue_id)
        updates = await self.gateway.invoke(user, "issue.updates", issue_id=issue_id)
        next_actions = await self.gateway.invoke(user, "next_actions.lookup", issue_id=issue_id)
        if next_actions:
            recommendation = next_actions[-1].recommendation
        elif issue.priority in {"critical", "high"}:
            recommendation = "Assign a senior owner, confirm customer impact, and schedule the next update."
        else:
            recommendation = "Confirm an owner and document the next troubleshooting step."
        result = IssueTriageResult(
            summary=summary.model_copy(update={"updates": updates}),
            next_actions=next_actions,
            recommendation=recommendation,
            estimated_priority=issue.priority,
        )
        return SkillOutcome(
            result=result, citations=[f"issue:{issue.id}"],
            tool_calls=["issue.lookup", "issue.summary", "issue.updates", "next_actions.lookup"],
        )
