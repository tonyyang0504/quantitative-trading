"""Optimization Engineer Agent — automated parameter tuning via Optuna."""

import asyncio
import logging
import os
from datetime import datetime, timezone
from typing import Any, Optional

from src.agents.base_agent import BaseAgent
from src.communication.task_queue import TaskQueue, TaskPriority

logger = logging.getLogger(__name__)


class OptimizationEngineerAgent(BaseAgent):
    """Claims and executes optimization/backtest tasks from the queue.

    Cycle behavior:
        1. Check task queue for pending backtest/optimization tasks
        2. Claim and execute the highest-priority task
        3. Report results via events
    """

    def __init__(self, task_queue: TaskQueue, **kwargs):
        super().__init__(**kwargs)
        self._task_queue = task_queue

    async def run_cycle(self) -> None:
        """Claim and process one task per cycle."""
        task = await self._task_queue.claim()
        if not task:
            self._logger.debug("No pending tasks")
            return

        self._logger.info(f"Claimed task: {task.type} [{task.id[:8]}]")

        try:
            if task.type == "run_backtest":
                result = await self._run_backtest(task.payload)
                await self._task_queue.complete(task.id, result)
                await self.emit_event("backtest_complete", result)

            elif task.type == "run_optimization":
                result = await self._run_optimization(task.payload)
                await self._task_queue.complete(task.id, result)
                await self.emit_event("optimization_complete", result)

            else:
                self._logger.warning(f"Unknown task type: {task.type}")
                await self._task_queue.fail(task.id, f"Unknown task type: {task.type}")

        except Exception as e:
            self._logger.error(f"Task {task.type} failed: {e}", exc_info=True)
            await self._task_queue.fail(task.id, str(e))

    async def _run_backtest(self, payload: dict) -> dict:
        """Execute backtest with progress monitoring.

        Instead of a fixed timeout, monitors the output CSV file.
        If no new results appear for 30 minutes, the backtest is stuck — kill it.
        A working backtest (even on huge datasets) will never be killed.
        """
        import subprocess
        import sys
        import glob
        import time
        import tempfile
        from pathlib import Path

        STALE_THRESHOLD = 1800  # 30 min with no new results = stuck
        POLL_INTERVAL = 60      # Check every 60 seconds

        config_path = payload.get("config", "config/backtest_config.json")
        output_dir = payload.get("output_dir", "results/agent_backtest")
        workers = payload.get("workers", 1)
        datasets = payload.get("datasets_files", [])
        data_dir = payload.get("data_dir", "data/backtesting_sets")

        python = self._find_python()

        # If specific datasets provided, create temp dir with symlinks
        if datasets and isinstance(datasets, list) and len(datasets) > 0:
            temp_dir = Path(tempfile.mkdtemp(prefix="backtest_"))
            for ds_path in datasets:
                src = Path(ds_path)
                if src.exists():
                    dst = temp_dir / src.name
                    try:
                        os.symlink(src.resolve(), dst)
                    except OSError:
                        import shutil
                        shutil.copy2(str(src), str(dst))
            data_dir = str(temp_dir)
            dataset_count = len(list(temp_dir.glob("*.h5")))
        else:
            dataset_count = len(glob.glob(os.path.join(data_dir, "*.h5")))

        self._logger.info(
            f"Running backtest: {dataset_count} datasets, workers={workers}, "
            f"stale_threshold={STALE_THRESHOLD/60:.0f}min"
        )

        cmd = [python, "-u", "scripts/backtest_all_detailed.py",
               "--config", config_path,
               "--output-dir", output_dir,
               "--workers", str(workers),
               "--data-dir", data_dir]

        process = subprocess.Popen(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.PIPE
        )

        csv_pattern = os.path.join(output_dir, "backtest_metrics_*.csv")
        last_line_count = 0
        last_progress_time = time.time()
        killed = False

        # Monitor progress until process exits or stalls
        while process.poll() is None:
            await asyncio.sleep(POLL_INTERVAL)

            # Count lines in the latest output CSV
            csv_files = sorted(glob.glob(csv_pattern))
            if csv_files:
                try:
                    with open(csv_files[-1], "r") as f:
                        current_lines = sum(1 for _ in f)
                except OSError:
                    current_lines = last_line_count

                if current_lines > last_line_count:
                    datasets_done = current_lines - 1  # Minus header
                    self._logger.info(f"Backtest progress: {datasets_done}/{dataset_count} datasets done")
                    last_line_count = current_lines
                    last_progress_time = time.time()

            # Check if stuck
            stale_seconds = time.time() - last_progress_time
            if stale_seconds > STALE_THRESHOLD:
                self._logger.error(
                    f"Backtest stuck — no new results for {stale_seconds/60:.0f}min. Killing."
                )
                process.kill()
                killed = True
                break

        # Collect output
        try:
            stdout, stderr = process.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            process.kill()
            stdout, stderr = process.communicate()

        success = process.returncode == 0 and not killed
        datasets_completed = max(0, last_line_count - 1)

        self._logger.info(
            f"Backtest finished: {datasets_completed}/{dataset_count} datasets, "
            f"success={success}, returncode={process.returncode}"
        )

        return {
            "success": success,
            "output_dir": output_dir,
            "returncode": process.returncode,
            "datasets_completed": datasets_completed,
            "datasets_total": dataset_count,
            "killed_for_stale": killed,
            "stderr": (stderr.decode("utf-8", errors="replace") if isinstance(stderr, bytes) else stderr or "")[-500:],
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    async def _run_optimization(self, payload: dict) -> dict:
        """Execute optimization using the existing optimization script."""
        import subprocess

        trials = payload.get("trials", 80)
        use_all = payload.get("all_data", False)
        min_hours = payload.get("min_hours", 24.0)
        max_hours = payload.get("max_hours", 35.0)

        python = self._find_python()

        cmd = [python, "-u", "scripts/run_optimization.py",
               "--trials", str(trials)]
        if use_all:
            cmd.append("--all")
            self._logger.info(f"Running optimization: {trials} trials, ALL datasets")
        else:
            cmd.extend(["--min-hours", str(min_hours), "--max-hours", str(max_hours)])
            self._logger.info(f"Running optimization: {trials} trials, {min_hours}-{max_hours}h datasets")

        result = await asyncio.get_event_loop().run_in_executor(
            None,
            lambda: subprocess.run(
                cmd,
                capture_output=True, text=True, timeout=259200,  # 72h for full dataset
            )
        )

        return {
            "success": result.returncode == 0,
            "returncode": result.returncode,
            "stdout_tail": result.stdout[-1000:] if result.stdout else "",
            "stderr_tail": result.stderr[-500:] if result.stderr else "",
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

    @staticmethod
    def _find_python() -> str:
        """Use the same Python executable running this process."""
        import sys
        return sys.executable
