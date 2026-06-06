"""Redis pub/sub message bus for inter-agent event communication."""

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Coroutine

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


# Standard channels for the HFT agent team
CHANNELS = {
    "data": "hft:data",
    "backtest": "hft:backtest",
    "optimization": "hft:optimization",
    "analysis": "hft:analysis",
    "engineering": "hft:engineering",
    "risk": "hft:risk",
    "operations": "hft:operations",
    "orchestrator": "hft:orchestrator",
}


class Event(BaseModel):
    """Typed event for inter-agent communication."""
    type: str
    source: str
    data: dict[str, Any] = Field(default_factory=dict)
    timestamp: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class MessageBus:
    """Redis-backed pub/sub event bus."""

    def __init__(self, redis_url: str = "redis://localhost:6379/0"):
        self._redis_url = redis_url
        self._redis = None
        self._pubsub = None
        self._handlers: dict[str, list[Callable[[Event], Coroutine]]] = {}
        self._listen_task: asyncio.Task | None = None
        self._running = False

    async def connect(self):
        """Initialize Redis connection."""
        import redis.asyncio as aioredis
        self._redis = aioredis.from_url(self._redis_url, decode_responses=True)
        self._pubsub = self._redis.pubsub()
        logger.info("MessageBus connected to Redis")

    async def publish(self, channel: str, event: Event) -> None:
        """Publish event to a channel."""
        if not self._redis:
            raise RuntimeError("MessageBus not connected")
        await self._redis.publish(channel, event.model_dump_json())
        logger.debug(f"Published {event.type} to {channel}")

    async def subscribe(self, channel: str, callback: Callable[[Event], Coroutine]) -> None:
        """Register an async handler for a channel."""
        if channel not in self._handlers:
            self._handlers[channel] = []
            if self._pubsub:
                await self._pubsub.subscribe(channel)
        self._handlers[channel].append(callback)
        logger.info(f"Subscribed to {channel}")

    async def start_listening(self) -> None:
        """Start background listener loop."""
        self._running = True
        self._listen_task = asyncio.create_task(self._listen_loop())

    async def _listen_loop(self) -> None:
        """Internal loop that polls Redis and invokes handlers."""
        while self._running:
            try:
                if self._pubsub:
                    message = await self._pubsub.get_message(
                        ignore_subscribe_messages=True, timeout=1.0
                    )
                    if message and message["type"] == "message":
                        channel = message["channel"]
                        try:
                            event = Event.model_validate_json(message["data"])
                        except Exception:
                            logger.warning(f"Invalid event JSON on {channel}")
                            continue

                        for handler in self._handlers.get(channel, []):
                            try:
                                await handler(event)
                            except Exception as e:
                                logger.error(f"Handler error on {channel}: {e}")
                else:
                    await asyncio.sleep(1)
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(f"MessageBus listen error: {e}")
                await asyncio.sleep(5)

    async def stop(self) -> None:
        """Graceful shutdown."""
        self._running = False
        if self._listen_task:
            self._listen_task.cancel()
            try:
                await self._listen_task
            except asyncio.CancelledError:
                pass
        if self._pubsub:
            await self._pubsub.close()
        if self._redis:
            await self._redis.close()
        logger.info("MessageBus stopped")
