"""Communication layer for agent coordination — Redis-backed message bus, task queue, shared state."""

from .message_bus import MessageBus, Event, CHANNELS
from .task_queue import TaskQueue, Task, TaskPriority
from .shared_state import SharedState

__all__ = [
    "MessageBus", "Event", "CHANNELS",
    "TaskQueue", "Task", "TaskPriority",
    "SharedState",
]
