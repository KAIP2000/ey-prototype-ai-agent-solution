# Chat sequence

```mermaid
sequenceDiagram
  participant U as User
  participant API as FastAPI
  participant AG as Agent runtime
  participant MCP as Acme MCP
  participant DB as PostgreSQL
  participant G as Gemini 2.5
  participant L as LangSmith
  U->>API: POST /api/chat (JWT)
  API->>AG: authorized request and session context
  AG->>MCP: approved tools only
  MCP->>DB: customer/issues/updates
  DB-->>MCP: grounded records
  AG->>G: grounded synthesis when configured
  AG->>L: trace steps and latency
  AG-->>API: answer, citations, tools, trace ID
  API-->>U: ChatResponse
```

