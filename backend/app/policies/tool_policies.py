"""Tool policy is intentionally separate so it cannot be bypassed by the agent."""

from app.auth.context import AuthContext
from app.policies.auth_policies import can_create_next_action, can_read_customer, can_update_issue

READ_TOOLS = frozenset({
    "customer.lookup", "contacts.lookup", "subscription.lookup", "products.lookup",
    "customer_products.lookup", "issues.open", "issue.lookup", "issue.summary",
    "issue.updates", "next_actions.lookup", "approval.lookup", "approvals.list",
})
ISSUE_WRITE_TOOLS = frozenset({"issue.update"})
NEXT_ACTION_WRITE_TOOLS = frozenset({"next_action.create"})
APPROVAL_CREATE_TOOLS = frozenset({"approval.create", "approval.edit"})
APPROVAL_REVIEW_TOOLS = frozenset({"approval.review"})
EXECUTION_TOOLS = frozenset({"skill_execution.start", "skill_execution.complete"})
ALL_TOOLS = (
    READ_TOOLS | ISSUE_WRITE_TOOLS | NEXT_ACTION_WRITE_TOOLS | APPROVAL_CREATE_TOOLS
    | APPROVAL_REVIEW_TOOLS | EXECUTION_TOOLS
)


def can_invoke_tool(user: AuthContext, tool_name: str) -> bool:
    if tool_name in READ_TOOLS | APPROVAL_CREATE_TOOLS | EXECUTION_TOOLS:
        return can_read_customer(user)
    if tool_name in ISSUE_WRITE_TOOLS:
        return can_update_issue(user)
    if tool_name in NEXT_ACTION_WRITE_TOOLS:
        return can_create_next_action(user)
    if tool_name in APPROVAL_REVIEW_TOOLS:
        # Resource-level authorization happens in the gateway: a creator may
        # decide their own request, while Operations/Admin may review any request.
        return can_read_customer(user)
    return False
