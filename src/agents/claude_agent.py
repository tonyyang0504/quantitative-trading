"""Claude Code CLI wrapper for invoking Claude agents via subprocess.

Uses `claude -p --resume` for persistent sessions with file system access.
"""

import asyncio
import json
import logging
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)


@dataclass
class AgentResult:
    """Result from a Claude Code agent invocation."""
    success: bool
    output: str
    session_id: str | None = None
    error: str | None = None
    tokens_used: int = 0

    @classmethod
    def from_cli_output(cls, stdout: str, stderr: str, returncode: int) -> "AgentResult":
        """Parse Claude CLI JSON output."""
        if returncode != 0:
            return cls(success=False, output=stdout, error=stderr[:500])

        # Claude CLI with --output-format json wraps output
        try:
            data = json.loads(stdout)
            return cls(
                success=True,
                output=data.get("result", stdout),
                session_id=data.get("session_id"),
                tokens_used=data.get("usage", {}).get("total_tokens", 0),
            )
        except json.JSONDecodeError:
            # Plain text output (no JSON wrapper)
            return cls(success=True, output=stdout)


class ClaudeAgent:
    """Invokes Claude Code CLI as an async subprocess."""

    def __init__(
        self,
        model: str = "claude-sonnet-4-20250514",
        max_turns: int = 50,
        timeout_seconds: int = 600,
        cwd: str | None = None,
    ):
        self.model = model
        self.max_turns = max_turns
        self.timeout_seconds = timeout_seconds
        self.cwd = cwd or str(Path.cwd())

    async def invoke(
        self,
        prompt: str,
        session_id: str | None = None,
        system_prompt: str | None = None,
        cwd: str | None = None,
    ) -> AgentResult:
        """Invoke Claude Code CLI with a prompt.

        Args:
            prompt: Task input (passed via stdin)
            session_id: Resume an existing session
            system_prompt: System prompt text (passed as CLI flag)
            cwd: Working directory for the subprocess
        """
        cmd = [
            "claude", "-p",
            "--output-format", "json",
            "--max-turns", str(self.max_turns),
            "--allowedTools", "Read,Write,Edit,Bash,Glob,Grep",
        ]
        if session_id:
            cmd.extend(["--resume", session_id])
        if system_prompt:
            cmd.extend(["--system-prompt", system_prompt])
        if self.model:
            cmd.extend(["--model", self.model])

        working_dir = cwd or self.cwd
        logger.info(f"Invoking Claude CLI (session={session_id[:12] + '...' if session_id else 'new'})")

        try:
            process = await asyncio.create_subprocess_exec(
                *cmd,
                stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
                cwd=working_dir,
            )

            stdout_bytes, stderr_bytes = await asyncio.wait_for(
                process.communicate(input=prompt.encode()),
                timeout=self.timeout_seconds,
            )

            stdout = stdout_bytes.decode("utf-8", errors="replace")
            stderr = stderr_bytes.decode("utf-8", errors="replace")

            result = AgentResult.from_cli_output(stdout, stderr, process.returncode)
            if result.success:
                logger.info(
                    f"Claude CLI completed: success=True, "
                    f"tokens={result.tokens_used}, session={result.session_id}"
                )
            else:
                logger.error(
                    f"Claude CLI failed: returncode={process.returncode}, "
                    f"stderr={stderr[:300]}, stdout={stdout[:200]}"
                )
            return result

        except asyncio.TimeoutError:
            logger.error(f"Claude CLI timed out after {self.timeout_seconds}s")
            try:
                process.kill()
                await process.wait()
            except Exception:
                pass
            return AgentResult(success=False, output="", error=f"Timeout after {self.timeout_seconds}s")

        except FileNotFoundError:
            logger.error("Claude CLI not found — is 'claude' installed and on PATH?")
            return AgentResult(success=False, output="", error="Claude CLI not found")

        except Exception as e:
            logger.error(f"Claude CLI error: {e}")
            return AgentResult(success=False, output="", error=str(e))

    async def invoke_with_retry(
        self,
        prompt: str,
        session_id: str | None = None,
        system_prompt: str | None = None,
        cwd: str | None = None,
        max_retries: int = 1,
    ) -> AgentResult:
        """Invoke with retry on failure. Resets session on crash."""
        for attempt in range(max_retries + 1):
            result = await self.invoke(
                prompt=prompt,
                session_id=session_id,
                system_prompt=system_prompt,
                cwd=cwd,
            )
            if result.success:
                return result

            logger.warning(f"Attempt {attempt + 1} failed: {result.error}")
            if attempt < max_retries:
                session_id = None  # Fresh session on retry
                await asyncio.sleep(5)

        return result


def load_system_prompt(agent_name: str) -> str:
    """Load system prompt from config/agent_prompts/{agent_name}.md"""
    path = Path("config/agent_prompts") / f"{agent_name}.md"
    if not path.exists():
        logger.warning(f"System prompt not found: {path}")
        return ""
    return path.read_text(encoding="utf-8-sig")


def extract_json_from_output(raw: str, required_key: str) -> Optional[dict]:
    """Extract JSON from Claude output, trying multiple formats."""
    # 1. Direct parse
    try:
        data = json.loads(raw)
        if isinstance(data, dict) and required_key in data:
            return data
        # Check nested "result" field (CLI wrapper)
        if isinstance(data, dict) and "result" in data:
            inner = data["result"]
            if isinstance(inner, str):
                try:
                    inner = json.loads(inner)
                except json.JSONDecodeError:
                    pass
            if isinstance(inner, dict) and required_key in inner:
                return inner
    except json.JSONDecodeError:
        pass

    # 2. Extract from code fence
    fence_pattern = r"```(?:json)?\s*\n(.*?)\n```"
    for match in re.finditer(fence_pattern, raw, re.DOTALL):
        try:
            data = json.loads(match.group(1))
            if isinstance(data, dict) and required_key in data:
                return data
        except json.JSONDecodeError:
            continue

    # 3. Find balanced braces containing required key
    for match in re.finditer(r'\{[^{}]*"' + re.escape(required_key) + r'"', raw):
        start = match.start()
        depth = 0
        for i in range(start, len(raw)):
            if raw[i] == '{':
                depth += 1
            elif raw[i] == '}':
                depth -= 1
                if depth == 0:
                    try:
                        data = json.loads(raw[start:i + 1])
                        if required_key in data:
                            return data
                    except json.JSONDecodeError:
                        break

    return None
