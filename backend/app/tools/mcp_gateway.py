"""Production MCP client. It validates tool authorization before opening a session."""

import json
from typing import Any

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from app.auth.context import AuthContext
from app.config import settings
from app.policies.tool_policies import can_invoke_tool
from app.schemas.customer import Customer
from app.schemas.issue import Issue, IssueSummary
from app.schemas.next_action import NextAction
from app.tools.gateway import ToolAuthorizationError


class MCPToolGateway:
    async def invoke(self, user: AuthContext, tool_name: str, **arguments: Any) -> Any:
        if not can_invoke_tool(user, tool_name):
            raise ToolAuthorizationError(f"Not authorized to invoke {tool_name}")
        if tool_name == "issue.update":
            arguments["updated_by"] = user.username
        if tool_name == "next_action.create":
            arguments["created_by"] = user.username
        async with streamable_http_client(settings.mcp_url) as (read_stream, write_stream, _):
            async with ClientSession(read_stream, write_stream) as session:
                await session.initialize()
                response = await session.call_tool(tool_name, arguments=arguments)
        if response.isError:
            raise ValueError("MCP tool execution failed")
        data = response.structuredContent
        if data is None and response.content:
            data = json.loads(response.content[0].text)
        # FastMCP structured responses are wrapped as {"result": <tool return>}.
        # Unwrap before validating against our public Pydantic contracts.
        if isinstance(data, dict) and set(data) == {"result"}:
            data = data["result"]
        return self._parse(tool_name, data)

    async def audit(self, user: AuthContext, action: str, resource: str) -> None:
        async with httpx.AsyncClient(timeout=3) as client:
            await client.post(f"{settings.mcp_url.removesuffix('/mcp')}/internal/audit", json={"actor": user.username, "action": action, "resource": resource})

    @staticmethod
    def _parse(tool_name: str, data: Any) -> Any:
        if tool_name == "customer.lookup": return Customer.model_validate(data)
        if tool_name == "issues.open": return [Issue.model_validate(item) for item in data]
        if tool_name in {"issue.summary", "issue.update"}: return IssueSummary.model_validate(data)
        if tool_name == "next_action.create": return NextAction.model_validate(data)
        return data
