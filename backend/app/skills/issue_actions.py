from typing import Any

from app.auth.context import AuthContext
from app.skills.base import SkillOutcome


class IssueUpdateSkill:
    name = "issue_update"

    def __init__(self, gateway: Any):
        self.gateway = gateway

    async def execute(
        self, user: AuthContext, issue_id: int, status: str, update_text: str,
    ) -> SkillOutcome:
        result = await self.gateway.invoke(
            user,
            "issue.update",
            issue_id=issue_id,
            status=status,
            update_text=update_text,
        )
        return SkillOutcome(
            result=result,
            citations=[f"issue:{issue_id}"],
            tool_calls=["issue.update"],
        )


class NextActionCreateSkill:
    name = "next_action_create"

    def __init__(self, gateway: Any):
        self.gateway = gateway

    async def execute(
        self, user: AuthContext, issue_id: int, recommendation: str,
    ) -> SkillOutcome:
        result = await self.gateway.invoke(
            user,
            "next_action.create",
            issue_id=issue_id,
            recommendation=recommendation,
        )
        return SkillOutcome(
            result=result,
            citations=[f"issue:{issue_id}"],
            tool_calls=["next_action.create"],
        )
