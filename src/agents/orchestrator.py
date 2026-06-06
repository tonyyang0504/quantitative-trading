"""HFT Strategy Orchestrator — coordinates the autonomous agent team.

Pipeline stages (continuous loop):
    DATA_COLLECTION → BACKTESTING → OPTIMIZATION → ANALYSIS →
    ENGINEERING → RISK_REVIEW → DEPLOYMENT → MONITORING → (loop)
"""

import asyncio
import logging
import yaml
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any

from src.communication.message_bus import MessageBus, Event, CHANNELS
from src.communication.task_queue import TaskQueue
from src.communication.shared_state import SharedState
from src.agents.session_manager import SessionManager
from src.agents.claude_agent import ClaudeAgent
from knowledge.knowledge_base import KnowledgeBase

logger = logging.getLogger(__name__)


class PipelineStage(str, Enum):
    DATA_COLLECTION = "data_collection"
    BACKTESTING = "backtesting"
    OPTIMIZATION = "optimization"
    ANALYSIS = "analysis"
    ENGINEERING = "engineering"
    RISK_REVIEW = "risk_review"
    DEPLOYMENT = "deployment"
    MONITORING = "monitoring"


# Processing order: later stages first (prevents starvation)
STAGE_ORDER = [
    PipelineStage.DEPLOYMENT,
    PipelineStage.RISK_REVIEW,
    PipelineStage.ENGINEERING,
    PipelineStage.ANALYSIS,
    PipelineStage.OPTIMIZATION,
    PipelineStage.BACKTESTING,
    PipelineStage.DATA_COLLECTION,
    PipelineStage.MONITORING,
]


