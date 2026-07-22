"""Approved tool boundary. Every agent call passes authorization here."""

from typing import Any

from app.auth.context import AuthContext
from app.db.in_memory import InMemoryAcmeStore
from app.policies.tool_policies import can_invoke_tool


class ToolAuthorizationError(PermissionError):
    pass


class AcmeToolGateway:
    def __init__(self, store: InMemoryAcmeStore):
        self.store = store

    async def invoke(self, user: AuthContext, tool_name: str, **arguments: Any) -> Any:
        if not can_invoke_tool(user, tool_name):
            raise ToolAuthorizationError(f"Not authorized to invoke {tool_name}")
        handlers = {
            "customer.lookup": lambda: self.store.lookup_customer(arguments["name_or_id"]),
            "issues.open": lambda: self.store.open_issues(arguments["customer_id"]),
            "issue.summary": lambda: self.store.issue_summary(arguments["issue_id"]),
            "issue.update": lambda: self.store.update_issue(arguments["issue_id"], arguments["status"], arguments["update_text"], user.username),
            "next_action.create": lambda: self.store.create_next_action(arguments["issue_id"], arguments["recommendation"], user.username),
        }
        if tool_name not in handlers:
            raise ToolAuthorizationError(f"Tool is not approved: {tool_name}")
        result = handlers[tool_name]()
        self.store.audit(user.username, f"tool:{tool_name}", str(arguments.get("issue_id") or arguments.get("customer_id") or arguments.get("name_or_id")))
        return result

    async def audit(self, user: AuthContext, action: str, resource: str) -> None:
        self.store.audit(user.username, action, resource)
