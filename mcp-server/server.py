"""Standalone Acme MCP server. It is the production database tool boundary."""

import contextlib
import json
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
    result = dict(record)
    for key in ("payload", "input", "output", "metadata"):
        if isinstance(result.get(key), str):
            result[key] = json.loads(result[key])
    return result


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


@mcp.tool(name="contacts.lookup")
async def contacts_lookup(customer_id: int) -> list[dict[str, Any]]:
    """Return customer contacts with primary contacts first."""
    connection = await pool()
    rows = await connection.fetch(
        "SELECT id, customer_id, name, email, role, is_primary FROM customer_contacts "
        "WHERE customer_id = $1 ORDER BY is_primary DESC, id", customer_id,
    )
    await write_audit("mcp", "contacts.lookup", str(customer_id))
    return [record_to_dict(row) for row in rows]


@mcp.tool(name="subscription.lookup")
async def subscription_lookup(customer_id: int) -> list[dict[str, Any]]:
    """Return subscriptions for a customer."""
    connection = await pool()
    rows = await connection.fetch(
        "SELECT id, customer_id, arr_usd, renewal_date, churn_risk FROM subscriptions "
        "WHERE customer_id = $1 ORDER BY renewal_date", customer_id,
    )
    await write_audit("mcp", "subscription.lookup", str(customer_id))
    return [record_to_dict(row) for row in rows]


@mcp.tool(name="products.lookup")
async def products_lookup(customer_id: int) -> list[dict[str, Any]]:
    """Return products licensed by a customer."""
    connection = await pool()
    rows = await connection.fetch(
        "SELECT p.id, p.name, p.category, p.current_version FROM products p "
        "JOIN customer_products cp ON cp.product_id = p.id WHERE cp.customer_id = $1 "
        "ORDER BY p.name", customer_id,
    )
    await write_audit("mcp", "products.lookup", str(customer_id))
    return [record_to_dict(row) for row in rows]


@mcp.tool(name="customer_products.lookup")
async def customer_products_lookup(customer_id: int) -> list[dict[str, Any]]:
    """Return product, environment, and SLA assignments for a customer."""
    connection = await pool()
    rows = await connection.fetch(
        "SELECT cp.id, cp.customer_id, cp.product_id, cp.environment, cp.sla_tier, "
        "p.id AS p_id, p.name AS p_name, p.category AS p_category, "
        "p.current_version AS p_version FROM customer_products cp "
        "JOIN products p ON p.id = cp.product_id WHERE cp.customer_id = $1 ORDER BY cp.id",
        customer_id,
    )
    await write_audit("mcp", "customer_products.lookup", str(customer_id))
    return [{
        "id": row["id"], "customer_id": row["customer_id"], "product_id": row["product_id"],
        "environment": row["environment"], "sla_tier": row["sla_tier"],
        "product": {
            "id": row["p_id"], "name": row["p_name"], "category": row["p_category"],
            "current_version": row["p_version"],
        },
    } for row in rows]


@mcp.tool(name="issues.open")
async def issues_open(customer_id: int) -> list[dict[str, Any]]:
    """Return open and in-progress issues for a customer."""
    connection = await pool()
    rows = await connection.fetch("SELECT id, customer_id, title, category, status, priority, created_at FROM issues WHERE customer_id = $1 AND status IN ('open', 'in_progress') ORDER BY priority DESC, id", customer_id)
    await write_audit("mcp", "issues.open", str(customer_id))
    return [record_to_dict(row) for row in rows]


@mcp.tool(name="issue.lookup")
async def issue_lookup(issue_id: int) -> dict[str, Any]:
    """Return one issue by ID."""
    connection = await pool()
    row = await connection.fetchrow(
        "SELECT id, customer_id, title, category, status, priority, created_at "
        "FROM issues WHERE id = $1", issue_id,
    )
    if not row:
        raise ValueError("Issue not found")
    await write_audit("mcp", "issue.lookup", str(issue_id))
    return record_to_dict(row)


