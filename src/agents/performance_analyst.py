"""Performance Analyst Agent — deep analysis of backtest/optimization results.

Invokes Claude Code CLI to analyze results with full historical context.
Produces findings that drive strategy evolution.
"""

import json
import logging
from pathlib import Path
from typing import Any, Optional

from src.agents.claude_agent import ClaudeAgent, AgentResult, load_system_prompt, extract_json_from_output
from src.agents.session_manager import SessionManager
from knowledge.knowledge_base import KnowledgeBase

logger = logging.getLogger(__name__)

AGENT_NAME = "performance_analyst"
INBOX = Path("workspace/inbox/performance_analyst")
OUTBOX = Path("workspace/outbox/performance_analyst")


class PerformanceAnalystAgent:
    """Analyzes backtest and optimization results with historical context."""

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

    async def analyze_results(
        self,
        backtest_results_dir: str,
        optimization_results_dir: str | None = None,
    ) -> Optional[dict]:
        """Run full analysis cycle.

        1. Build context from knowledge base
        2. Write task to inbox
        3. Invoke Claude Code
        4. Read output from outbox
        5. Save findings to knowledge base
        """
        # Build task brief with historical context
        context = self.knowledge.build_context()
        task_brief = {
            "task": "analyze_results",
            "backtest_results_dir": backtest_results_dir,
            "optimization_results_dir": optimization_results_dir,
            "historical_context": context,
            "instructions": (
                "Analyze the backtest and optimization results. "
                "Read the metrics CSV and trade CSV files in the results directory using the Read tool. "
                "Compare against prior strategy versions in the historical context. "
                "IMPORTANT: You MUST write your analysis as a JSON file to workspace/outbox/performance_analyst/analysis.json using the Write tool. "
                "Create the directory if it doesn't exist. "
                "The JSON must have this structure: "
                "{\"summary\": \"one paragraph\", \"findings\": [{\"id\": \"finding_001\", \"severity\": \"high\", "
                "\"title\": \"short description\", \"evidence\": \"data\", \"recommendation\": \"action\"}]}"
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
        analysis = self._parse_output(result)
        if analysis:
            self._save_findings(analysis)

        return analysis

    def _parse_output(self, result: AgentResult) -> Optional[dict]:
        """Read analysis from outbox file or extract from stdout."""
        # Primary: check outbox file
        outbox_file = OUTBOX / "analysis.json"
        if outbox_file.exists():
            try:
                with open(outbox_file, encoding="utf-8") as f:
                    data = json.load(f)
                if "findings" in data:
                    logger.info(f"Read analysis from outbox: {len(data['findings'])} findings")
                    return data
            except (json.JSONDecodeError, KeyError, UnicodeDecodeError) as e:
                logger.warning(f"Failed to parse outbox file: {e}")

        # Fallback: extract from stdout
        if result.output:
            logger.info(f"Analyst output length: {len(result.output)} chars")
            logger.info(f"Analyst output preview: {result.output[:500]}")
            data = extract_json_from_output(result.output, "findings")
            if data:
                OUTBOX.mkdir(parents=True, exist_ok=True)
                with open(outbox_file, "w") as f:
                    json.dump(data, f, indent=2, default=str)
                return data
            # Try extracting with "summary" key as fallback
            data = extract_json_from_output(result.output, "summary")
            if data and "findings" in data:
                OUTBOX.mkdir(parents=True, exist_ok=True)
                with open(outbox_file, "w") as f:
                    json.dump(data, f, indent=2, default=str)
                return data

        logger.error(f"Failed to parse analyst output. Output empty: {not result.output}")
        return None

    def _save_findings(self, analysis: dict) -> None:
        """Save each finding to the knowledge base."""
        for finding in analysis.get("findings", []):
            finding_id = finding.get("id", f"finding_{len(self.knowledge.get_all_findings()):04d}")
            self.knowledge.save_finding(finding_id, finding)
            logger.info(f"Saved finding: {finding_id} — {finding.get('title', '')}")
