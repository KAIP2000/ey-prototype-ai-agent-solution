# Architecture

```mermaid
flowchart LR
  U["Internal user"] --> UI["Next.js OneView UI"]
  UI -->|"OIDC login with PKCE"| KC["Keycloak"]
  UI -->|"Bearer JWT and query"| API["FastAPI application"]
  API -->|"Read and append bounded context"| MEM[("Redis session memory")]
  API -->|"Authorized request and context"| AR["LLM agent runtime"]
  AR -->|"Workflow catalog and user intent"| GEM["Gemini API"]
  GEM -->|"Schema-constrained workflow decision"| AR
  AR -->|"Requested tool call"| POL["RBAC and tool-allowlist gateway"]
  POL -->|"Authorized Streamable HTTP call"| MCP["Acme MCP server"]
  MCP -->|"Parameterized SQL"| DB[("PostgreSQL")]
  DB -->|"Grounded typed records"| MCP
  MCP -->|"Structured result"| AR
  AR -->|"Answer, citations, and tool path"| API
  API -->|"Trace and latency when configured"| LS["LangSmith"]
  UI -->|"Admin runtime configuration"| API
  EW["Evaluation worker"] -->|"Read jobs and store results"| DB
  EW -->|"Validate tool contract"| MCP
```

Authorization is applied twice: FastAPI dependencies call `auth_policies.py`; the agent tool gateway calls `tool_policies.py` before any MCP request. PostgreSQL writes, including MCP calls and chat audit events, are written to `audit_logs`.

## MCP boundary

The core agent knows only MCP tool contracts: tool names, descriptions, and typed
arguments/results. It does not contain SQL or PostgreSQL credentials. The standalone Acme
MCP server owns database access and tool implementation, while the application gateway
owns user- and Skill-level authorization. This makes tools reusable by other
MCP-compatible clients and allows the MCP contract to be discovered and evaluated without
coupling those checks to the model prompt.

## Redis memory and PostgreSQL durability

The production agent uses Redis for non-authoritative conversation memory. Each chat turn
is appended to a user-scoped key named `acme:session:{subject}:{session_id}`. A turn stores
the message and answer plus the selected customer, citations, tool calls, trace ID, and
skill execution metadata when applicable. Before routing a new turn, the agent reads this
history and can reuse the most recently selected customer. Each key is refreshed to a
one-hour TTL and trimmed to the 10 most recent turns.

Redis was chosen for this bounded, disposable context because list append/trim operations
and native expiration are inexpensive, and old sessions require no cleanup job. The
trade-off is that Redis data may expire or be evicted under memory pressure, so it is
never treated as a system of record. Losing it only removes conversational continuity.

PostgreSQL remains authoritative for customers, issues, updates, next actions, approvals,
skill-execution records, and audit logs. Those records require relational integrity,
durable history, and queryable governance. They are intentionally not placed in Redis;
conversely, transient chat context is not written to PostgreSQL to avoid retaining full
messages indefinitely and adding durable-write latency to every turn.

Each routed business skill is wrapped by the execution service. The wrapper creates a
`skill_executions` row before orchestration and completes it with sanitized structured
output and `duration_ms` on either success or failure. Its `trace_id` is also attached to
the LangSmith run, allowing the database ledger and model trace to be correlated.

Human-in-the-Loop outreach and escalation proposals are durable
`approval_requests`. Read-enabled roles may create proposals; Operations and Admin roles
may approve, reject, or request changes. Approved outreach is not sent externally.
Each human decision also writes a semantic `approval.approve`, `approval.reject`, or
`approval.request_changes` audit event. The Admin control plane uses those immutable
events to show lifetime outcome totals and the 50 newest decisions without counting
generic tool audit records twice. The demo marks approved outreach as `sent` and approved
escalations as `initiated`; the email status is simulated and is not external delivery
confirmation.

## Runtime configuration promotion

The admin Dev workspace edits complete, versioned runtime snapshots. PostgreSQL owns the
active pointer, immutable submitted candidates, evaluation results, and promotion
history. The backend reads the active pointer at the start of each chat request and then
uses the immutable snapshot cache for that version.

Submitting a candidate creates a durable evaluation job. The dedicated worker compares
the active and candidate snapshots using seeded fixture data, exact routing/schema/RBAC
checks, MCP tool discovery, and three measured runs after warm-up. Promotion is
transactional and fails if another version became active after the candidate was
evaluated. Role policy and secret values remain outside editable configuration.

| Requirement | Implementation |
| --- | --- |
| Agent runtime | Schema-constrained Gemini workflow/tool selection with bounded execution |
| LLM | Gemini 2.5 provider wrapper |
| Authentication/RBAC | Keycloak + centralized `app/policies` |
| Memory/database | Redis TTL session data + PostgreSQL |
| Tools | standalone streamable-HTTP Acme MCP server |
| Skill/observability | nine reusable skill classes + PostgreSQL execution ledger + LangSmith |
| Deployment/UI/evaluation | Docker Compose + Next.js Dev control + durable regression worker + pytest scenarios |
