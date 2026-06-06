"""Redis-backed priority task queue with retry and dead-letter support."""

import json
import time
import logging
import uuid
from datetime import datetime, timezone
from enum import IntEnum
from typing import Any, Optional

from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)


class TaskPriority(IntEnum):
    CRITICAL = 0
    HIGH = 1
    NORMAL = 2
    LOW = 3


class Task(BaseModel):
    """Task data structure for the work queue."""
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    type: str
    payload: dict[str, Any] = Field(default_factory=dict)
    priority: TaskPriority = TaskPriority.NORMAL
    status: str = "pending"  # pending, running, completed, failed
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    result: Optional[dict[str, Any]] = None
    error: Optional[str] = None
    max_retries: int = 3
    retries: int = 0


class TaskQueue:
    """Redis-backed priority queue for agent tasks."""

    def __init__(self, redis_url: str = "redis://localhost:6379/0",
                 queue_name: str = "hft:tasks"):
        self._redis_url = redis_url
        self._queue_name = queue_name
        self._data_prefix = f"{queue_name}:data"
        self._dlq_name = f"{queue_name}:dlq"
        self._redis = None

    async def connect(self):
        import redis.asyncio as aioredis
        self._redis = aioredis.from_url(self._redis_url, decode_responses=True)
        logger.info(f"TaskQueue connected: {self._queue_name}")

    async def submit(self, task_type: str, payload: dict[str, Any],
                     priority: TaskPriority = TaskPriority.NORMAL,
                     max_retries: int = 3) -> Task:
        """Submit a new task to the queue."""
        task = Task(type=task_type, payload=payload, priority=priority, max_retries=max_retries)
        score = float(priority) * 1e12 + time.time()
        await self._redis.zadd(self._queue_name, {task.id: score})
        await self._redis.hset(self._data_prefix, task.id, task.model_dump_json())
        logger.info(f"Submitted task {task.type} [{task.id[:8]}] priority={priority.name}")
        return task

    async def claim(self) -> Optional[Task]:
        """Claim the highest-priority pending task."""
        results = await self._redis.zrange(self._queue_name, 0, 0)
        if not results:
            return None

        task_id = results[0]
        await self._redis.zrem(self._queue_name, task_id)

        data = await self._redis.hget(self._data_prefix, task_id)
        if not data:
            return None

        task = Task.model_validate_json(data)
        task.status = "running"
        task.started_at = datetime.now(timezone.utc)
        await self._redis.hset(self._data_prefix, task_id, task.model_dump_json())
        logger.info(f"Claimed task {task.type} [{task_id[:8]}]")
        return task

    async def complete(self, task_id: str, result: dict[str, Any]) -> None:
        """Mark task as completed with result."""
        data = await self._redis.hget(self._data_prefix, task_id)
        if data:
            task = Task.model_validate_json(data)
            task.status = "completed"
            task.completed_at = datetime.now(timezone.utc)
            task.result = result
            await self._redis.hset(self._data_prefix, task_id, task.model_dump_json())
            logger.info(f"Completed task {task.type} [{task_id[:8]}]")

    async def fail(self, task_id: str, error: str) -> None:
        """Handle task failure with retry or DLQ."""
        data = await self._redis.hget(self._data_prefix, task_id)
        if not data:
            return

        task = Task.model_validate_json(data)
        task.retries += 1
        task.error = error

        if task.retries < task.max_retries:
            task.status = "pending"
            score = float(task.priority) * 1e12 + time.time()
            await self._redis.zadd(self._queue_name, {task_id: score})
            await self._redis.hset(self._data_prefix, task_id, task.model_dump_json())
            logger.warning(f"Retrying task {task.type} [{task_id[:8]}] (attempt {task.retries})")
        else:
            task.status = "failed"
            await self._redis.lpush(self._dlq_name, task.model_dump_json())
            await self._redis.hdel(self._data_prefix, task_id)
            logger.error(f"Task {task.type} [{task_id[:8]}] moved to DLQ after {task.retries} retries")

    async def get_status(self, task_id: str) -> Optional[Task]:
        data = await self._redis.hget(self._data_prefix, task_id)
        return Task.model_validate_json(data) if data else None

    async def get_pending_count(self) -> int:
        return await self._redis.zcard(self._queue_name)

    async def close(self):
        if self._redis:
            await self._redis.close()
