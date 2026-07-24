from app.auth.context import AuthContext
from app.policies.auth_policies import (
    can_create_next_action,
    can_read_customer,
    can_update_issue,
    can_review_approval,
)
from app.policies.tool_policies import can_invoke_tool
from app.agents.router import SkillRouter
from app.dev.defaults import default_runtime_configuration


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
    assert can_review_approval(admin)
    assert not can_review_approval(sales)


def test_tool_policy_matches_route_policy():
    sales = user("sales_user")
    support = user("support_user")
    admin = user("admin")

    assert can_invoke_tool(sales, "issue.summary")
    assert not can_invoke_tool(sales, "issue.update")
    assert can_invoke_tool(support, "issue.update")
    assert not can_invoke_tool(support, "next_action.create")
    assert can_invoke_tool(admin, "next_action.create")
    assert can_invoke_tool(admin, "approval.review")
    # Coarse policy permits the call; the gateway enforces creator/reviewer ownership.
    assert can_invoke_tool(sales, "approval.review")
    assert can_invoke_tool(sales, "approval.create")
    assert can_invoke_tool(sales, "skill_execution.start")
    assert not can_invoke_tool(admin, "unknown.tool")


def test_write_prompts_route_with_structured_arguments():
    router = SkillRouter(default_runtime_configuration())

    issue = router.route(
        "Update issue #2 to resolved with note: Customer confirmed recovery",
    )
    assert issue.skill_name == "issue_update"
    assert issue.arguments == {
        "issue_id": 2,
        "status": "resolved",
        "update_text": "Customer confirmed recovery",
    }

    next_action = router.route(
        "Create a next action for issue #2: Schedule the RCA review",
    )
    assert next_action.skill_name == "next_action_create"
    assert next_action.arguments == {
        "issue_id": 2,
        "recommendation": "Schedule the RCA review",
    }
