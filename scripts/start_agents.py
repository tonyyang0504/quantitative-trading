#!/usr/bin/env python3
"""Start the HFT autonomous agent team orchestrator.

Single-instance enforced: kills any existing agent processes before starting.
"""

import asyncio
import logging
import os
import sys
from pathlib import Path

project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))


LOCK_FILE = project_root / "data" / ".agent_team.lock"


def kill_existing_agents():
    """Kill any existing agent team processes before starting."""
    import psutil

    my_pid = os.getpid()
    killed = 0

    # First pass: find parent PIDs of our processes
    our_pids = set()
    for proc in psutil.process_iter(["pid", "name", "cmdline"]):
        try:
            if proc.info["pid"] == my_pid:
                continue
            if proc.info["name"] in ("python.exe", "python3", "python"):
                cmd = " ".join(proc.info["cmdline"] or [])
                if ("start_agents" in cmd
                        or "backtest_all_detailed" in cmd or "run_optimization" in cmd):
                    # NOTE: Do NOT kill collect_realtime or collect_trades — those run independently
                    our_pids.add(proc.info["pid"])
                    proc.terminate()
                    killed += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            pass

    # Second pass: kill multiprocessing spawn children of our processes
    if our_pids:
        for proc in psutil.process_iter(["pid", "name", "cmdline", "ppid"]):
            try:
                if proc.info["pid"] == my_pid:
                    continue
                if proc.info["ppid"] in our_pids:
                    proc.terminate()
                    killed += 1
            except (psutil.NoSuchProcess, psutil.AccessDenied):
                pass

    if killed:
        logging.info(f"Killed {killed} existing agent processes")
        import time
        time.sleep(2)  # Wait for cleanup


def acquire_lock():
    """Write PID to lock file. Check if existing lock is stale."""
    if LOCK_FILE.exists():
        try:
            old_pid = int(LOCK_FILE.read_text().strip())
            import psutil
            if psutil.pid_exists(old_pid):
                logging.error(f"Agent team already running (PID {old_pid}). Kill it first or delete {LOCK_FILE}")
                sys.exit(1)
        except (ValueError, Exception):
            pass  # Stale lock

    LOCK_FILE.parent.mkdir(parents=True, exist_ok=True)
    LOCK_FILE.write_text(str(os.getpid()))


def release_lock():
    try:
        LOCK_FILE.unlink(missing_ok=True)
    except Exception:
        pass


def main():
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )

    # Single-instance enforcement
    kill_existing_agents()
    acquire_lock()

    config_path = sys.argv[1] if len(sys.argv) > 1 else "config/agent_config.yaml"

    from src.agents.orchestrator import HFTOrchestrator
    orchestrator = HFTOrchestrator(config_path=config_path)

    # On Windows, prevent the process from being killed when the parent
    # console/bash shell exits (e.g. when launched with & or nohup).
    if sys.platform == "win32":
        import ctypes
        try:
            kernel32 = ctypes.windll.kernel32
            # Detach from parent console so closing it won't send CTRL_CLOSE_EVENT
            kernel32.FreeConsole()
            # Disable CTRL+C / CTRL+BREAK / console close signals
            kernel32.SetConsoleCtrlHandler(None, True)
        except Exception:
            pass  # Non-fatal — process may still work

    try:
        asyncio.run(orchestrator.start())
    except KeyboardInterrupt:
        logging.info("Shutting down...")
    finally:
        release_lock()


if __name__ == "__main__":
    main()
