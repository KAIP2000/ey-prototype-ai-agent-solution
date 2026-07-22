"""Non-authoritative short-lived chat context; source-of-truth remains PostgreSQL."""

import json
from typing import Any


class SessionMemory:
    def __init__(self, redis_client: Any = None, ttl_seconds: int = 3600):
        self.redis = redis_client
        self.ttl_seconds = ttl_seconds
        self._fallback: dict[str, list[dict[str, Any]]] = {}

    async def append(self, session_id: str, item: dict[str, Any]) -> None:
        if self.redis is None:
            self._fallback.setdefault(session_id, []).append(item)
            self._fallback[session_id] = self._fallback[session_id][-10:]
            return
        key = f"acme:session:{session_id}"
        await self.redis.rpush(key, json.dumps(item))
        await self.redis.ltrim(key, -10, -1)
        await self.redis.expire(key, self.ttl_seconds)

    async def recent(self, session_id: str) -> list[dict[str, Any]]:
        if self.redis is None:
            return self._fallback.get(session_id, [])
        values = await self.redis.lrange(f"acme:session:{session_id}", 0, -1)
        return [json.loads(value) for value in values]
