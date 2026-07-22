from app.auth.context import AuthContext
from app.policies.tool_policies import can_invoke_tool
from app.schemas.escalation import EscalationSummary
from app.skills.escalation import build_escalation_summary
from app.db.seed_data import CUSTOMERS, ISSUES


def test_evaluation_restricted_tool_never_reaches_mcp_surface():
    sales = AuthContext(subject="sales", username="sales.demo", roles=frozenset({"sales_user"}))
    assert not can_invoke_tool(sales, "issue.update")
    assert not can_invoke_tool(sales, "next_action.create")


def test_evaluation_client_x_escalation_is_grounded_and_schema_valid():
    result = build_escalation_summary(CUSTOMERS[0], [issue for issue in ISSUES if issue.customer_id == 1 and issue.status != "resolved"], [])
    assert isinstance(result, EscalationSummary)
    assert result.risk_level == "critical"
    assert "Client X" in result.executive_summary
