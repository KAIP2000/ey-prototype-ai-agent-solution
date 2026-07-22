# Architecture

```mermaid
flowchart LR
  UI[Next.js UI] -->|OIDC| KC[Keycloak]
  UI -->|JWT| API[FastAPI]
  API --> POL[Central policy layer]
  API --> MAF[Microsoft Agent Framework runtime]
  MAF --> MCP[Acme MCP server]
  MCP --> DB[(PostgreSQL)]
  API --> MEM[(Redis session memory)]
  API --> GEM[Gemini 2.5]
  API --> LS[LangSmith]
```

Authorization is applied twice: FastAPI dependencies call `auth_policies.py`; the agent tool gateway calls `tool_policies.py` before any MCP request. PostgreSQL writes, including MCP calls and chat audit events, are written to `audit_logs`.

| Requirement | Implementation |
| --- | --- |
| Agent runtime | Microsoft Agent Framework dependency and bounded runtime adapter |
| LLM | Gemini 2.5 provider wrapper |
| Authentication/RBAC | Keycloak + centralized `app/policies` |
| Memory/database | Redis TTL session data + PostgreSQL |
| Tools | standalone streamable-HTTP Acme MCP server |
| Skill/observability | escalation schema + LangSmith adapter |
| Deployment/UI/evaluation | Docker Compose + Next.js + pytest scenarios |

