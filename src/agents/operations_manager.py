"""Operations Manager Agent — deploys approved changes and reports to owner.

Invokes Claude Code CLI to update config files, verify consistency,
and produce deployment reports.
"""

import json
import logging
from pathlib import Path
from typing import Any, Optional

from src.agents.claude_agent import ClaudeAgent, AgentResult, load_system_prompt, extract_json_from_output
from src.agents.session_manager import SessionManager
from knowledge.knowledge_base import KnowledgeBase

logger = logging.getLogger(__name__)

AGENT_NAME = "operations_manager"
INBOX = Path("workspace/inbox/operations_manager")
OUTBOX = Path("workspace/outbox/operations_manager")


class OperationsManagerAgent:
    """Deploys approved changes and reports to the project owner."""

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

    async def deploy_changes(
        self,
        approved_changes: dict,
        risk_review: dict,
    ) -> Optional[dict]:
        """Deploy approved changes to config files."""
        task_brief = {
            "task": "deploy_approved_changes",
            "approved_changes": approved_changes,
            "risk_review": risk_review,
            "current_version": self.knowledge.get_latest_version(),
            "instructions": (
                "Deploy the approved changes. Update all config files "
                "(backtest_config.json, trading_parameters.json, and any others). "
                "Verify consistency across all config files as documented in CLAUDE.md. "
                "Record the new version in knowledge/strategy_versions/. "
                "Write your deployment report to workspace/outbox/operations_manager/report.json "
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

        report = self._parse_output(result)
        if report:
            logger.info(f"Deployment: {report.get('deployment_status', 'unknown')}")

        return report

    def _parse_output(self, result: AgentResult) -> Optional[dict]:
        outbox_file = OUTBOX / "report.json"
        if outbox_file.exists():
            try:
                with open(outbox_file, encoding="utf-8") as f:
                    data = json.load(f)
                if "deployment_status" in data:
                    return data
            except (json.JSONDecodeError, KeyError):
                pass

        if result.output:
            data = extract_json_from_output(result.output, "deployment_status")
            if data:
                OUTBOX.mkdir(parents=True, exist_ok=True)
                with open(outbox_file, "w") as f:
                    json.dump(data, f, indent=2, default=str)
                return data

        logger.error("Failed to parse operations manager output")
        return None
