"""Deterministic demo fixtures; the matching SQL seed is used by PostgreSQL."""

from datetime import datetime, timezone

from app.schemas.customer import Customer
from app.schemas.issue import Issue, IssueUpdate

UTC = timezone.utc
CUSTOMERS = [
    Customer(id=1, name="Client X", account_tier="enterprise", owner="Avery Stone"),
    Customer(id=2, name="Client Y", account_tier="business", owner="Jordan Lee"),
    Customer(id=3, name="Client Z", account_tier="enterprise", owner="Morgan Reed"),
]
ISSUES = [
    Issue(id=1, customer_id=1, title="Billing invoice discrepancy", category="Billing", status="open", priority="high", created_at=datetime(2026, 7, 10, tzinfo=UTC)),
    Issue(id=2, customer_id=1, title="Regional service outage", category="Outage", status="in_progress", priority="critical", created_at=datetime(2026, 7, 12, tzinfo=UTC)),
    Issue(id=3, customer_id=2, title="Payment retry failure", category="Payment", status="open", priority="medium", created_at=datetime(2026, 7, 14, tzinfo=UTC)),
    Issue(id=4, customer_id=3, title="Contract renewal terms", category="Contract", status="open", priority="high", created_at=datetime(2026, 7, 8, tzinfo=UTC)),
    Issue(id=5, customer_id=3, title="Support response delay", category="Support", status="resolved", priority="low", created_at=datetime(2026, 7, 5, tzinfo=UTC)),
]
ISSUE_UPDATES = [
    IssueUpdate(id=1, issue_id=1, update_text="Finance is reconciling the invoice line items.", updated_by="support.demo", created_at=datetime(2026, 7, 11, tzinfo=UTC)),
    IssueUpdate(id=2, issue_id=2, update_text="Mitigation deployed; root-cause analysis remains open.", updated_by="support.demo", created_at=datetime(2026, 7, 13, tzinfo=UTC)),
    IssueUpdate(id=3, issue_id=3, update_text="Payment gateway logs requested from the customer.", updated_by="support.demo", created_at=datetime(2026, 7, 15, tzinfo=UTC)),
    IssueUpdate(id=4, issue_id=4, update_text="Legal review is awaiting the customer's redlines.", updated_by="admin.demo", created_at=datetime(2026, 7, 9, tzinfo=UTC)),
    IssueUpdate(id=5, issue_id=5, update_text="Response-time target restored and customer notified.", updated_by="support.demo", created_at=datetime(2026, 7, 6, tzinfo=UTC)),
]

