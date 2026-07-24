# OneView Web App | ACME Operations

OneView is ACME Operations' internal operational intelligence platform, built by the Forward Deployed Engineering team. It provides role-based Sales, Support, and Operations workspaces over one shared customer view.

## App preview

![OneView sign-in landing page preview](docs/images/oneview-app-preview.png)

Admins also have a **Dev control** workspace at `/dashboard/dev`. It versions runtime
prompts, Gemini settings, skill routing/tool allowlists, MCP connection metadata, and
tool enablement. Draft saves remain editable; submitting a bundle locks it and queues an
isolated regression run. A candidate can be promoted manually only after all seeded
quality checks pass and median latency remains within 10% of the active baseline.

The development-time use of Codex, Cursor, Plan mode, Gemini, and the validation process
is documented in [AI_USAGE.md](AI_USAGE.md).
The dataset-driven Router, Skill, output, MCP, and configured-Agent evaluation procedure
is documented in [eval.md](eval.md).

## Setup and local startup

Prerequisites are Docker Desktop (or Docker Engine with Compose v2) and an available
Gemini API key for the assessment-compliant agent path.

1. Copy `.env.example` to `.env`.
2. Set `GEMINI_API_KEY` in `.env`. `LANGSMITH_API_KEY` is optional because traces are
   also retained locally.
3. From the repository root, run:

   ```sh
   docker compose up --build
   ```

4. Wait for the health checks, then open:

   - OneView UI: `http://localhost:3000`
   - API health: `http://localhost:8000/api/health`
   - Keycloak: `http://localhost:8080`

The command starts the frontend, backend API, PostgreSQL, Redis, Keycloak, the Acme MCP
server, database migration job, evaluation bootstrap, and evaluation worker.

For assessment-compliant operation, configure `GEMINI_API_KEY`. The enabled Gemini model
receives the versioned workflow catalog and uses schema-constrained output to select a
workflow and extract its arguments before any business tool is called. Provider failure
does not silently fall back to regex selection. The no-key mode retains deterministic
routing only for local infrastructure demonstrations and isolated tests; it is not the
assessment-compliant agent mode. LangSmith becomes active when its key is set. Keycloak
imports demo users automatically:

| User | Password | Role |
| --- | --- | --- |
| `sales.demo` | `demo-sales` | `sales_user` |
| `support.demo` | `demo-support` | `support_user` |
| `operations.demo` | `demo-operations` | `operations_user` |
| `admin.demo` | `demo-admin` | `admin` |

If the PostgreSQL volume already contains a runtime version created before the Gemini key
was configured, use the Admin Dev workspace to create a candidate with the model enabled
and `GEMINI_API_KEY` selected as its secret reference. Submit its evaluation and promote
it. This avoids deleting durable demo data merely to change runtime configuration.

## Architecture overview

```mermaid
flowchart LR
  U["Internal user"] --> UI["Next.js OneView UI"]
  UI -->|"OIDC login with PKCE"| KC["Keycloak"]
  UI -->|"Bearer JWT and query"| API["FastAPI application"]
  API -->|"Read and append bounded context"| REDIS[("Redis session memory")]
  API -->|"Authorized request and context"| AGENT["LLM agent runtime"]
  AGENT -->|"Workflow catalog and user intent"| LLM["Gemini API"]
  LLM -->|"Schema-constrained workflow decision"| AGENT
  AGENT -->|"Requested tool call"| POLICY["RBAC and tool-allowlist gateway"]
  POLICY -->|"Authorized Streamable HTTP call"| MCP["Acme MCP server"]
  MCP -->|"Parameterized SQL"| PG[("PostgreSQL")]
  PG -->|"Grounded typed records"| MCP
  MCP -->|"Structured tool result"| AGENT
  AGENT -->|"Grounded response, citations, and tool path"| API
  API -->|"Response"| UI
  API -->|"Trace and latency when configured"| LS["LangSmith"]
  ADMIN["Admin Dev workspace"] -->|"Version prompts and tool configuration"| API
  WORKER["Evaluation worker"] -->|"Read jobs and store results"| PG
  WORKER -->|"Validate tool contract"| MCP
```

Key data flows are deliberately separated:

- Keycloak authenticates users and issues role-bearing JWTs; FastAPI and the tool gateway
  independently enforce authorization.
- Redis stores only disposable, user-scoped conversation context. PostgreSQL remains the
  source of truth for business records, configuration, approvals, audits, and evaluations.
- Gemini chooses a bounded workflow and extracts typed arguments. It never connects to the
  database and cannot grant itself permission.
- The agent reaches business data only through the policy gateway and the standalone MCP
  server. Responses include citations and the tool path used.
- The evaluation worker validates routing, grounding, RBAC, latency, and the MCP contract
  before a candidate runtime configuration can be promoted.

