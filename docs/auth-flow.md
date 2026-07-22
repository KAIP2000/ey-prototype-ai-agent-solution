# Authentication and authorization flow

```mermaid
sequenceDiagram
  participant U as User
  participant N as Next.js
  participant K as Keycloak
  participant A as FastAPI
  participant P as Policy module
  U->>N: Log in
  N->>K: Authorization Code + PKCE
  K-->>N: Access token with realm roles
  N->>A: Bearer JWT
  A->>K: Fetch signing key from JWKS
  A->>P: Normalize claims, evaluate action
  P-->>A: allow or deny
  A-->>N: protected response or 403
```

Demo identities are `sales.demo`, `support.demo`, and `admin.demo`. The passwords are development-only and declared in the automatic realm import.

