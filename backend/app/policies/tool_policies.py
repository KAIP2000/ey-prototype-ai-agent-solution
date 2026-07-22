"""Tool policy is intentionally separate so it cannot be bypassed by the agent."""

from app.auth.context import AuthContext
from app.policies.auth_policies import (
    can_create_next_action,
    can_read_customer,
    can_update_issue,
)

READ_TOOLS = frozenset({"customer.lookup", "issues.open", "issue.summary"})
ISSUE_WRITE_TOOLS = frozenset({"issue.update"})
NEXT_ACTION_WRITE_TOOLS = frozenset({"next_action.create"})
ALL_TOOLS = READ_TOOLS | ISSUE_WRITE_TOOLS | NEXT_ACTION_WRITE_TOOLS


def can_invoke_tool(user: AuthContext, tool_name: str) -> bool:
    if tool_name in READ_TOOLS:
        return can_read_customer(user)
    if tool_name in ISSUE_WRITE_TOOLS:
        return can_update_issue(user)
    if tool_name in NEXT_ACTION_WRITE_TOOLS:
        return can_create_next_action(user)
    return False

