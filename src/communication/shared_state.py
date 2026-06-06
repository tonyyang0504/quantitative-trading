"""Redis-backed shared state for distributed agent coordination."""

import json
import logging
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Optional

logger = logging.getLogger(__name__)


class SharedState:
    """Distributed key-value state store with locking."""

    def __init__(self, redis_url: str = "redis://localhost:6379/0",
                 prefix: str = "hft:state"):
        self._redis_url = redis_url
        self._prefix = prefix
        self._redis = None

    async def connect(self):
        import redis.asyncio as aioredis
        self._redis = aioredis.from_url(self._redis_url, decode_responses=True)
        logger.info("SharedState connected to Redis")

    def _key(self, key: str) -> str:
        return f"{self._prefix}:{key}"

    async def get(self, key: str) -> Optional[Any]:
        """Retrieve a value (JSON-deserialized)."""
        raw = await self._redis.get(self._key(key))
        if raw is None:
            return None
        try:
            return json.loads(raw)
        except json.JSONDecodeError:
            return raw

    async def set(self, key: str, value: Any, ttl: Optional[int] = None) -> None:
        """Store a value (JSON-serialized). Optional TTL in seconds."""
        serialized = json.dumps(value, default=str)
        if ttl:
            await self._redis.setex(self._key(key), ttl, serialized)
        else:
            await self._redis.set(self._key(key), serialized)

    async def delete(self, key: str) -> None:
        await self._redis.delete(self._key(key))

    async def get_strategy_version(self, version_id: str) -> Optional[dict]:
        return await self.get(f"strategy_version:{version_id}")

    async def set_strategy_version(self, version_id: str, data: dict) -> None:
        await self.set(f"strategy_version:{version_id}", data)

    async def get_factory_status(self) -> dict:
        """Get overall system status."""
        status = await self.get("factory_status") or {}
        return status

    async def set_factory_status(self, status: dict) -> None:
        await self.set("factory_status", status)

    @asynccontextmanager
    async def acquire_lock(self, name: str, timeout: int = 30) -> AsyncIterator[bool]:
        """Distributed lock via Redis."""
        lock = self._redis.lock(f"{self._prefix}:lock:{name}", timeout=timeout)
        acquired = await lock.acquire(blocking=True, blocking_timeout=timeout)
        try:
            yield acquired
        finally:
            if acquired:
                try:
                    await lock.release()
                except Exception:
                    pass

    async def close(self):
        if self._redis:
            await self._redis.close()
