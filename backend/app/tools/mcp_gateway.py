"""Production MCP client. It validates tool authorization before opening a session."""

import json
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.auth.context import AuthContext
from app.config import settings
from app.policies.auth_policies import can_review_approval
from app.policies.tool_policies import can_invoke_tool
from app.schemas.customer import Customer
from app.schemas.account import CustomerContact, CustomerProduct, Product, Subscription
from app.schemas.approval import ApprovalRequest
from app.schemas.issue import Issue, IssueSummary, IssueUpdate
from app.schemas.next_action import NextAction
from app.schemas.skill import SkillExecution
from app.tools.gateway import ToolAuthorizationError


class MCPToolGateway:
    def __init__(
        self, url: str | None = None, timeout_seconds: float = 30,
        bearer_token: str | None = None,
    ):
        self.url = url or settings.mcp_url
        self.timeout_seconds = timeout_seconds
        self.bearer_token = bearer_token

    async def invoke(self, user: AuthContext, tool_name: str, **arguments: Any) -> Any:
        if not can_invoke_tool(user, tool_name):
            raise ToolAuthorizationError(f"Not authorized to invoke {tool_name}")
        if tool_name == "issue.update":
            arguments["updated_by"] = user.username
        if tool_name == "next_action.create":
            arguments["created_by"] = user.username
        if tool_name == "approval.create":
            arguments["created_by"] = user.username
        if tool_name in {"approval.edit", "approval.review"}:
            arguments["actor"] = user.username
        if tool_name == "approval.edit":
            arguments["admin_override"] = "admin" in user.roles
        if tool_name == "approval.review":
            arguments["reviewer_override"] = can_review_approval(user)
        if tool_name == "skill_execution.start":
            arguments["actor"] = user.username
        headers = (
            {"Authorization": f"Bearer {self.bearer_token}"}
            if self.bearer_token else None
        )
        async with httpx.AsyncClient(
            headers=headers, timeout=self.timeout_seconds,
        ) as http_client:
            async with streamable_http_client(
                self.url, http_client=http_client,
            ) as (read_stream, write_stream, _):
                async with ClientSession(read_stream, write_stream) as session:
                    await session.initialize()
                    response = await session.call_tool(tool_name, arguments=arguments)
        if response.isError:
            detail = next(
                (
                    item.text for item in response.content
                    if isinstance(getattr(item, "text", None), str)
                ),
                "MCP tool execution failed",
            )
            raise ValueError(detail)
        data = response.structuredContent
        if data is None and response.content:
            data = json.loads(response.content[0].text)
        # FastMCP structured responses are wrapped as {"result": <tool return>}.
        # Unwrap before validating against our public Pydantic contracts.
        if isinstance(data, dict) and set(data) == {"result"}:
            data = data["result"]
        return self._parse(tool_name, data)

    async def audit(self, user: AuthContext, action: str, resource: str) -> None:
        headers = (
            {"Authorization": f"Bearer {self.bearer_token}"}
            if self.bearer_token else None
        )
        async with httpx.AsyncClient(timeout=3, headers=headers) as client:
            await client.post(f"{self.url.removesuffix('/mcp')}/internal/audit", json={"actor": user.username, "action": action, "resource": resource})

    @staticmethod
    def _parse(tool_name: str, data: Any) -> Any:
        if tool_name == "customer.lookup": return Customer.model_validate(data)
        if tool_name == "contacts.lookup": return [CustomerContact.model_validate(item) for item in data]
        if tool_name == "subscription.lookup": return [Subscription.model_validate(item) for item in data]
        if tool_name == "products.lookup": return [Product.model_validate(item) for item in data]
        if tool_name == "customer_products.lookup": return [CustomerProduct.model_validate(item) for item in data]
        if tool_name == "issues.open": return [Issue.model_validate(item) for item in data]
        if tool_name == "issue.lookup": return Issue.model_validate(data)
        if tool_name == "issue.updates": return [IssueUpdate.model_validate(item) for item in data]
        if tool_name in {"issue.summary", "issue.update"}: return IssueSummary.model_validate(data)
        if tool_name == "next_action.create": return NextAction.model_validate(data)
        if tool_name == "next_actions.lookup": return [NextAction.model_validate(item) for item in data]
        if tool_name in {"approval.create", "approval.lookup", "approval.edit", "approval.review"}:
            return ApprovalRequest.model_validate(data)
        if tool_name == "approvals.list": return [ApprovalRequest.model_validate(item) for item in data]
        if tool_name in {"skill_execution.start", "skill_execution.complete"}:
            return SkillExecution.model_validate(data)
        return data
