import json

import pytest

from app.memory.session_memory import SessionMemory


class FakeRedis:
    def __init__(self):
        self.values: dict[str, list[str]] = {}
        self.expirations: dict[str, int] = {}

    async def rpush(self, key: str, value: str) -> None:
        self.values.setdefault(key, []).append(value)

    async def ltrim(self, key: str, start: int, end: int) -> None:
        values = self.values[key]
        self.values[key] = values[start:] if start < 0 else values[start:end + 1]

    async def expire(self, key: str, seconds: int) -> None:
        self.expirations[key] = seconds

    async def lrange(self, key: str, start: int, end: int) -> list[str]:
        values = self.values.get(key, [])
        return values[start:] if end == -1 else values[start:end + 1]


@pytest.mark.asyncio
async def test_redis_memory_keeps_ten_turns_and_refreshes_ttl():
    redis = FakeRedis()
    memory = SessionMemory(redis, ttl_seconds=3600)

    for turn in range(12):
        await memory.append("user-1:session-1", {"turn": turn})

    key = "acme:session:user-1:session-1"
    assert [json.loads(value)["turn"] for value in redis.values[key]] == list(range(2, 12))
    assert redis.expirations[key] == 3600
    assert await memory.recent("user-1:session-1") == [
        {"turn": turn} for turn in range(2, 12)
    ]
