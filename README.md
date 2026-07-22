# OneView Web App | ACME Operations

OneView is ACME Operations' internal operational intelligence platform, built by the Forward Deployed Engineering team. It provides role-based Sales, Support, and Operations workspaces over one shared customer view.

## Start locally

1. Optionally copy `.env.example` to `.env` and add `GEMINI_API_KEY` and `LANGSMITH_API_KEY`.
2. Run `docker compose up --build` from this directory.
3. Open `http://localhost:3000`; Keycloak is at `http://localhost:8080` and the API health response is at `http://localhost:8000/api/health`.

The stack has working no-key demo behavior for grounded customer reads. Gemini and LangSmith become active when their keys are set. Keycloak imports demo users automatically:

| User | Password | Role |
| --- | --- | --- |
| `sales.demo` | `demo-sales` | `sales_user` |
| `support.demo` | `demo-support` | `support_user` |
| `operations.demo` | `demo-operations` | `operations_user` |
| `admin.demo` | `demo-admin` | `admin` |

## Roles

- `sales_user`: customer and issue reads only.
- `support_user`: reads plus issue updates.
- `operations_user`: all operational actions, including next actions.
- `admin`: all v1 actions and the Operations workspace.

The API and agent tool gateway independently evaluate the same centralized policy functions. Every write and chat execution produces an audit event. Redis is session-only and never authoritative.

## Tests

For the backend test layer: `cd backend && python -m venv .venv && .venv/bin/pip install -e '.[dev]' && .venv/bin/pytest -q`.

See [architecture.md](docs/architecture.md), [auth-flow.md](docs/auth-flow.md), [chat-sequence.md](docs/chat-sequence.md), and [mcp-sequence.md](docs/mcp-sequence.md) for architecture and service flows. V1 intentionally limits the dataset to three customers and five issues.
