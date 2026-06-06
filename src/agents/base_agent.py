"""Base agent class for all HFT system agents."""

import asyncio
import logging
from abc import ABC, abstractmethod
from typing import Any

from src.communication.message_bus import MessageBus, Event, CHANNELS
from src.communication.shared_state import SharedState


class BaseAgent(ABC):
    """Abstract base for all autonomous agents.

    Provides event emission, status tracking, and a run-cycle loop
    with error recovery. Subclasses implement ``run_cycle()``.
    """

    def __init__(
        self,
        name: str,
        message_bus: MessageBus,
        shared_state: SharedState,
        config: dict[str, Any] | None = None,
    ) -> None:
        self.name = name
        self.message_bus = message_bus
        self.shared_state = shared_state
        self.config = config or {}
        self._running = False
        self._logger = logging.getLogger(f"agent.{name}")

    # ── lifecycle ──────────────────────────────────────────────

    async def start(self) -> None:
        """Main lifecycle: setup → loop → teardown."""
        self._running = True
        self._logger.info(f"Agent {self.name} starting")
        await self.on_start()
        await self.update_status("running")

        cycle_interval = self.config.get("cycle_interval_seconds", 60)

        consecutive_errors = 0
        while self._running:
            try:
                await self.run_cycle()
                consecutive_errors = 0
            except asyncio.CancelledError:
                break
            except Exception as e:
                consecutive_errors += 1
                self._logger.error(f"Cycle error (#{consecutive_errors}): {e}", exc_info=True)
                # Exponential backoff: 60s, 120s, 240s... up to 600s
                backoff = min(60 * (2 ** (consecutive_errors - 1)), 600)
                await asyncio.sleep(backoff)

            await asyncio.sleep(cycle_interval)

        await self.on_stop()
        await self.update_status("stopped")
        self._logger.info(f"Agent {self.name} stopped")

    async def stop(self) -> None:
        self._running = False

    # ── hooks for subclasses ──────────────────────────────────

    async def on_start(self) -> None:
        """Override for setup work."""

    async def on_stop(self) -> None:
        """Override for cleanup work."""

    @abstractmethod
    async def run_cycle(self) -> None:
        """Core work executed each cycle. Must be implemented."""

    # ── utilities ─────────────────────────────────────────────

    async def emit_event(self, event_type: str, data: dict[str, Any]) -> None:
        """Publish an event to this agent's channel."""
        # Derive channel from agent name prefix
        channel_map = {
            "data_engineer": CHANNELS["data"],
            "optimization_engineer": CHANNELS["optimization"],
            "performance_analyst": CHANNELS["analysis"],
            "strategy_engineer": CHANNELS["engineering"],
            "risk_officer": CHANNELS["risk"],
            "operations_manager": CHANNELS["operations"],
        }
        channel = channel_map.get(self.name, CHANNELS["orchestrator"])
        event = Event(type=event_type, source=self.name, data=data)
        await self.message_bus.publish(channel, event)

    async def update_status(self, status: str, details: dict[str, Any] | None = None) -> None:
        """Store agent status in shared state."""
        await self.shared_state.set(f"agent:{self.name}:status", {
            "status": status,
            "details": details or {},
        })