@mcp.tool(name="issue.updates")
async def issue_updates(issue_id: int) -> list[dict[str, Any]]:
    """Return chronological updates for an issue."""
    connection = await pool()
    exists = await connection.fetchval("SELECT EXISTS(SELECT 1 FROM issues WHERE id = $1)", issue_id)
    if not exists:
        raise ValueError("Issue not found")
    rows = await connection.fetch(
        "SELECT id, issue_id, update_text, updated_by, created_at FROM issue_updates "
        "WHERE issue_id = $1 ORDER BY created_at", issue_id,
    )
    await write_audit("mcp", "issue.updates", str(issue_id))
    return [record_to_dict(row) for row in rows]


@mcp.tool(name="next_actions.lookup")
async def next_actions_lookup(issue_id: int) -> list[dict[str, Any]]:
    """Return existing next actions for an issue."""
    connection = await pool()
    rows = await connection.fetch(
        "SELECT id, issue_id, recommendation, created_by, created_at FROM next_actions "
        "WHERE issue_id = $1 ORDER BY created_at", issue_id,
    )
    await write_audit("mcp", "next_actions.lookup", str(issue_id))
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
    connection_pool = await pool()
    async with connection_pool.acquire() as connection:
        async with connection.transaction():
            issue = await connection.fetchrow(
                "UPDATE issues SET status = $2 WHERE id = $1 RETURNING id",
                issue_id, status,
            )
            if not issue:
                raise ValueError("Issue not found")
            await connection.execute(
                "INSERT INTO issue_updates(issue_id, update_text, updated_by) "
                "VALUES($1, $2, $3)",
                issue_id, update_text, updated_by,
            )
    await write_audit(updated_by, "issue.update", str(issue_id))
    return await issue_summary(issue_id)


@mcp.tool(name="next_action.create")
async def next_action_create(issue_id: int, recommendation: str, created_by: str) -> dict[str, Any]:
    """Create a recommended next action for an existing issue."""
    connection = await pool()
    exists = await connection.fetchval("SELECT EXISTS(SELECT 1 FROM issues WHERE id = $1)", issue_id)
    if not exists:
        raise ValueError("Issue not found")
    row = await connection.fetchrow("INSERT INTO next_actions(issue_id, recommendation, created_by) VALUES($1, $2, $3) RETURNING id, issue_id, recommendation, created_by, created_at", issue_id, recommendation, created_by)
    await write_audit(created_by, "next_action.create", str(issue_id))
    return record_to_dict(row)


@mcp.tool(name="approval.create")
async def approval_create(kind: str, customer_id: int, payload: dict[str, Any], created_by: str) -> dict[str, Any]:
    """Create a durable human approval request."""
    connection = await pool()
    row = await connection.fetchrow(
        "INSERT INTO approval_requests(kind, customer_id, created_by, payload) "
        "VALUES($1, $2, $3, $4::jsonb) RETURNING *",
        kind, customer_id, created_by, json.dumps(payload),
    )
    await write_audit(created_by, "approval.create", str(row["id"]))
    return record_to_dict(row)


@mcp.tool(name="approval.lookup")
async def approval_lookup(approval_id: int) -> dict[str, Any]:
    """Return a durable approval request."""
    connection = await pool()
    row = await connection.fetchrow("SELECT * FROM approval_requests WHERE id = $1", approval_id)
    if not row:
        raise ValueError("Approval request not found")
    await write_audit("mcp", "approval.lookup", str(approval_id))
    return record_to_dict(row)


@mcp.tool(name="approvals.list")
async def approvals_list(status: str | None = None) -> list[dict[str, Any]]:
    """List approval requests, optionally filtered by status."""
    connection = await pool()
    rows = await connection.fetch(
        "SELECT * FROM approval_requests WHERE ($1::text IS NULL OR status = $1) "
        "ORDER BY created_at DESC", status,
    )
    await write_audit("mcp", "approvals.list", status or "all")
    return [record_to_dict(row) for row in rows]