## Project guide

### What each component does

| Component | Purpose |
| --- | --- |
| Next.js frontend | Provides Keycloak sign-in, role-specific workspaces, the assistant UI, structured results, approval controls, feedback, and the Admin Dev workspace |
| FastAPI backend | Validates JWTs, exposes application APIs, resolves the active runtime configuration, runs the agent, applies API-level policy, and records traces |
| Gemini | Selects one enabled workflow using schema-constrained output and optionally polishes grounded responses |
| Reusable Skills | Implement repeatable workflows such as Customer 360, health check, escalation summary, issue triage, issue update, and next-action creation |
| Tool gateway | Enforces role policy, enabled-tool configuration, Skill allowlists, defaults, and timeouts before any MCP request |
| Acme MCP server | Publishes typed Acme tools and performs parameterized PostgreSQL reads and writes |
| PostgreSQL | Stores customers, issues, updates, next actions, users/roles, approvals, audit records, Skill executions, runtime versions, evaluations, and traces |
| Redis | Stores the latest 10 user-scoped conversation turns with a one-hour TTL |
| Keycloak | Imports demo users, performs OIDC Authorization Code with PKCE, and issues JWTs containing realm roles |
| Evaluation worker | Runs durable regression jobs and validates routing, grounding, RBAC, latency, schemas, and the MCP tool contract |
| LangSmith | Optionally receives correlated traces and evaluation datasets when configured |

### Repository map

| Path | Contents |
| --- | --- |
| `frontend/` | Next.js application, role workspaces, assistant UI, Admin Dev control, and styles |
| `backend/app/agents/` | Gemini provider, LLM tool selector, runtime orchestration, and deterministic test/demo router |
| `backend/app/skills/` | Reusable, typed business workflows |
| `backend/app/policies/` | Central API and tool authorization rules |
| `backend/app/tools/` | In-memory and MCP-backed policy gateways |
| `backend/app/evaluations/` | Evaluation datasets, execution engine, persistence, and LangSmith synchronization |
| `backend/app/dev/` | Versioned runtime configuration and promotion gate |
| `backend/tests/` | Unit, API, policy, memory, Skill, evaluation, and LLM-routing tests |
| `mcp-server/` | Standalone Streamable HTTP MCP server and PostgreSQL tool implementations |
| `postgres/init/` | Fresh-database schema and representative seed data |
| `postgres/migrations/` | Idempotent upgrades for existing local volumes |
| `keycloak/` | Imported realm, clients, roles, and demo users |
| `redis/` | Local Redis configuration |
| `docs/` | Architecture, authentication, chat, and MCP flow documentation |
| `docker-compose.yml` | Complete local service topology and startup dependencies |

### What happens when a user asks a question

1. The frontend obtains a Keycloak access token and sends the prompt to `/api/chat`.
2. FastAPI validates the JWT and confirms the user has basic read access.
3. Redis supplies recent user-scoped context, such as the last selected customer.
4. Gemini returns a typed decision containing both the workflow and the exact MCP tools
   it plans to use.
5. The selected Skill executes only tools present in that validated plan.
6. The gateway checks the tool plan, Skill allowlist, runtime enablement, and user's role.
7. The MCP server runs parameterized PostgreSQL operations and returns typed records.
8. The Skill produces a grounded structured result with citations and its tool path.
9. The response, duration, execution record, trace ID, and audit evidence are recorded.
10. The UI shows the answer and exposes execution details for inspection.

## Roles

- `sales_user`: customer and issue reads only.
- `support_user`: reads plus issue updates.
- `operations_user`: all operational actions, including next actions.
- `admin`: all v1 actions and the Operations workspace.

The API and agent tool gateway independently evaluate the same centralized policy functions. Every write and chat execution produces an audit event. Redis is session-only and never authoritative.

Runtime configuration is stored independently in PostgreSQL. The first startup seeds an
active version from code and environment defaults. Every chat request resolves the active
version before routing, so a promoted version applies to the next request without a
service restart. MCP and model credentials remain environment-managed; the UI stores and
returns allowlisted secret references only (`DEV_SECRET_REFS`).

## Testing RBAC with sample prompts

Use the OneView UI at `http://localhost:3000`. Sign in as one demo user, run the prompts
below, sign out, and repeat them with another role. Expand **Execution history and request
details** after a successful Skill response to inspect the selected Skill, MCP tool path,
citations, latency, and trace ID.

The issue-update and next-action prompts modify seeded data. Use them only when mutation is
intended; changing the prompt note or recommendation makes the test record easy to
identify.

