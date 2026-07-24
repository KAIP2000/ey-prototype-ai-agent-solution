"""Deterministic demo fixtures; the matching SQL seed is used by PostgreSQL."""

from datetime import date, datetime, timezone
from decimal import Decimal

from app.schemas.account import CustomerContact, CustomerProduct, Product, Subscription
from app.schemas.customer import Customer
from app.schemas.issue import Issue, IssueUpdate
from app.schemas.next_action import NextAction

UTC = timezone.utc
CUSTOMERS = [
    Customer(id=1, name="Client X", account_tier="Enterprise", owner="Avery Stone"),
    Customer(id=2, name="Client Y", account_tier="Pro", owner="Jordan Lee"),
    Customer(id=3, name="Client Z", account_tier="Enterprise", owner="Morgan Reed"),
]
CONTACTS = [
    CustomerContact(id=1, customer_id=1, name="Jane Smith", email="jane.smith@clientx.example", role="CTO", is_primary=True),
    CustomerContact(id=2, customer_id=1, name="Priya Patel", email="priya.patel@clientx.example", role="Procurement", is_primary=False),
    CustomerContact(id=3, customer_id=2, name="Luis Romero", email="luis.romero@clienty.example", role="Lead Admin", is_primary=True),
    CustomerContact(id=4, customer_id=3, name="Nora Chen", email="nora.chen@clientz.example", role="VP Engineering", is_primary=False),
]
SUBSCRIPTIONS = [
    Subscription(id=1, customer_id=1, arr_usd=Decimal("450000.00"), renewal_date=date(2026, 8, 7), churn_risk="medium"),
    Subscription(id=2, customer_id=2, arr_usd=Decimal("180000.00"), renewal_date=date(2027, 1, 15), churn_risk="low"),
    Subscription(id=3, customer_id=3, arr_usd=Decimal("300000.00"), renewal_date=date(2026, 9, 30), churn_risk="high"),
]
PRODUCTS = [
    Product(id=1, name="Billing API", category="Billing API", current_version="3.4"),
    Product(id=2, name="Cloud Infrastructure", category="Cloud Infrastructure", current_version="2026.7"),
    Product(id=3, name="Payments Gateway", category="Payments", current_version="5.2"),
]
CUSTOMER_PRODUCTS = [
    CustomerProduct(id=1, customer_id=1, product_id=1, environment="production", sla_tier="platinum_24x7", product=PRODUCTS[0]),
    CustomerProduct(id=2, customer_id=1, product_id=2, environment="production", sla_tier="gold", product=PRODUCTS[1]),
    CustomerProduct(id=3, customer_id=2, product_id=3, environment="production", sla_tier="standard", product=PRODUCTS[2]),
    CustomerProduct(id=4, customer_id=3, product_id=2, environment="production", sla_tier="platinum_24x7", product=PRODUCTS[1]),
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
NEXT_ACTIONS = [
    NextAction(id=1, issue_id=2, recommendation="Assign a senior reliability engineer and publish the RCA timeline.", created_by="operations.demo", created_at=datetime(2026, 7, 13, 12, tzinfo=UTC)),
]