@mcp.tool(name="approval.edit")
async def approval_edit(
    approval_id: int, payload: dict[str, Any], actor: str, admin_override: bool = False,
) -> dict[str, Any]:
    """Edit and resubmit a pending or changes-requested approval."""
    connection = await pool()
    row = await connection.fetchrow(
        "UPDATE approval_requests SET payload = $2::jsonb, status = 'pending', "
        "reviewed_by = NULL, review_note = NULL, updated_at = NOW() "
        "WHERE id = $1 AND status IN ('pending', 'changes_requested') "
        "AND (created_by = $3 OR $4) RETURNING *",
        approval_id, json.dumps(payload), actor, admin_override,
    )
    if not row:
        raise ValueError("Only pending or changes-requested approvals can be edited")
    await write_audit(actor, "approval.edit", str(approval_id))
    return record_to_dict(row)


@mcp.tool(name="approval.review")
async def approval_review(
    approval_id: int, action: str, actor: str, review_note: str | None = None,
    reviewer_override: bool = False,
) -> dict[str, Any]:
    """Approve, reject, or request changes for a pending request."""
    statuses = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}
    if action not in statuses:
        raise ValueError("Invalid approval action")
    if action in {"reject", "request_changes"} and not (review_note or "").strip():
        raise ValueError("review_note is required when rejecting or requesting changes")
    connection = await pool()
    row = await connection.fetchrow(
        "UPDATE approval_requests SET status = $2, reviewed_by = $3, review_note = $4, "
        "payload = CASE "
        "WHEN $2 = 'approved' AND kind = 'customer_outreach' THEN payload || "
        "jsonb_build_object('delivery_status', 'sent', 'delivery_message', "
        "'Email sent to ' || COALESCE(payload->>'to', 'the customer'), 'completed_at', NOW()) "
        "WHEN $2 = 'approved' AND kind = 'escalation' THEN payload || "
        "jsonb_build_object('execution_status', 'initiated', 'execution_message', "
        "'Escalation initiated and assigned to ACME Operations', 'completed_at', NOW()) "
        "ELSE payload END, updated_at = NOW() "
        "WHERE id = $1 AND status = 'pending' AND (created_by = $3 OR $5) RETURNING *",
        approval_id, statuses[action], actor, review_note, reviewer_override,
    )
    if not row:
        raise ValueError("Only the creator or an Operations/Admin reviewer can decide a pending approval")
    await write_audit(actor, f"approval.{action}", str(approval_id))
    return record_to_dict(row)


@mcp.tool(name="skill_execution.start")
async def skill_execution_start(skill_name: str, actor: str, input: dict[str, Any], trace_id: str) -> dict[str, Any]:
    """Create a skill execution ledger row before execution."""
    connection = await pool()
    row = await connection.fetchrow(
        'INSERT INTO skill_executions(skill_name, actor, input, trace_id) '
        'VALUES($1, $2, $3::jsonb, $4) RETURNING id, skill_name, actor, input, output, trace_id, duration_ms, created_at',
        skill_name, actor, json.dumps(input), trace_id,
    )
    await write_audit(actor, "skill_execution.start", str(row["id"]))
    return record_to_dict(row)


@mcp.tool(name="skill_execution.complete")
async def skill_execution_complete(execution_id: int, output: dict[str, Any], duration_ms: int) -> dict[str, Any]:
    """Complete a skill execution row with output and duration."""
    connection = await pool()
    row = await connection.fetchrow(
        'UPDATE skill_executions SET output = $2::jsonb, duration_ms = $3 '
        'WHERE id = $1 RETURNING id, skill_name, actor, input, output, trace_id, duration_ms, created_at',
        execution_id, json.dumps(output), max(0, duration_ms),
    )
    if not row:
        raise ValueError("Skill execution not found")
    await write_audit(row["actor"], "skill_execution.complete", str(execution_id))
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
