"""Dependency-aware health reporting; failures are represented, not hidden."""

import os

from app.config import settings


async def dependency_health() -> dict[str, str]:
    services = {"backend": "ok", "postgres": "unknown", "redis": "unknown", "keycloak": "unknown", "mcp": "unknown"}
    if os.getenv("ACME_TOOL_BACKEND", "memory") != "mcp":
        return services
    import asyncpg
    import httpx
    from redis import asyncio as redis
    try:
        connection = await asyncpg.connect(settings.database_url.replace("postgresql+asyncpg://", "postgresql://"), timeout=2)
        await connection.fetchval("SELECT 1")
        await connection.close()
        services["postgres"] = "ok"
    except Exception:
        services["postgres"] = "unavailable"
    try:
        client = redis.from_url(settings.redis_url, socket_connect_timeout=2)
        await client.ping()
        await client.aclose()
        services["redis"] = "ok"
    except Exception:
        services["redis"] = "unavailable"
    async with httpx.AsyncClient(timeout=2) as client:
        for name, url in {
            "keycloak": f"{settings.keycloak_url}/realms/acme/.well-known/openid-configuration",
            "mcp": f"{settings.mcp_url.removesuffix('/mcp')}/health",
        }.items():
            try:
                services[name] = "ok" if (await client.get(url)).is_success else "unavailable"
            except httpx.HTTPError:
                services[name] = "unavailable"
    return services
