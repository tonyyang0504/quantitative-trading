"""Session persistence for Claude Code agent sessions."""

import logging
from src.communication.shared_state import SharedState

logger = logging.getLogger(__name__)

CLAUDE_AGENT_NAMES = [
    "performance_analyst",
    "strategy_engineer",
    "risk_officer",
    "operations_manager",
]


class SessionManager:
    """Store and retrieve Claude Code session IDs for resumption."""

    def __init__(self, shared_state: SharedState):
        self._shared_state = shared_state

    def _session_key(self, agent_name: str) -> str:
        return f"agent:session:{agent_name}"

    async def get_session(self, agent_name: str) -> str | None:
        return await self._shared_state.get(self._session_key(agent_name))

    async def save_session(self, agent_name: str, session_id: str) -> None:
        await self._shared_state.set(self._session_key(agent_name), session_id)
        logger.info(f"Saved session for {agent_name}: {session_id[:12]}...")

    async def reset_session(self, agent_name: str) -> None:
        await self._shared_state.delete(self._session_key(agent_name))
        logger.info(f"Reset session for {agent_name}")

    async def get_all_sessions(self) -> dict[str, str | None]:
        return {name: await self.get_session(name) for name in CLAUDE_AGENT_NAMES}
