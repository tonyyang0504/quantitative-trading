"""Data Engineer Agent — monitors data accumulation, triggers pipeline.

Does NOT start or manage collector processes. The collection scripts
(collect_realtime_orderbook.py, collect_realtime_trades.py) are run
independently by the user. This agent only:

1. Monitors data freshness and accumulation
2. Triggers the backtesting pipeline when ≥24h of NEW data is available
3. Reports data health status
"""

import asyncio
import logging
import os
import glob
import time
import sys
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.agents.base_agent import BaseAgent

logger = logging.getLogger(__name__)

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent


class DataEngineerAgent(BaseAgent):

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._symbols = self.config.get("data", {}).get("symbols", [
            "BNBFDUSD", "BTCFDUSD", "DOGEFDUSD", "ETHFDUSD",
            "LINKFDUSD", "SOLFDUSD", "XRPFDUSD",
        ])
        self._min_hours_for_backtest = self.config.get("data", {}).get(
            "min_hours_for_backtest", 24
        )
        self._accumulation_check_interval = self.config.get("data", {}).get(
            "accumulation_check_interval_seconds", 1800
        )

        self._last_accumulation_check: float = 0
        self._last_backtest_trigger_time: float = 0
        self._agent_start_time: float = time.time()
        self._state_restored = False

    async def _restore_state(self) -> None:
        """Restore persistent state from Redis so restarts don't lose progress."""
        if self._state_restored:
            return
        self._state_restored = True
        try:
            saved = await self.shared_state.get("data_engineer:state")
            if saved and isinstance(saved, dict):
                t = saved.get("last_backtest_trigger_time", 0)
                s = saved.get("agent_start_time", 0)
                if t > 0:
                    self._last_backtest_trigger_time = t
                if s > 0:
                    self._agent_start_time = s
                    self._logger.info(
                        f"Restored state: agent_start={time.strftime('%Y-%m-%d %H:%M', time.gmtime(s))}, "
                        f"last_trigger={time.strftime('%Y-%m-%d %H:%M', time.gmtime(t)) if t else 'never'}"
                    )
        except Exception as e:
            self._logger.warning(f"Could not restore state: {e}")

    async def _persist_state(self) -> None:
        """Save accumulation state to Redis for crash recovery."""
        try:
            await self.shared_state.set("data_engineer:state", {
                "agent_start_time": self._agent_start_time,
                "last_backtest_trigger_time": self._last_backtest_trigger_time,
            })
        except Exception:
            pass

    async def run_cycle(self) -> None:
        await self._restore_state()
        now = time.time()
        if now - self._last_accumulation_check >= self._accumulation_check_interval:
            self._last_accumulation_check = now
            try:
                self._log_data_status()
                await self._check_data_accumulation()
                await self._persist_state()
            except Exception as e:
                self._logger.error(f"Accumulation check failed: {e}", exc_info=True)

    def _log_data_status(self) -> None:
        """Log current data collection status."""
        today = time.strftime('%Y-%m-%d', time.gmtime())
        trade_count = 0
        ob_count = 0
        for sym in self._symbols:
            sl = sym.lower()
            tf = glob.glob(f"data/trades/daily/binance/spot/**/*{sl}*{today}*", recursive=True)
            of = glob.glob(f"data/orderbook/daily/binance/spot/**/*{sl}*{today}*", recursive=True)
            if tf and (time.time() - os.path.getmtime(tf[0])) < 3600:
                trade_count += 1
            if of and (time.time() - os.path.getmtime(of[0])) < 3600:
                ob_count += 1
        self._logger.info(f"Data status: {trade_count}/{len(self._symbols)} trades active, "
                         f"{ob_count}/{len(self._symbols)} OB active")

    async def _check_data_accumulation(self) -> None:
        hours = self._calculate_accumulated_hours()
        if hours < self._min_hours_for_backtest:
            self._logger.info(f"Data: {hours:.1f}h / {self._min_hours_for_backtest}h required")
            return
        if self._last_backtest_trigger_time > 0:
            if (time.time() - self._last_backtest_trigger_time) / 3600 < self._min_hours_for_backtest:
                return
        self._logger.info(f"Data threshold met: {hours:.1f}h — packaging...")
        packaged = await self._package_data()
        if packaged:
            self._last_backtest_trigger_time = time.time()
            await self.emit_event("data_collected", {
                "symbols": self._symbols,
                "datasets_created": packaged,
                "accumulated_hours": hours,
                "timestamp": datetime.now(timezone.utc).isoformat(),
            })
            self._logger.info(f"Triggered pipeline: {len(packaged)} datasets")

    def _calculate_accumulated_hours(self) -> float:
        """Count hours of data written since this agent started."""
        cutoff = max(self._last_backtest_trigger_time, self._agent_start_time)
        all_files = glob.glob("data/orderbook/daily/binance/spot/**/*.h5", recursive=True)
        all_files += glob.glob("data/trades/daily/binance/spot/**/*.h5", recursive=True)
        if not all_files:
            return 0.0
        recent = [f for f in all_files if os.path.getmtime(f) > cutoff]
        if not recent:
            return 0.0
        earliest = min(os.path.getmtime(f) for f in recent)
        latest = max(os.path.getmtime(f) for f in recent)
        return (latest - earliest) / 3600

    async def _package_data(self) -> list:
        python = sys.executable
        try:
            proc = await asyncio.get_event_loop().run_in_executor(None,
                lambda: subprocess.run(
                    [python, "-u", "scripts/collect_and_package.py",
                     "--package-only", "--symbols"] + self._symbols,
                    capture_output=True, text=True, timeout=600, cwd=str(PROJECT_ROOT)))
            if proc.returncode == 0 and proc.stdout:
                return [l.strip() for l in proc.stdout.split("\n") if l.strip().endswith(".h5")]
            return []
        except Exception as e:
            self._logger.error(f"Packaging error: {e}")
            return []
