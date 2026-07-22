from app.auth.context import AuthContext
from app.policies.auth_policies import (
    can_create_next_action,
    can_read_customer,
    can_update_issue,
)
from app.policies.tool_policies import can_invoke_tool


def user(*roles: str) -> AuthContext:
    return AuthContext(subject="user-1", username="demo", roles=frozenset(roles))


def test_role_matrix_is_enforced_at_policy_boundary():
    sales = user("sales_user")
    support = user("support_user")
    admin = user("admin")

    assert can_read_customer(sales)
    assert not can_update_issue(sales)
    assert not can_create_next_action(sales)
    assert can_update_issue(support)
    assert not can_create_next_action(support)
    assert can_create_next_action(admin)


def test_tool_policy_matches_route_policy():
    sales = user("sales_user")
    support = user("support_user")
    admin = user("admin")

    assert can_invoke_tool(sales, "issue.summary")
    assert not can_invoke_tool(sales, "issue.update")
    assert can_invoke_tool(support, "issue.update")
    assert not can_invoke_tool(support, "next_action.create")
    assert can_invoke_tool(admin, "next_action.create")
    assert not can_invoke_tool(admin, "unknown.tool")

