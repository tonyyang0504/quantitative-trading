"""Risk Officer Agent — validates changes before deployment.

Invokes Claude Code CLI to review proposed changes, compare
before/after backtest results, and approve or reject.
"""

import json
import logging
from pathlib import Path
from typing import Any, Optional

from src.agents.claude_agent import ClaudeAgent, AgentResult, load_system_prompt, extract_json_from_output
from src.agents.session_manager import SessionManager
from knowledge.knowledge_base import KnowledgeBase

logger = logging.getLogger(__name__)

AGENT_NAME = "risk_officer"
INBOX = Path("workspace/inbox/risk_officer")
OUTBOX = Path("workspace/outbox/risk_officer")


class RiskOfficerAgent:
    """Reviews and approves/rejects proposed strategy changes."""

    def __init__(
        self,
        claude: ClaudeAgent,
        session_manager: SessionManager,
        knowledge: KnowledgeBase,
    ):
        self.claude = claude
        self.session_manager = session_manager
        self.knowledge = knowledge
        self._system_prompt = load_system_prompt(AGENT_NAME)

    async def review_changes(
        self,
        changes: dict,
        before_results: dict | None = None,
        after_results: dict | None = None,
    ) -> Optional[dict]:
        """Review proposed changes and return approval decision."""
        task_brief = {
            "task": "review_changes",
            "proposed_changes": changes,
            "before_results": before_results,
            "after_results": after_results,
            "current_version": self.knowledge.get_latest_version(),
            "version_history": self.knowledge.get_version_summary(),
            "instructions": (
                "Review the proposed strategy changes. Check risk limits, "
                "compare before/after results, and decide whether to approve. "
                "Write your review to workspace/outbox/risk_officer/review.json "
                "following the format in your system prompt."
            ),
        }

        INBOX.mkdir(parents=True, exist_ok=True)
        with open(INBOX / "task.json", "w") as f:
            json.dump(task_brief, f, indent=2, default=str)

        session_id = await self.session_manager.get_session(AGENT_NAME)
        result = await self.claude.invoke_with_retry(
            prompt=json.dumps(task_brief),
            session_id=session_id,
            system_prompt=self._system_prompt,
        )

        if result.success and result.session_id:
            await self.session_manager.save_session(AGENT_NAME, result.session_id)

        return self._parse_output(result)

    def _parse_output(self, result: AgentResult) -> Optional[dict]:
        outbox_file = OUTBOX / "review.json"
        if outbox_file.exists():
            try:
                with open(outbox_file, encoding="utf-8") as f:
                    data = json.load(f)
                if "decision" in data:
                    return data
            except (json.JSONDecodeError, KeyError):
                pass

        if result.output:
            data = extract_json_from_output(result.output, "decision")
            if data:
                OUTBOX.mkdir(parents=True, exist_ok=True)
                with open(outbox_file, "w") as f:
                    json.dump(data, f, indent=2, default=str)
                return data

        logger.error("Failed to parse risk officer output")
        return None