class HFTOrchestrator:
    """Top-level coordinator for the autonomous HFT agent team."""

    def __init__(self, config_path: str = "config/agent_config.yaml"):
        self._config_path = config_path
        self.config = self._load_config()
        self._running = False

        # Communication layer (initialized on start)
        self._message_bus: MessageBus | None = None
        self._task_queue: TaskQueue | None = None
        self._shared_state: SharedState | None = None
        self._session_manager: SessionManager | None = None

        # Claude Code agent infrastructure
        self._claude: ClaudeAgent | None = None
        self._analyst = None
        self._engineer = None
        self._risk_officer = None
        self._ops_manager = None

        # Knowledge base
        self._knowledge = KnowledgeBase()

        # Pipeline state
        self._dirty_stages: set[PipelineStage] = set()
        self._current_version: str | None = None
        self._pending_datasets: list[str] = []  # New datasets from data_collected event

        # Agent tasks (asyncio.Task handles for Python agents)
        self._agent_tasks: list[asyncio.Task] = []

    def _load_config(self) -> dict:
        path = Path(self._config_path)
        if path.exists():
            with open(path, encoding="utf-8") as f:
                return yaml.safe_load(f)
        logger.warning(f"Config not found at {path}, using defaults")
        return self._default_config()

    @staticmethod
    def _default_config() -> dict:
        return {
            "redis": {"url": "redis://localhost:6379/0"},
            "orchestrator": {
                "cycle_interval_seconds": 30,
                "max_concurrent_backtests": 4,
            },
            "claude": {
                "model": "claude-sonnet-4-20250514",
                "max_turns": 50,
                "timeout_seconds": 600,
            },
            "pipeline": {
                "auto_backtest_on_new_data": True,
                "auto_optimize_after_backtest": True,
                "require_risk_approval": True,
            },
        }

    # ── Lifecycle ──────────────────────────────────────────────

    async def start(self) -> None:
        """Initialize all subsystems and enter the main loop."""
        logger.info("HFT Orchestrator starting...")
        redis_url = self.config.get("redis", {}).get("url", "redis://localhost:6379/0")

        # 1. Connect communication layer
        self._message_bus = MessageBus(redis_url)
        self._task_queue = TaskQueue(redis_url)
        self._shared_state = SharedState(redis_url)

        await self._message_bus.connect()
        await self._task_queue.connect()
        await self._shared_state.connect()

        # 2. Session manager and Claude agents
        self._session_manager = SessionManager(self._shared_state)
        claude_config = self.config.get("claude", {})
        self._claude = ClaudeAgent(
            model=claude_config.get("model", "claude-sonnet-4-20250514"),
            max_turns=claude_config.get("max_turns", 50),
            timeout_seconds=claude_config.get("timeout_seconds", 600),
        )

        from src.agents.performance_analyst import PerformanceAnalystAgent
        from src.agents.strategy_engineer import StrategyEngineerAgent
        from src.agents.risk_officer import RiskOfficerAgent
        from src.agents.operations_manager import OperationsManagerAgent

        self._analyst = PerformanceAnalystAgent(self._claude, self._session_manager, self._knowledge)
        self._engineer = StrategyEngineerAgent(self._claude, self._session_manager, self._knowledge)
        self._risk_officer = RiskOfficerAgent(self._claude, self._session_manager, self._knowledge)
        self._ops_manager = OperationsManagerAgent(self._claude, self._session_manager, self._knowledge)

        # 3. Subscribe to events
        await self._subscribe_to_events()
        await self._message_bus.start_listening()

        # 4. Set initial status
        await self._shared_state.set_factory_status({
            "status": "running",
            "started_at": datetime.now(timezone.utc).isoformat(),
            "version": self._knowledge.get_latest_version(),
            "pipeline_stages": [s.value for s in PipelineStage],
        })

        # 5. Start Python agents (Data Engineer, Optimization Engineer)
        await self._start_python_agents()

        # 6. Main loop with error recovery and heartbeat
        self._running = True
        self._cycle_count = 0
        cycle_interval = self.config.get("orchestrator", {}).get("cycle_interval_seconds", 30)
        consecutive_errors = 0
        max_consecutive_errors = 10

        logger.info("Orchestrator main loop started (runs indefinitely, Ctrl+C to stop)")
        while self._running:
            try:
                self._cycle_count += 1
                await self._process_pipeline()

                # Watchdog: check child agent tasks are still alive
                for task in self._agent_tasks:
                    if task.done() and not task.cancelled():
                        exc = task.exception() if not task.cancelled() else None
                        if exc:
                            logger.error(f"Agent task {task.get_name()} died: {exc}")

                # Heartbeat: update status every cycle
                await self._shared_state.set_factory_status({
                    "status": "running",
                    "cycle": self._cycle_count,
                    "last_heartbeat": datetime.now(timezone.utc).isoformat(),
                    "dirty_stages": [s.value for s in self._dirty_stages],
                })
                consecutive_errors = 0

            except asyncio.CancelledError:
                break
            except ConnectionError as e:
                consecutive_errors += 1
                logger.error(f"Redis connection error (#{consecutive_errors}): {e}")
                if consecutive_errors >= max_consecutive_errors:
                    logger.critical(f"Too many consecutive errors ({consecutive_errors}), attempting reconnect...")
                    await self._reconnect()
                    consecutive_errors = 0
                await asyncio.sleep(min(cycle_interval * consecutive_errors, 300))
                continue
            except Exception as e:
                consecutive_errors += 1
                logger.error(f"Pipeline error (#{consecutive_errors}): {e}", exc_info=True)
                if consecutive_errors >= max_consecutive_errors:
                    logger.critical(f"{max_consecutive_errors} consecutive errors — pausing for 5 minutes")
                    await asyncio.sleep(300)
                    consecutive_errors = 0

            await asyncio.sleep(cycle_interval)

        await self.stop()

    async def stop(self) -> None:
        """Graceful shutdown."""
        self._running = False
        logger.info("Orchestrator stopping...")

        # Cancel Python agent tasks
        for task in self._agent_tasks:
            task.cancel()
        for task in self._agent_tasks:
            try:
                await task
            except asyncio.CancelledError:
                pass

        # Update status
        if self._shared_state:
            await self._shared_state.set_factory_status({"status": "stopped"})

        # Close connections
        if self._message_bus:
            await self._message_bus.stop()
        if self._task_queue:
            await self._task_queue.close()
        if self._shared_state:
            await self._shared_state.close()

        logger.info("Orchestrator stopped")

    # ── Event Handling ─────────────────────────────────────────

    async def _subscribe_to_events(self) -> None:
        """Map events to dirty pipeline stages."""
        event_stage_map = {
            CHANNELS["data"]: {
                "data_collected": PipelineStage.BACKTESTING,
                "data_quality_issue": PipelineStage.DATA_COLLECTION,
            },
            CHANNELS["optimization"]: {
                "backtest_complete": PipelineStage.OPTIMIZATION,
                "optimization_complete": PipelineStage.ANALYSIS,
            },
            CHANNELS["analysis"]: {
                "analysis_complete": PipelineStage.ENGINEERING,
                "no_changes_needed": PipelineStage.MONITORING,
            },
            CHANNELS["engineering"]: {
                "code_modified": PipelineStage.RISK_REVIEW,
                "params_updated": PipelineStage.RISK_REVIEW,
            },
            CHANNELS["risk"]: {
                "risk_approved": PipelineStage.DEPLOYMENT,
                "risk_rejected": PipelineStage.ENGINEERING,
            },
            CHANNELS["operations"]: {
                "deployed": PipelineStage.MONITORING,
                "deployment_failed": PipelineStage.RISK_REVIEW,
            },
        }

        for channel, type_map in event_stage_map.items():
            async def handler(event: Event, _map=type_map):
                stage = _map.get(event.type)
                if stage:
                    self._dirty_stages.add(stage)
                    logger.info(f"Stage {stage.value} marked dirty by {event.type}")
                    # Capture new datasets from data_collected event
                    if event.type == "data_collected":
                        ds = event.data.get("datasets_created", [])
                        if ds:
                            self._pending_datasets = ds
                            logger.info(f"Received {len(ds)} new datasets for backtesting")

            await self._message_bus.subscribe(channel, handler)

    # ── Pipeline Processing ────────────────────────────────────

    async def _process_pipeline(self) -> None:
        """Process dirty pipeline stages in reverse order."""
        if not self._dirty_stages:
            return

        for stage in STAGE_ORDER:
            if stage in self._dirty_stages:
                self._dirty_stages.discard(stage)
                logger.info(f"Processing stage: {stage.value}")
                try:
                    await self._process_stage(stage)
                except Exception as e:
                    logger.error(f"Error processing {stage.value}: {e}", exc_info=True)

    async def _process_stage(self, stage: PipelineStage) -> None:
        """Dispatch to stage-specific handler."""
        handlers = {
            PipelineStage.DATA_COLLECTION: self._handle_data_collection,
            PipelineStage.BACKTESTING: self._handle_backtesting,
            PipelineStage.OPTIMIZATION: self._handle_optimization,
            PipelineStage.ANALYSIS: self._handle_analysis,
            PipelineStage.ENGINEERING: self._handle_engineering,
            PipelineStage.RISK_REVIEW: self._handle_risk_review,
            PipelineStage.DEPLOYMENT: self._handle_deployment,
            PipelineStage.MONITORING: self._handle_monitoring,
        }
        handler = handlers.get(stage)
        if handler:
            await handler()

    # ── Stage Handlers (stubs — agents implement the work) ─────

    async def _handle_data_collection(self) -> None:
        """Trigger data collection if needed."""
        logger.info("Checking data freshness...")
        # Data Engineer agent handles this in its own cycle

    async def _handle_backtesting(self) -> None:
        """Queue backtest task against ALL datasets.

        Always backtest the full dataset pool so the analyst has a complete
        picture.  New datasets from data_collected events are added to the
        pool automatically by the Data Engineer, so they will be included
        in the next full run.
        """
        pending = await self._task_queue.get_pending_count()
        if pending > 0:
            logger.info("Backtest task already pending — skipping duplicate")
            return

        # Clear any pending list — we always backtest everything
        self._pending_datasets = []

        payload = {
            "config": "config/backtest_config.json",
            "data_dir": "data/backtesting_sets",
        }
        logger.info("Submitting backtest for ALL datasets")
        await self._task_queue.submit("run_backtest", payload, max_retries=1)
        logger.info("Backtest task submitted")

    async def _handle_optimization(self) -> None:
        """Queue optimization task against ALL datasets.

        No duration filtering — the optimizer evaluates every dataset so
        the parameters it finds genuinely generalize.
        """
        await self._task_queue.submit("run_optimization", {
            "trials": 30,
            "all_data": True,
        })
        logger.info("Optimization task submitted (all datasets, 30 trials)")

    async def _handle_analysis(self) -> None:
        """Invoke Performance Analyst (Claude Code agent).

        Passes the full results directory so the analyst can aggregate
        across ALL backtest runs, not just the most recent one.
        """
        import glob

        # Point analyst at the whole agent_backtest directory (all runs)
        bt_dir = "results/agent_backtest"
        if not Path(bt_dir).exists():
            bt_dir = "results/"

        opt_dir = "results/optimization"
        if not Path(opt_dir).exists():
            opt_dir = None

        all_bt = glob.glob(f"{bt_dir}/backtest_metrics_*.csv")
        logger.info(f"Invoking Performance Analyst on {bt_dir} ({len(all_bt)} metric files)")
        analysis = await self._analyst.analyze_results(
            backtest_results_dir=bt_dir,
            optimization_results_dir=opt_dir,
        )

        if analysis and analysis.get("findings"):
            await self._emit_orchestrator_event("analysis_complete", {
                "findings_count": len(analysis["findings"]),
            })
        else:
            await self._emit_orchestrator_event("no_changes_needed", {})

    async def _handle_engineering(self) -> None:
        """Invoke Strategy Engineer (Claude Code agent).

        After the engineer makes changes, emit code_modified/params_updated
        which routes to RISK_REVIEW.  The Risk Officer can inspect the latest
        backtest results that already exist — a separate validation cycle is
        not needed because the NEXT full loop (after deployment) will backtest
        the deployed parameters on fresh data anyway.
        """
        findings = self._knowledge.get_open_findings()
        if not findings:
            logger.info("No open findings for Strategy Engineer")
            return

        logger.info(f"Invoking Strategy Engineer for {len(findings)} findings")
        changes = await self._engineer.implement_changes(findings)

        if changes:
            event_type = "code_modified" if changes.get("code_changes_summary") else "params_updated"
            await self._emit_orchestrator_event(event_type, {
                "version_id": changes.get("version_id"),
            })

    async def _handle_risk_review(self) -> None:
        """Invoke Risk Officer (Claude Code agent)."""
        latest = self._knowledge.get_latest_version()
        if not latest:
            return

        logger.info("Invoking Risk Officer for review")
        review = await self._risk_officer.review_changes(changes=latest)

        if review:
            decision = review.get("decision", "rejected")
            if decision == "approved":
                await self._emit_orchestrator_event("risk_approved", review)
            else:
                await self._emit_orchestrator_event("risk_rejected", review)

    async def _handle_deployment(self) -> None:
        """Invoke Operations Manager (Claude Code agent)."""
        latest = self._knowledge.get_latest_version()
        if not latest:
            return

        logger.info("Invoking Operations Manager for deployment")
        report = await self._ops_manager.deploy_changes(
            approved_changes=latest,
            risk_review={},  # Would come from risk review outbox in full flow
        )

        if report:
            status = report.get("deployment_status", "failed")
            event_type = "deployed" if status == "success" else "deployment_failed"
            await self._emit_orchestrator_event(event_type, report)

    async def _handle_monitoring(self) -> None:
        """Check live performance and restart the pipeline loop.

        After a deployment (or a no_changes_needed skip), mark BACKTESTING
        dirty so the next orchestrator cycle kicks off a fresh backtest →
        optimize → analyze loop.  This keeps the pipeline cycling
        continuously without depending on the Data Engineer to emit
        data_collected.
        """
        logger.info("Monitoring cycle — restarting pipeline loop")
        self._dirty_stages.add(PipelineStage.BACKTESTING)
        logger.info("Marked BACKTESTING dirty for next cycle")

    # ── Python Agent Management ────────────────────────────────

    def _build_python_agents(self) -> list:
        """Build agent instances (importable without starting)."""
        from src.agents.data_engineer import DataEngineerAgent
        from src.agents.optimization_engineer import OptimizationEngineerAgent

        agent_configs = self.config.get("agents", {})
        data_config = {**self.config, "cycle_interval_seconds":
            agent_configs.get("data_engineer", {}).get("cycle_interval_seconds", 3600)}
        opt_config = {**self.config, "cycle_interval_seconds":
            agent_configs.get("optimization_engineer", {}).get("cycle_interval_seconds", 30)}

        return [
            DataEngineerAgent(
                name="data_engineer",
                message_bus=self._message_bus,
                shared_state=self._shared_state,
                config=data_config,
            ),
            OptimizationEngineerAgent(
                name="optimization_engineer",
                message_bus=self._message_bus,
                shared_state=self._shared_state,
                task_queue=self._task_queue,
                config=opt_config,
            ),
        ]

    async def _start_python_agents(self) -> None:
        """Start background Python agents with crash recovery."""
        self._python_agents = self._build_python_agents()

        for agent in self._python_agents:
            task = asyncio.create_task(
                self._supervised_agent(agent),
                name=f"agent-{agent.name}",
            )
            self._agent_tasks.append(task)
            logger.info(f"Started Python agent: {agent.name}")

    async def _supervised_agent(self, agent) -> None:
        """Run an agent with automatic restart on crash."""
        restart_delay = 10
        while self._running:
            try:
                await agent.start()
                # Agent exited cleanly (self._running turned False)
                break
            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error(
                    f"Agent {agent.name} crashed: {e} — restarting in {restart_delay}s",
                    exc_info=True,
                )
                await asyncio.sleep(restart_delay)
                restart_delay = min(restart_delay * 2, 300)

    async def _emit_orchestrator_event(self, event_type: str, data: dict) -> None:
        """Publish event from orchestrator to the appropriate channel."""
        # Map event types to channels
        channel_map = {
            "analysis_complete": CHANNELS["analysis"],
            "no_changes_needed": CHANNELS["analysis"],
            "code_modified": CHANNELS["engineering"],
            "params_updated": CHANNELS["engineering"],
            "risk_approved": CHANNELS["risk"],
            "risk_rejected": CHANNELS["risk"],
            "deployed": CHANNELS["operations"],
            "deployment_failed": CHANNELS["operations"],
        }
        channel = channel_map.get(event_type, CHANNELS["orchestrator"])
        event = Event(type=event_type, source="orchestrator", data=data)
        await self._message_bus.publish(channel, event)

    # ── Recovery ───────────────────────────────────────────────

    async def _reconnect(self) -> None:
        """Attempt to reconnect to Redis after connection loss."""
        logger.info("Attempting Redis reconnect...")
        redis_url = self.config.get("redis", {}).get("url", "redis://localhost:6379/1")
        try:
            # Close old connections
            try:
                await self._message_bus.stop()
            except Exception:
                pass
            try:
                await self._task_queue.close()
            except Exception:
                pass
            try:
                await self._shared_state.close()
            except Exception:
                pass

            # Recreate
            self._message_bus = MessageBus(redis_url)
            self._task_queue = TaskQueue(redis_url)
            self._shared_state = SharedState(redis_url)

            await self._message_bus.connect()
            await self._task_queue.connect()
            await self._shared_state.connect()

            self._session_manager = SessionManager(self._shared_state)

            await self._subscribe_to_events()
            await self._message_bus.start_listening()

            logger.info("Redis reconnect successful")
        except Exception as e:
            logger.error(f"Reconnect failed: {e}")
            await asyncio.sleep(30)

    # ── Manual Triggers ────────────────────────────────────────

    def trigger_stage(self, stage: PipelineStage) -> None:
        """Manually mark a stage as dirty (for external triggers)."""
        self._dirty_stages.add(stage)
        logger.info(f"Manually triggered stage: {stage.value}")
