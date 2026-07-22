from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.escalation import EscalationSummary
from app.schemas.issue import Issue, IssueUpdate, IssueSummary


def test_chat_response_has_required_agent_contract():
    result = ChatResponse(answer="Hello", trace_id="trace-1")
    assert result.citations == []
    assert result.allowed_actions == []


def test_escalation_output_is_fixed_and_validated():
    output = EscalationSummary(
        executive_summary="Client X has a critical active outage.",
        risk_level="critical",
        recommended_next_action="Escalate to incident commander.",
        missing_information=["Customer impact count"],
    )
    assert output.risk_level == "critical"
    with pytest.raises(ValidationError):
        EscalationSummary(executive_summary="x", risk_level="urgent", recommended_next_action="y", missing_information=[])


def test_issue_summary_exposes_raw_updates_and_latest_status():
    issue = Issue(id=1, customer_id=1, title="Example", category="Billing", status="open", priority="high", created_at=datetime.now(timezone.utc))
    update = IssueUpdate(id=1, issue_id=1, update_text="Investigating", updated_by="demo", created_at=datetime.now(timezone.utc))
    assert IssueSummary(issue=issue, updates=[update], latest_status="Investigating").updates[0].update_text == "Investigating"
    with pytest.raises(ValidationError):
        ChatRequest(session_id="", message="hello")
