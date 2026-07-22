from dataclasses import dataclass
from os import getenv
from typing import Optional


@dataclass(frozen=True)
class Settings:
    keycloak_url: str = getenv("KEYCLOAK_URL", "http://keycloak:8080")
    keycloak_jwks_url: str = getenv("KEYCLOAK_JWKS_URL", "http://keycloak:8080/realms/acme/protocol/openid-connect/certs")
    keycloak_audience: str = getenv("KEYCLOAK_AUDIENCE", "acme-api")
    keycloak_issuer: str = getenv("KEYCLOAK_ISSUER", "http://localhost:8080/realms/acme")
    database_url: str = getenv("DATABASE_URL", "postgresql+asyncpg://acme:acme_dev_password@postgres:5432/acme")
    redis_url: str = getenv("REDIS_URL", "redis://redis:6379/0")
    mcp_url: str = getenv("MCP_URL", "http://mcp-server:8001")
    gemini_api_key: Optional[str] = getenv("GEMINI_API_KEY")
    gemini_model: str = getenv("GEMINI_MODEL", "")
    langsmith_project: str = getenv("LANGSMITH_PROJECT", "acme-agentic-assistant")
    langsmith_workspace_id: Optional[str] = getenv("LANGSMITH_WORKSPACE_ID")


settings = Settings()
