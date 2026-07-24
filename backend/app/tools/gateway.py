"""Approved tool boundary. Every agent call passes authorization here."""

from typing import Any

from app.auth.context import AuthContext
from app.db.in_memory import InMemoryAcmeStore
from app.policies.auth_policies import can_review_approval
from app.policies.tool_policies import can_invoke_tool


class ToolAuthorizationError(PermissionError):
    pass


class AcmeToolGateway:
    def __init__(self, store: InMemoryAcmeStore):
        self.store = store

    async def invoke(self, user: AuthContext, tool_name: str, **arguments: Any) -> Any:
        if not can_invoke_tool(user, tool_name):
            raise ToolAuthorizationError(f"Not authorized to invoke {tool_name}")
        if tool_name == "approval.edit":
            current = self.store.lookup_approval(arguments["approval_id"])
            if current.created_by != user.username and "admin" not in user.roles:
                raise ToolAuthorizationError("Only the creator or an admin can edit this approval")
        if tool_name == "approval.review":
            current = self.store.lookup_approval(arguments["approval_id"])
            if current.created_by != user.username and not can_review_approval(user):
                raise ToolAuthorizationError("Only the creator or an Operations/Admin reviewer can decide this approval")
        handlers = {
            "customer.lookup": lambda: self.store.lookup_customer(arguments["name_or_id"]),
            "contacts.lookup": lambda: self.store.lookup_contacts(arguments["customer_id"]),
            "subscription.lookup": lambda: self.store.lookup_subscriptions(arguments["customer_id"]),
            "products.lookup": lambda: self.store.lookup_products(arguments["customer_id"]),
            "customer_products.lookup": lambda: self.store.lookup_customer_products(arguments["customer_id"]),
            "issues.open": lambda: self.store.open_issues(arguments["customer_id"]),
            "issue.lookup": lambda: self.store.lookup_issue(arguments["issue_id"]),
            "issue.summary": lambda: self.store.issue_summary(arguments["issue_id"]),
            "issue.updates": lambda: self.store.issue_updates(arguments["issue_id"]),
            "next_actions.lookup": lambda: self.store.lookup_next_actions(arguments["issue_id"]),
            "issue.update": lambda: self.store.update_issue(arguments["issue_id"], arguments["status"], arguments["update_text"], user.username),
            "next_action.create": lambda: self.store.create_next_action(arguments["issue_id"], arguments["recommendation"], user.username),
            "approval.create": lambda: self.store.create_approval(arguments["kind"], arguments["customer_id"], arguments["payload"], user.username),
            "approval.lookup": lambda: self.store.lookup_approval(arguments["approval_id"]),
            "approvals.list": lambda: self.store.list_approvals(arguments.get("status")),
            "approval.edit": lambda: self.store.transition_approval(
                arguments["approval_id"], "edit", user.username, payload=arguments["payload"],
            ),
            "approval.review": lambda: self.store.transition_approval(
                arguments["approval_id"], arguments["action"], user.username,
                arguments.get("review_note"), arguments.get("payload"),
            ),
            "skill_execution.start": lambda: self.store.start_skill_execution(
                arguments["skill_name"], user.username, arguments["input"], arguments["trace_id"],
            ),
            "skill_execution.complete": lambda: self.store.complete_skill_execution(
                arguments["execution_id"], arguments["output"], arguments["duration_ms"],
            ),
        }
        if tool_name not in handlers:
            raise ToolAuthorizationError(f"Tool is not approved: {tool_name}")
        result = handlers[tool_name]()
        resource = (
            arguments.get("approval_id") or arguments.get("execution_id") or arguments.get("issue_id")
            or arguments.get("customer_id") or arguments.get("name_or_id") or tool_name
        )
        self.store.audit(user.username, f"tool:{tool_name}", str(resource))
        return result

    async def audit(self, user: AuthContext, action: str, resource: str) -> None:
        self.store.audit(user.username, action, resource)
