# MCP sequence

```mermaid
sequenceDiagram
  participant G as Gemini planner
  participant A as Agent gateway
  participant P as Tool policy
  participant M as Acme MCP /mcp
  participant D as PostgreSQL
  G-->>A: selected workflow + explicit tool plan
  A->>P: planned? + Skill-allowed? + can_invoke_tool(user, tool)
  alt allowed
    P-->>A: allow
    A->>M: Streamable HTTP tool call
    M->>D: parameterized query + audit record
    D-->>M: typed result
    M-->>A: structured content
  else denied
    P-->>A: deny; no MCP call
  end
```
