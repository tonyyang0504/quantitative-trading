"""Strategy Engineer Agent — implements code changes based on analyst findings.

Invokes Claude Code CLI to modify strategy code, then records
the changes in the knowledge base.
"""

import json
import logging
from pathlib import Path
from typing import Any, Optional

from src.agents.claude_agent import ClaudeAgent, AgentResult, load_system_prompt, extract_json_from_output
from src.agents.session_manager import SessionManager
from knowledge.knowledge_base import KnowledgeBase

logger = logging.getLogger(__name__)

AGENT_NAME = "strategy_engineer"
INBOX = Path("workspace/inbox/strategy_engineer")
OUTBOX = Path("workspace/outbox/strategy_engineer")


class StrategyEngineerAgent:
    """Implements code-level strategy changes based on analyst findings."""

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

    async def implement_changes(
        self,
        findings: list[dict],
        failed_experiments: list[dict] | None = None,
    ) -> Optional[dict]:
        """Implement the top-priority finding.

        Takes one finding at a time to keep changes surgical.
        """
        if not findings:
            logger.info("No findings to implement")
            return None

        # Pick highest-priority unaddressed finding
        finding = findings[0]

        current_version = self.knowledge.get_latest_version()
        task_brief = {
            "task": "implement_changes",
            "finding_to_address": finding,
            "current_version": current_version,
            "failed_experiments": failed_experiments or self.knowledge.get_failed_experiments(),
            "instructions": (
                f"Implement the recommended change from finding '{finding.get('title', '')}'. "
                "Read the current strategy code, make the minimal required change, "
                "run verification (python verification/run_all_verification.py), "
                "and write your change summary to workspace/outbox/strategy_engineer/changes.json "
                "following the format in your system prompt. "
                "IMPORTANT: If modifying parameters, update ALL config files (see CLAUDE.md for the list)."
            ),
        }

        # Write to inbox
        INBOX.mkdir(parents=True, exist_ok=True)
        with open(INBOX / "task.json", "w") as f:
            json.dump(task_brief, f, indent=2, default=str)

        # Invoke Claude
        session_id = await self.session_manager.get_session(AGENT_NAME)
        result = await self.claude.invoke_with_retry(
            prompt=json.dumps(task_brief),
            session_id=session_id,
            system_prompt=self._system_prompt,
        )

        if result.success and result.session_id:
            await self.session_manager.save_session(AGENT_NAME, result.session_id)

        # Read output
        changes = self._parse_output(result)
        if changes:
            self._record_changes(changes, finding)

        return changes

    def _parse_output(self, result: AgentResult) -> Optional[dict]:
        """Read changes from outbox file or extract from stdout."""
        outbox_file = OUTBOX / "changes.json"
        if outbox_file.exists():
            try:
                with open(outbox_file, encoding="utf-8") as f:
                    data = json.load(f)
                if "version_id" in data:
                    return data
            except (json.JSONDecodeError, KeyError):
                pass

        if result.output:
            data = extract_json_from_output(result.output, "version_id")
            if data:
                OUTBOX.mkdir(parents=True, exist_ok=True)
                with open(outbox_file, "w") as f:
                    json.dump(data, f, indent=2, default=str)
                return data

        logger.error("Failed to parse engineer output")
        return None

    def _record_changes(self, changes: dict, finding: dict) -> None:
        """Record changes in knowledge base."""
        version_id = changes.get("version_id", "unknown")

        # Save new version
        self.knowledge.save_version(version_id, {
            "version_id": version_id,
            "description": changes.get("description", ""),
            "parameters_changed": changes.get("parameters_changed", {}),
            "code_changes_summary": changes.get("code_changes_summary", ""),
            "finding_addressed": finding.get("id", ""),
            "verification_passed": changes.get("verification_passed", False),
        })

        # Mark finding as addressed
        finding_id = finding.get("id")
        if finding_id:
            self.knowledge.update_finding_status(
                finding_id, "addressed",
                resolution=f"Implemented in {version_id}"
            )

        logger.info(f"Recorded version {version_id}, addressed finding {finding_id}")
