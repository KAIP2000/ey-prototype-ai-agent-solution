"""Standalone Acme MCP server. It is the production database tool boundary."""

import contextlib
import os
from typing import Any

import asyncpg
from mcp.server.fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route
from mcp.server.transport_security import TransportSecuritySettings

mcp = FastMCP(
    "Acme MCP",
    stateless_http=True,
    json_response=True,
    transport_security=TransportSecuritySettings(
        allowed_hosts=[
            "mcp-server:8001",
            "localhost:8001",
            "127.0.0.1:8001",
        ],
    ),
)
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql://acme:acme_dev_password@postgres:5432/acme")
# mcp = FastMCP("Acme MCP", stateless_http=True, json_response=True)
_pool: asyncpg.Pool | None = None


async def pool() -> asyncpg.Pool:
    global _pool
    if _pool is None:
        _pool = await asyncpg.create_pool(DATABASE_URL, min_size=1, max_size=5)
    return _pool


def record_to_dict(record: asyncpg.Record) -> dict[str, Any]:
    return dict(record)


async def write_audit(actor: str, action: str, resource: str) -> None:
    connection = await pool()
    await connection.execute("INSERT INTO audit_logs(actor, action, resource) VALUES($1, $2, $3)", actor, action, resource)


@mcp.tool(name="customer.lookup")
async def customer_lookup(name_or_id: str) -> dict[str, Any]:
    """Look up a customer by exact name or numeric ID."""
    connection = await pool()
    row = await connection.fetchrow("SELECT id, name, account_tier, owner FROM customers WHERE name ILIKE $1 OR CAST(id AS TEXT) = $1", name_or_id)
    if not row:
        raise ValueError("Customer not found")
    await write_audit("mcp", "customer.lookup", str(row["id"]))
    return record_to_dict(row)


@mcp.tool(name="issues.open")
async def issues_open(customer_id: int) -> list[dict[str, Any]]:
    """Return open and in-progress issues for a customer."""
    connection = await pool()
    rows = await connection.fetch("SELECT id, customer_id, title, category, status, priority, created_at FROM issues WHERE customer_id = $1 AND status IN ('open', 'in_progress') ORDER BY priority DESC, id", customer_id)
    await write_audit("mcp", "issues.open", str(customer_id))
    return [record_to_dict(row) for row in rows]


@mcp.tool(name="issue.summary")
async def issue_summary(issue_id: int) -> dict[str, Any]:
    """Return an issue, raw updates, and synthesized latest status."""
    connection = await pool()
    issue = await connection.fetchrow("SELECT id, customer_id, title, category, status, priority, created_at FROM issues WHERE id = $1", issue_id)
    if not issue:
        raise ValueError("Issue not found")
    updates = await connection.fetch("SELECT id, issue_id, update_text, updated_by, created_at FROM issue_updates WHERE issue_id = $1 ORDER BY created_at", issue_id)
    update_list = [record_to_dict(row) for row in updates]
    latest = update_list[-1]["update_text"] if update_list else f"Issue is {issue['status']}."
    await write_audit("mcp", "issue.summary", str(issue_id))
    return {"issue": record_to_dict(issue), "updates": update_list, "latest_status": latest}


@mcp.tool(name="issue.update")
async def issue_update(issue_id: int, status: str, update_text: str, updated_by: str) -> dict[str, Any]:
    """Update an issue and append a user-attributed status update."""
    connection = await pool()
    async with connection.transaction():
        issue = await connection.fetchrow("UPDATE issues SET status = $2 WHERE id = $1 RETURNING id", issue_id, status)
        if not issue:
            raise ValueError("Issue not found")
        await connection.execute("INSERT INTO issue_updates(issue_id, update_text, updated_by) VALUES($1, $2, $3)", issue_id, update_text, updated_by)
    await write_audit(updated_by, "issue.update", str(issue_id))
    return await issue_summary(issue_id)


@mcp.tool(name="next_action.create")
async def next_action_create(issue_id: int, recommendation: str, created_by: str) -> dict[str, Any]:
    """Create a recommended next action for an existing issue."""
    connection = await pool()
    exists = await connection.fetchval("SELECT EXISTS(SELECT 1 FROM issues WHERE id = $1)", issue_id)
    if not exists:
        raise ValueError("Issue not found")
    row = await connection.fetchrow("INSERT INTO next_actions(issue_id, recommendation, created_by) VALUES($1, $2, $3) RETURNING id, issue_id, recommendation, created_by", issue_id, recommendation, created_by)
    await write_audit(created_by, "next_action.create", str(issue_id))
    return record_to_dict(row)


async def health(_: Any) -> JSONResponse:
    try:
        await (await pool()).fetchval("SELECT 1")
        return JSONResponse({"status": "ok", "postgres": "ok"})
    except Exception:
        return JSONResponse({"status": "degraded", "postgres": "unavailable"}, status_code=503)


async def audit_event(request: Any) -> JSONResponse:
    payload = await request.json()
    required = {"actor", "action", "resource"}
    if not required.issubset(payload):
        return JSONResponse({"detail": "actor, action, and resource are required"}, status_code=422)
    await write_audit(str(payload["actor"]), str(payload["action"]), str(payload["resource"]))
    return JSONResponse({"status": "recorded"}, status_code=201)


@contextlib.asynccontextmanager
async def lifespan(_: Starlette):
    async with mcp.session_manager.run():
        yield
    if _pool:
        await _pool.close()


app = Starlette(routes=[Route("/health", health), Route("/internal/audit", audit_event, methods=["POST"]), Mount("/", app=mcp.streamable_http_app())], lifespan=lifespan)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8001)