| Prompt | Sales | Support | Operations | Admin |
| --- | --- | --- | --- | --- |
| `Show open issues for Client X` | Allowed | Allowed | Allowed | Allowed |
| `Show the Customer 360 view for Client X` | Allowed | Allowed | Allowed | Allowed |
| `Triage issue #2` | Allowed | Allowed | Allowed | Allowed |
| `Update issue #2 to open with note: RBAC support test` | **Denied (403)** | Allowed | Allowed | Allowed |
| `Create a next action for issue #2: Schedule the RCA review` | **Denied (403)** | **Denied (403)** | Allowed | Allowed |

Additional role checks:

- Sign in as `sales.demo` and run the issue-update and next-action prompts. The UI should
  show the authorization error and no prohibited MCP write should occur.
- Sign in as `support.demo`. The issue update should succeed through `issue.update`, while
  next-action creation should still be denied.
- Sign in as `operations.demo`. Both write prompts should succeed, and the execution
  details should list the corresponding write tool.
- Sign in as `admin.demo`. Both writes should succeed, and the **Dev control** link should
  be visible. Opening `/dashboard/dev` as a non-admin should fail at the API policy layer.
- Run `Draft outreach about the renewal for Client X` to create a human-approval request.
  A request creator can act on their own request; Operations and Admin can review requests
  across users.

Expected enforcement is intentionally duplicated:

1. FastAPI dependencies protect direct API write routes.
2. The tool gateway checks the same role policy before sending any MCP call.

Therefore, even if Gemini selects a write workflow for a read-only user, the tool call is
denied before reaching the MCP server.

### Useful non-mutating demonstration prompts

| Prompt | Expected workflow/result |
| --- | --- |
| `Show open issues for Client X` | Customer lookup followed by open-issue retrieval |
| `Create an escalation summary for Client X` | Executive summary, risk, missing information, and recommended action |
| `Run a health check for Client X` | Deterministic score, classification, factors, and recommendation |
| `Show the Customer 360 view for Client X` | Profile, contacts, products, subscription context, and open issues |
| `Prepare an executive briefing for Client X` | Grounded meeting risks and talking points |
| `Triage issue #2` | Issue history, priority assessment, and next-action recommendation |

## LLM tool selection and safety boundaries

The model selects one enabled reusable workflow and an explicit, minimal set of MCP tools
from that workflow's catalog. Its decision is constrained to a JSON schema and validated
by Pydantic. Plans are rejected when they name a disabled or unknown workflow, omit a
required capability, contain duplicates, or include a tool outside the selected Skill's
allowlist. The execution gateway then prevents the Skill from invoking a business tool
that was not selected in the model's plan, while independently applying RBAC.

The plan affects execution rather than serving only as metadata. For example, issue
triage always needs `issue.lookup`, but Gemini can choose `issue.summary` or
`issue.updates` for history and can omit `next_actions.lookup` when the user did not ask
about existing actions. The response and trace retain both `planned_tools` and the actual
`tool_calls`, making the decision auditable.

The model never receives authority directly: its plan narrows the execution surface but
cannot expand the configured Skill allowlist or the authenticated user's permissions.

## Why MCP is useful

MCP provides a standard, discoverable contract between the agent and Acme's operational
capabilities. The agent consumes tool names, descriptions, and input/output schemas; it
does not contain PostgreSQL queries or database credentials. The standalone MCP server
owns the parameterized SQL, typed results, and tool-level audit writes.

This separation is useful because:

- The same Acme tools can be discovered and reused by another MCP-compatible agent.
- Database and tool implementations can change without rewriting the model-selection
  layer, provided their published contracts remain compatible.
- Tool discovery and schema validation can be evaluated independently of prompts and
  model behavior.
- Security remains deterministic: the policy gateway checks the authenticated role and
  the selected Skill's allowlist before an MCP request is sent.
- The agent can reason dynamically about capabilities without receiving direct database
  access or permission to invent new operations.

In short, the LLM decides which bounded capability is appropriate, the gateway decides
whether the user may invoke it, and the MCP server defines and executes the capability.

## Reusable skills

OneView routes explicit assistant intents to nine reusable classes: customer escalation
summary, Customer 360, executive briefing, customer health check, issue triage, issue
update, next-action creation, customer outreach approval, and escalation approval. Issue
updates are limited to Support, Operations, and Admin; next-action creation is limited to
Operations and Admin. Every skill run is written to `skill_executions` with its actor,
sanitized input/output, elapsed milliseconds, and the same trace ID attached to its
LangSmith run.

Health scoring is deterministic and starts at 100. It subtracts fixed penalties for churn risk, a renewal within 30 days, critical issues, missing primary contacts, missing SLA assignments, and multiple active issues. Scores are Green at 90–100, Amber at 70–89, and Red below 70.

