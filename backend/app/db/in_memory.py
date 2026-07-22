"""Local deterministic implementation used by tests and direct Python development."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from app.db.seed_data import CUSTOMERS, ISSUES, ISSUE_UPDATES
from app.schemas.customer import Customer
from app.schemas.issue import Issue, IssueSummary, IssueUpdate
from app.schemas.next_action import NextAction


class NotFoundError(LookupError):
    pass


@dataclass
class InMemoryAcmeStore:
    customers: list[Customer] = field(default_factory=lambda: list(CUSTOMERS))
    issues: list[Issue] = field(default_factory=lambda: list(ISSUES))
    updates: list[IssueUpdate] = field(default_factory=lambda: list(ISSUE_UPDATES))
    next_actions: list[NextAction] = field(default_factory=list)
    audit_logs: list[dict[str, Any]] = field(default_factory=list)

    def lookup_customer(self, name_or_id: str) -> Customer:
        for customer in self.customers:
            if str(customer.id) == name_or_id or customer.name.lower() == name_or_id.lower():
                return customer
        raise NotFoundError("Customer not found")

    def open_issues(self, customer_id: int) -> list[Issue]:
        return [issue for issue in self.issues if issue.customer_id == customer_id and issue.status in {"open", "in_progress"}]

    def issue_summary(self, issue_id: int) -> IssueSummary:
        issue = next((item for item in self.issues if item.id == issue_id), None)
        if issue is None:
            raise NotFoundError("Issue not found")
        updates = [update for update in self.updates if update.issue_id == issue_id]
        latest = updates[-1].update_text if updates else f"Issue is {issue.status}."
        return IssueSummary(issue=issue, updates=updates, latest_status=latest)

    def update_issue(self, issue_id: int, status: str, update_text: str, updated_by: str) -> IssueSummary:
        for index, issue in enumerate(self.issues):
            if issue.id == issue_id:
                self.issues[index] = issue.model_copy(update={"status": status})
                update = IssueUpdate(id=len(self.updates) + 1, issue_id=issue_id, update_text=update_text, updated_by=updated_by, created_at=datetime.now(timezone.utc))
                self.updates.append(update)
                return self.issue_summary(issue_id)
        raise NotFoundError("Issue not found")

    def create_next_action(self, issue_id: int, recommendation: str, created_by: str) -> NextAction:
        self.issue_summary(issue_id)
        action = NextAction(id=len(self.next_actions) + 1, issue_id=issue_id, recommendation=recommendation, created_by=created_by)
        self.next_actions.append(action)
        return action

    def audit(self, actor: str, action: str, resource: str, request_id: Optional[str] = None) -> None:
        self.audit_logs.append({"actor": actor, "action": action, "resource": resource, "request_id": request_id, "at": datetime.now(timezone.utc).isoformat()})
