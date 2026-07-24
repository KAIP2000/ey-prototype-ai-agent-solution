from typing import Any

from app.auth.context import AuthContext
from app.schemas.issue import IssueSummary
from app.schemas.skill import IssueTriageResult
from app.skills.base import SkillOutcome


class IssueTriageSkill:
    name = "issue_triage"

    def __init__(self, gateway: Any, llm: Any = None):
        self.gateway = gateway
        self.llm = llm

    async def execute(self, user: AuthContext, issue_id: int) -> SkillOutcome:
        issue = await self.gateway.invoke(user, "issue.lookup", issue_id=issue_id)
        calls = ["issue.lookup"]
        planned = getattr(self.gateway, "selected_tools", None)

        if planned is None or "issue.summary" in planned:
            summary = await self.gateway.invoke(user, "issue.summary", issue_id=issue_id)
            calls.append("issue.summary")
        else:
            summary = IssueSummary(
                issue=issue,
                updates=[],
                latest_status=f"Issue is {issue.status}.",
            )

        if planned is None or "issue.updates" in planned:
            updates = await self.gateway.invoke(user, "issue.updates", issue_id=issue_id)
            calls.append("issue.updates")
            summary = summary.model_copy(update={
                "updates": updates,
                "latest_status": (
                    updates[-1].update_text if updates else summary.latest_status
                ),
            })

        if planned is None or "next_actions.lookup" in planned:
            next_actions = await self.gateway.invoke(
                user, "next_actions.lookup", issue_id=issue_id,
            )
            calls.append("next_actions.lookup")
        else:
            next_actions = []
        if next_actions:
            recommendation = next_actions[-1].recommendation
        elif issue.priority in {"critical", "high"}:
            recommendation = "Assign a senior owner, confirm customer impact, and schedule the next update."
        else:
            recommendation = "Confirm an owner and document the next troubleshooting step."
        result = IssueTriageResult(
            summary=summary,
            next_actions=next_actions,
            recommendation=recommendation,
            estimated_priority=issue.priority,
        )
        return SkillOutcome(
            result=result, citations=[f"issue:{issue.id}"],
            tool_calls=calls,
        )
