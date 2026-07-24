"""Local deterministic implementation used by tests and direct Python development."""

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from app.db.seed_data import (
    CONTACTS, CUSTOMER_PRODUCTS, CUSTOMERS, ISSUES, ISSUE_UPDATES, NEXT_ACTIONS,
    PRODUCTS, SUBSCRIPTIONS,
)
from app.schemas.account import CustomerContact, CustomerProduct, Product, Subscription
from app.schemas.approval import ApprovalRequest
from app.schemas.customer import Customer
from app.schemas.issue import Issue, IssueSummary, IssueUpdate
from app.schemas.next_action import NextAction
from app.schemas.skill import SkillExecution


class NotFoundError(LookupError):
    pass


@dataclass
class InMemoryAcmeStore:
    customers: list[Customer] = field(default_factory=lambda: list(CUSTOMERS))
    contacts: list[CustomerContact] = field(default_factory=lambda: list(CONTACTS))
    subscriptions: list[Subscription] = field(default_factory=lambda: list(SUBSCRIPTIONS))
    products: list[Product] = field(default_factory=lambda: list(PRODUCTS))
    customer_products: list[CustomerProduct] = field(default_factory=lambda: list(CUSTOMER_PRODUCTS))
    issues: list[Issue] = field(default_factory=lambda: list(ISSUES))
    updates: list[IssueUpdate] = field(default_factory=lambda: list(ISSUE_UPDATES))
    next_actions: list[NextAction] = field(default_factory=lambda: list(NEXT_ACTIONS))
    approvals: list[ApprovalRequest] = field(default_factory=list)
    skill_executions: list[SkillExecution] = field(default_factory=list)
    audit_logs: list[dict[str, Any]] = field(default_factory=list)

    def lookup_customer(self, name_or_id: str) -> Customer:
        for customer in self.customers:
            if str(customer.id) == name_or_id or customer.name.lower() == name_or_id.lower():
                return customer
        raise NotFoundError("Customer not found")

    def lookup_contacts(self, customer_id: int) -> list[CustomerContact]:
        return [item for item in self.contacts if item.customer_id == customer_id]

    def lookup_subscriptions(self, customer_id: int) -> list[Subscription]:
        return [item for item in self.subscriptions if item.customer_id == customer_id]

    def lookup_products(self, customer_id: int) -> list[Product]:
        product_ids = {item.product_id for item in self.customer_products if item.customer_id == customer_id}
        return [item for item in self.products if item.id in product_ids]

    def lookup_customer_products(self, customer_id: int) -> list[CustomerProduct]:
        return [item for item in self.customer_products if item.customer_id == customer_id]

    def open_issues(self, customer_id: int) -> list[Issue]:
        return [item for item in self.issues if item.customer_id == customer_id and item.status in {"open", "in_progress"}]

    def lookup_issue(self, issue_id: int) -> Issue:
        issue = next((item for item in self.issues if item.id == issue_id), None)
        if issue is None:
            raise NotFoundError("Issue not found")
        return issue

    def issue_updates(self, issue_id: int) -> list[IssueUpdate]:
        self.lookup_issue(issue_id)
        return sorted((item for item in self.updates if item.issue_id == issue_id), key=lambda item: item.created_at)

    def issue_summary(self, issue_id: int) -> IssueSummary:
        issue = self.lookup_issue(issue_id)
        updates = self.issue_updates(issue_id)
        latest = updates[-1].update_text if updates else f"Issue is {issue.status}."
        return IssueSummary(issue=issue, updates=updates, latest_status=latest)

    def lookup_next_actions(self, issue_id: int) -> list[NextAction]:
        self.lookup_issue(issue_id)
        return [item for item in self.next_actions if item.issue_id == issue_id]

    def update_issue(self, issue_id: int, status: str, update_text: str, updated_by: str) -> IssueSummary:
        issue = self.lookup_issue(issue_id)
        index = self.issues.index(issue)
        self.issues[index] = issue.model_copy(update={"status": status})
        self.updates.append(IssueUpdate(
            id=len(self.updates) + 1, issue_id=issue_id, update_text=update_text,
            updated_by=updated_by, created_at=datetime.now(timezone.utc),
        ))
        return self.issue_summary(issue_id)

    def create_next_action(self, issue_id: int, recommendation: str, created_by: str) -> NextAction:
        self.lookup_issue(issue_id)
        action = NextAction(
            id=len(self.next_actions) + 1, issue_id=issue_id, recommendation=recommendation,
            created_by=created_by, created_at=datetime.now(timezone.utc),
        )
        self.next_actions.append(action)
        return action

    def create_approval(self, kind: str, customer_id: int, payload: dict[str, Any], created_by: str) -> ApprovalRequest:
        self.lookup_customer(str(customer_id))
        now = datetime.now(timezone.utc)
        approval = ApprovalRequest(
            id=len(self.approvals) + 1, kind=kind, customer_id=customer_id,
            created_by=created_by, payload=payload, status="pending",
            created_at=now, updated_at=now,
        )
        self.approvals.append(approval)
        return approval

    def lookup_approval(self, approval_id: int) -> ApprovalRequest:
        approval = next((item for item in self.approvals if item.id == approval_id), None)
        if approval is None:
            raise NotFoundError("Approval request not found")
        return approval

    def list_approvals(self, status: str | None = None) -> list[ApprovalRequest]:
        return [item for item in self.approvals if status is None or item.status == status]

    def transition_approval(
        self, approval_id: int, action: str, actor: str,
        review_note: str | None = None, payload: dict[str, Any] | None = None,
    ) -> ApprovalRequest:
        approval = self.lookup_approval(approval_id)
        if action == "edit":
            if approval.status not in {"pending", "changes_requested"}:
                raise ValueError("Only pending or changes-requested approvals can be edited")
            updates = {"payload": payload, "status": "pending", "reviewed_by": None, "review_note": None}
        else:
            if approval.status != "pending":
                raise ValueError("Only pending approvals can be reviewed")
            status = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}[action]
            completed_at = datetime.now(timezone.utc)
            completed_payload = dict(approval.payload)
            if action == "approve" and approval.kind == "customer_outreach":
                completed_payload.update({
                    "delivery_status": "sent",
                    "delivery_message": f"Email sent to {completed_payload.get('to') or 'the customer'}",
                    "completed_at": completed_at.isoformat(),
                })
            elif action == "approve" and approval.kind == "escalation":
                completed_payload.update({
                    "execution_status": "initiated",
                    "execution_message": "Escalation initiated and assigned to ACME Operations",
                    "completed_at": completed_at.isoformat(),
                })
            updates = {
                "status": status, "reviewed_by": actor, "review_note": review_note,
                "payload": completed_payload,
            }
        updated = approval.model_copy(update={**updates, "updated_at": datetime.now(timezone.utc)})
        self.approvals[self.approvals.index(approval)] = updated
        if action != "edit":
            self.audit(actor, f"approval.{action}", str(approval_id))
        return updated

    def start_skill_execution(self, skill_name: str, actor: str, input_data: dict[str, Any], trace_id: str) -> SkillExecution:
        execution = SkillExecution(
            id=len(self.skill_executions) + 1, skill_name=skill_name, actor=actor,
            input=input_data, trace_id=trace_id, created_at=datetime.now(timezone.utc),
        )
        self.skill_executions.append(execution)
        return execution

    def complete_skill_execution(self, execution_id: int, output: dict[str, Any], duration_ms: int) -> SkillExecution:
        execution = next((item for item in self.skill_executions if item.id == execution_id), None)
        if execution is None:
            raise NotFoundError("Skill execution not found")
        updated = execution.model_copy(update={"output": output, "duration_ms": max(0, duration_ms)})
        self.skill_executions[self.skill_executions.index(execution)] = updated
        return updated

    def audit(self, actor: str, action: str, resource: str, request_id: Optional[str] = None) -> None:
        self.audit_logs.append({
            "actor": actor, "action": action, "resource": resource,
            "request_id": request_id, "at": datetime.now(timezone.utc).isoformat(),
        })