Outreach drafts and escalation plans are stored in PostgreSQL as approval requests.
They are the two Human-in-the-Loop skills: `customer_outreach_approval` completes as
an email sent after approval, while `escalation_approval` completes as an escalation
initiated after approval. Operations and Admin users can approve, reject, or request
changes. The Admin control plane reports lifetime totals and the 50 newest decisions,
including repeated revision requests. In this demo, “email sent” is an application
completion status; it is not delivery confirmation from an external email provider.

## Trade-offs and limitations

| Decision | Rationale | Trade-off |
| --- | --- | --- |
| Schema-constrained LLM workflow selection | Demonstrates dynamic reasoning while keeping the execution surface bounded | Less flexible than giving the model an unrestricted tool loop |
| Deterministic no-key mode | Keeps infrastructure demos and isolated tests usable without external credentials | It is not the assessment-compliant agent mode; Gemini must be enabled for the assessed flow |
| Redis for the latest 10 turns with a one-hour TTL | Fast, inexpensive session continuity with automatic expiry | Context can expire or be evicted and must never be treated as authoritative |
| PostgreSQL for operational and governance data | Provides durable history, integrity, joins, and auditable records | Adds schema migration and service-startup complexity |
| Two authorization boundaries | Prevents an API route or model decision from bypassing tool policy | Policies must remain synchronized and are tested as a role matrix |
| Optional LangSmith plus local trace records | The app remains observable without requiring a hosted account | Full hosted trace visualization is unavailable when the key is omitted |
| External Gemini inference | Avoids running a large local model and provides structured-output support | Requires an API key and outbound connectivity; the application services still run through local Compose |
| Simulated outreach delivery | Demonstrates approval and completion state without external side effects | “Sent” is a prototype status, not confirmation from an email provider |
| Keycloak `start-dev` | Makes the local assessment reproducible with imported demo users | Production deployment would require hardened Keycloak configuration and secret management |

## AI tool usage notes

A full written account of development-time AI assistance, Plan mode iteration, review,
UI testing, security testing, automated testing, and manual verification is available in
[AI_USAGE.md](AI_USAGE.md).

| AI/tooling component | How it is used | Guardrail |
| --- | --- | --- |
| Gemini | Selects one enabled workflow, extracts typed arguments, and optionally polishes grounded narrative output | JSON Schema validation, enabled-workflow validation, Skill tool allowlists, and independent RBAC |
| MCP | Publishes discoverable Acme tool contracts and executes PostgreSQL-backed operations | The agent has no direct database connection; every invocation passes through policy checks |
| Reusable Skills | Orchestrate repeatable multi-tool workflows such as escalation summary, health check, and issue triage | Typed outputs, bounded tool paths, citations, execution records, and human approval for consequential workflows |
| LangSmith | Receives correlated model/Skill traces when configured | Telemetry failure never changes a successful operational response |
| OpenAI Codex | Assisted with planning, implementation, code review, documentation, and test execution | Work was iterated in explicit steps; generated changes were inspected against the brief and verified |
| Cursor | Supported in-editor navigation, incremental Python/TypeScript edits, refactoring, and UI iteration | Suggestions were reviewed with nearby schemas, policies, call sites, and tests before being retained |

## Database initialization and upgrades

The files under `postgres/init` create a fresh database. PostgreSQL only runs them for a
new data directory. For existing volumes, Compose runs the idempotent scripts under
`postgres/migrations` before starting the MCP server and backend, so a normal rebuild
upgrades the schema without deleting existing records:

```sh
docker compose up --build
```

To deliberately reset all local demo data, run `docker compose down -v` before starting
the stack again. That reset is destructive and is not required for routine schema upgrades.

## Tests

For the backend test layer: `cd backend && python -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest -q`.

For a manual evaluator walkthrough:

1. Confirm `http://localhost:8000/api/health` reports the service dependencies.
2. Log in with each demo account and run the RBAC matrix above.
3. For successful responses, inspect tools, citations, trace ID, and duration.
4. For denied responses, confirm the UI reports authorization failure and retry the same
   prompt with an allowed role.
5. As Admin, open `/dashboard/dev` to inspect runtime configuration, evaluation results,
   trace history, feedback flags, and recent audit activity.
6. Run the backend test suite and retain the output as automated evidence.

Compose runs the durable `eval-worker` alongside the API. The worker claims queued
evaluation jobs from PostgreSQL, runs fixture-backed scenarios without touching live
customer data, validates the configured MCP tool contract, and records the result used
by the promotion gate.

See [architecture.md](docs/architecture.md), [auth-flow.md](docs/auth-flow.md), [chat-sequence.md](docs/chat-sequence.md), and [mcp-sequence.md](docs/mcp-sequence.md) for architecture and service flows. The deterministic demo dataset contains three customers and five issues plus contacts, subscriptions, products, and SLA assignments.
