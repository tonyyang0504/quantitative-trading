"""
Optimization Router

FastAPI router for parameter optimization endpoints.
Extracted from server.py for modularity.
"""

import gc
import glob
import logging
import random
import sys
import threading
import traceback
import uuid

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent.parent))

# Import shared state
from backend.state import tasks, results, executor

# Import models
from backend.models import OptimizationParams

# Import project modules
from config.backtest_config_manager import load_config

# Import optimization module
logger = logging.getLogger(__name__)

try:
    from src.optimization import (
        ParameterOptimizer,
        OptimizationConfig,
        get_objective,
        AVAILABLE_OBJECTIVES,
        PARAM_TO_CONFIG,
        BACKTEST_KWARGS_PARAMS,
        create_backtest_evaluator,
        create_strategy_with_params,
    )
    from src.optimization.parameter_space import ParameterSpace, Parameter, ParameterType
    OPTIMIZATION_MODULE_AVAILABLE = True
except ImportError as e:
    logger.warning(f"Optimization module not available: {e}")
    OPTIMIZATION_MODULE_AVAILABLE = False
    PARAM_TO_CONFIG = {}
    BACKTEST_KWARGS_PARAMS = set()
    AVAILABLE_OBJECTIVES = ['sharpe', 'pnl', 'win_rate', 'sortino', 'calmar']


router = APIRouter(prefix="/api/optimization", tags=["optimization"])


# ========================
# Helper Functions
# ========================

def find_data_file(data_source: str, symbol: str) -> Optional[str]:
    """Find data file for given source and symbol."""
    data_dir = Path(__file__).parent.parent.parent / "data" / data_source

    if not data_dir.exists():
        return None

    # Map symbol names to file patterns (support actual FDUSD names)
    symbol_lower = symbol.lower()

    # Direct match patterns for the symbol
    patterns = [symbol_lower]

    # Also try base name without suffix (e.g., btcfdusd -> btc)
    if symbol_lower.endswith('fdusd'):
        patterns.append(symbol_lower.replace('fdusd', ''))
    elif symbol_lower.endswith('usdt'):
        patterns.append(symbol_lower.replace('usdt', ''))
        # Also try fdusd version
        patterns.append(symbol_lower.replace('usdt', 'fdusd'))

    files = []

    if symbol == "all":
        # Get all h5 and parquet files
        files = sorted(glob.glob(str(data_dir / "*.h5")))
        if not files:
            files = sorted(glob.glob(str(data_dir / "*.parquet")))
    else:
        # Try each possible pattern for the symbol
        for pattern in patterns:
            # Try h5 first
            found = sorted(glob.glob(str(data_dir / f"{pattern}*.h5")))
            if found:
                files = found
                break

            # Try with underscore prefix pattern
            found = sorted(glob.glob(str(data_dir / f"*{pattern}*.h5")))
            if found:
                files = found
                break

            # Try parquet
            found = sorted(glob.glob(str(data_dir / f"{pattern}*.parquet")))
            if found:
                files = found
                break

            found = sorted(glob.glob(str(data_dir / f"*{pattern}*.parquet")))
            if found:
                files = found
                break

    return files[0] if files else None


# Comprehensive parameter definitions for building optimization search spaces.
# Each entry specifies type ('continuous', 'discrete', 'boolean'), range, and default.
# These cover all parameters in PARAM_TO_CONFIG from backtest_adapter.py.
OPTIMIZATION_PARAM_DEFINITIONS = {
    # ===== TP/SL Parameters =====
    'static_stop_loss_pct':     {'type': 'continuous', 'min': 0.0005, 'max': 0.01,  'default': 0.002},
    'static_take_profit_pct':   {'type': 'continuous', 'min': 0.001,  'max': 0.02,  'default': 0.005},
    'static_trailing_stop_pct': {'type': 'continuous', 'min': 0.0003, 'max': 0.005, 'default': 0.001},
    'target_rr_ratio':          {'type': 'continuous', 'min': 1.0,   'max': 4.0,   'default': 1.5},
    'trailing_stop_ratio':      {'type': 'continuous', 'min': 0.2,   'max': 0.8,   'default': 0.5},
    'min_edge_pct':             {'type': 'continuous', 'min': 0.0001,'max': 0.002,  'default': 0.0005},
    'min_stop_loss_pct':        {'type': 'continuous', 'min': 0.0003,'max': 0.005,  'default': 0.001},
    'max_stop_loss_pct':        {'type': 'continuous', 'min': 0.005, 'max': 0.05,   'default': 0.02},
    'min_take_profit_pct':      {'type': 'continuous', 'min': 0.0005,'max': 0.005,  'default': 0.001},
    'max_take_profit_pct':      {'type': 'continuous', 'min': 0.005, 'max': 0.05,   'default': 0.02},

    # ===== Dynamic Threshold Parameters =====
    'base_threshold':       {'type': 'continuous', 'min': 0.1,  'max': 0.5,  'default': 0.3},
    'target_volatility':    {'type': 'continuous', 'min': 0.05, 'max': 0.30, 'default': 0.15},
    'min_vol_adjustment':   {'type': 'continuous', 'min': 0.3,  'max': 0.8,  'default': 0.5},
    'max_vol_adjustment':   {'type': 'continuous', 'min': 1.5,  'max': 3.0,  'default': 2.0},
    'volatility_lookback':  {'type': 'discrete',   'min': 20,   'max': 100,  'default': 50, 'step': 10},

    # ===== Signal Generation Parameters =====
    'confidence_threshold':              {'type': 'continuous', 'min': 0.1,  'max': 0.5,  'default': 0.3},
    'ob_weight':                         {'type': 'continuous', 'min': 0.05, 'max': 0.6,  'default': 0.25},
    'volume_signal_weight':              {'type': 'continuous', 'min': 0.05, 'max': 0.6,  'default': 0.25},
    'volume_confirmation_weight':        {'type': 'continuous', 'min': 0.05, 'max': 0.6,  'default': 0.25},
    'velocity_weight':                   {'type': 'continuous', 'min': 0.05, 'max': 0.6,  'default': 0.25},
    'volume_veto_threshold':             {'type': 'continuous', 'min': -0.95,'max': -0.3, 'default': -0.7},
    'min_volume_confidence':             {'type': 'continuous', 'min': 0.05, 'max': 0.5,  'default': 0.2},
    'min_volume_confirmation_threshold': {'type': 'continuous', 'min': 0.1,  'max': 0.5,  'default': 0.3},

    # ===== Volume Analyzer Parameters =====
    'volume_surge_threshold':    {'type': 'continuous', 'min': 1.5, 'max': 4.0, 'default': 2.0},
    'imbalance_threshold':       {'type': 'continuous', 'min': 0.1, 'max': 0.5, 'default': 0.3},
    'institutional_threshold':   {'type': 'continuous', 'min': 0.1, 'max': 0.5, 'default': 0.3},
    'lookback_periods':          {'type': 'discrete',   'min': 10,  'max': 100, 'default': 50, 'step': 5},
    'volume_breakout_multiplier':{'type': 'continuous', 'min': 1.5, 'max': 5.0, 'default': 2.5},

    # ===== Orderbook Dynamics Parameters =====
    'ob_lookback_seconds':   {'type': 'discrete',   'min': 30,   'max': 300, 'default': 120, 'step': 30},
    'ob_num_levels':         {'type': 'discrete',   'min': 5,    'max': 20,  'default': 10},
    'ob_min_observations':   {'type': 'discrete',   'min': 10,   'max': 100, 'default': 30, 'step': 10},
    'ob_confidence_factor':  {'type': 'continuous', 'min': 0.5,  'max': 2.0, 'default': 1.0},
    'trending_rr_ratio':     {'type': 'continuous', 'min': 1.0,  'max': 4.0, 'default': 2.0},
    'normal_rr_ratio':       {'type': 'continuous', 'min': 1.0,  'max': 3.0, 'default': 1.5},
    'ranging_rr_ratio':      {'type': 'continuous', 'min': 0.8,  'max': 2.5, 'default': 1.2},

    # ===== Risk Management Parameters =====
    'max_hold_periods':         {'type': 'discrete',   'min': 50,    'max': 500, 'default': 200, 'step': 50},
    'max_position_size_pct':    {'type': 'continuous', 'min': 0.1,   'max': 1.0, 'default': 0.5},
    'max_drawdown_pct':         {'type': 'continuous', 'min': 0.02,  'max': 0.2, 'default': 0.1},
    'max_daily_loss_pct':       {'type': 'continuous', 'min': 0.01,  'max': 0.1, 'default': 0.05},
    'circuit_breaker_loss_pct': {'type': 'continuous', 'min': 0.02,  'max': 0.15,'default': 0.07},
    'circuit_breaker_duration': {'type': 'discrete',   'min': 60,    'max': 3600,'default': 300, 'step': 60},

    # ===== Fee Parameters =====
    'maker_fee_rate':  {'type': 'continuous', 'min': 0.0001, 'max': 0.002, 'default': 0.001},
    'taker_fee_rate':  {'type': 'continuous', 'min': 0.0001, 'max': 0.002, 'default': 0.001},
    'max_spread_pct':  {'type': 'continuous', 'min': 0.0001, 'max': 0.005, 'default': 0.001},

    # ===== Expected Value Parameters =====
    'ev_base_probability':       {'type': 'continuous', 'min': 0.3,   'max': 0.7, 'default': 0.5},
    'ev_strength_multiplier':    {'type': 'continuous', 'min': 0.5,   'max': 2.0, 'default': 1.0},
    'ev_confidence_multiplier':  {'type': 'continuous', 'min': 0.5,   'max': 2.0, 'default': 1.0},
    'ev_confirmation_multiplier':{'type': 'continuous', 'min': 0.5,   'max': 2.0, 'default': 1.0},
    'min_expected_value':        {'type': 'continuous', 'min': 0.0001,'max': 0.005,'default': 0.001},

    # ===== Boolean Flags =====
    'use_dynamic_orderbook_threshold': {'type': 'boolean', 'default': True},
    'use_dynamic_volume_threshold':    {'type': 'boolean', 'default': True},
    'use_dynamic_tp_sl':               {'type': 'boolean', 'default': True},
    'use_dynamic_rr_ratio':            {'type': 'boolean', 'default': True},
}


def _build_parameter_space(selected_params: List[str], custom_ranges: Optional[Dict] = None) -> 'ParameterSpace':
    """Build a ParameterSpace with correct types (continuous/discrete/boolean) for each parameter.

    Uses OPTIMIZATION_PARAM_DEFINITIONS as defaults, with optional custom_ranges overrides.
    """
    param_space = ParameterSpace()

    for param_name in selected_params:
        if param_name not in PARAM_TO_CONFIG and param_name not in BACKTEST_KWARGS_PARAMS:
            logger.warning(f"Unknown parameter '{param_name}' (not in PARAM_TO_CONFIG), skipping")
            continue

        # Start with built-in definition, fall back to generic continuous 0-1
        definition = OPTIMIZATION_PARAM_DEFINITIONS.get(param_name, {
            'type': 'continuous', 'min': 0.0, 'max': 1.0, 'default': 0.5
        })

        # Apply custom range overrides from the API request
        if custom_ranges and param_name in custom_ranges:
            cr = custom_ranges[param_name]
            if 'min' in cr:
                definition = {**definition, 'min': cr['min']}
            if 'max' in cr:
                definition = {**definition, 'max': cr['max']}
            if 'default' in cr:
                definition = {**definition, 'default': cr['default']}
            if 'step' in cr:
                definition = {**definition, 'step': cr['step']}

        p_type = definition.get('type', 'continuous')

        if p_type == 'boolean':
            param_space.add_boolean(
                name=param_name,
                default=definition.get('default', True),
                description=f"Boolean flag: {param_name}"
            )
        elif p_type == 'discrete':
            param_space.add_discrete(
                name=param_name,
                min_val=int(definition['min']),
                max_val=int(definition['max']),
                default=int(definition.get('default', (definition['min'] + definition['max']) // 2)),
                step=int(definition.get('step', 1)),
                description=f"Discrete parameter: {param_name}"
            )
        else:  # continuous
            step = definition.get('step')
            param_space.add_continuous(
                name=param_name,
                min_val=float(definition['min']),
                max_val=float(definition['max']),
                default=float(definition.get('default', (definition['min'] + definition['max']) / 2)),
                step=float(step) if step is not None else None,
                description=f"Continuous parameter: {param_name}"
            )

    return param_space


def execute_optimization(task_id: str, params: OptimizationParams):
    """Execute optimization in background thread using the optimization module.

    Flow: builds ParameterSpace -> creates evaluator via backtest_adapter ->
          wraps with progress tracking -> runs ParameterOptimizer -> stores results.
    """
    try:
        # Check if optimization module is available
        if not OPTIMIZATION_MODULE_AVAILABLE:
            raise ImportError("Optimization module not available. Please check imports.")

        # Find data file
        if params.data_file:
            # Specific file requested
            data_dir = Path(__file__).parent.parent.parent / "data" / params.data_source
            data_file_path = data_dir / params.data_file
            if data_file_path.exists():
                data_file = str(data_file_path)
            else:
                raise ValueError(f"Specified data file not found: {params.data_file} in {data_dir}")
        else:
            data_file = find_data_file(params.data_source, params.symbol)
        if not data_file:
            data_dir = Path(__file__).parent.parent.parent / "data" / params.data_source
            available = []
            if data_dir.exists():
                available = [f.name for f in list(data_dir.glob("*.h5"))[:10]]
            raise ValueError(
                f"No data file found for symbol '{params.symbol}' in '{params.data_source}'. "
                f"Available files: {available if available else '(none -- directory may not exist)'}"
            )

        logger.info(f"Optimization starting with data file: {data_file}")

        # Update progress
        tasks[task_id]["progress_data"]["message"] = "Loading configuration..."

        # Load config
        config = load_config()

        # Build parameter space with proper types
        selected_params = params.parameters or ['static_stop_loss_pct', 'static_take_profit_pct', 'target_rr_ratio']
        param_space = _build_parameter_space(selected_params, params.param_ranges)

        if len(param_space) == 0:
            available_params = sorted(list(PARAM_TO_CONFIG.keys()) + list(BACKTEST_KWARGS_PARAMS))
            raise ValueError(
                f"No valid parameters to optimize. Requested: {selected_params}. "
                f"Available parameters: {available_params[:20]}{'...' if len(available_params) > 20 else ''}"
            )

        logger.info(f"Optimizing {len(param_space)} parameters: {[p.name for p in param_space.parameters]}")

        # Update progress
        tasks[task_id]["progress_data"]["message"] = f"Creating evaluator for {len(param_space)} parameters..."

        # Create evaluator using our backtest_adapter
        evaluator = create_backtest_evaluator(
            data_file=data_file,
            base_config=config,
            quiet=True  # Suppress backtest output
        )

        # Cap trials for safety
        n_trials = min(params.n_trials, 500)

        # Create the objective function once -- reuse for all trials
        objective_fn = get_objective(params.objective)

        # Create optimizer config
        opt_config = OptimizationConfig(
            n_trials=n_trials,
            timeout=params.timeout if params.timeout else None,
            verbose=False,
            save_all_trials=True
        )

        # Create optimizer
        optimizer = ParameterOptimizer(
            parameter_space=param_space,
            objective=params.objective,
            method=params.method,
            config=opt_config
        )

        # Trial tracking for progress updates
        trial_results = []
        best_objective = float('-inf') if objective_fn.direction == 'maximize' else float('inf')
        current_trial = [0]  # Use list for closure mutation

        def _is_better(new_val, old_val):
            return objective_fn.is_better(new_val, old_val)

        # Create a wrapper evaluator that tracks progress
        def tracking_evaluator(trial_params):
            nonlocal best_objective
            current_trial[0] += 1
            trial_num = current_trial[0]

            # Check if cancelled
            if tasks[task_id].get("cancelled", False):
                raise StopIteration("Optimization cancelled")

            # Run the actual evaluation
            result = evaluator(trial_params)

            # Calculate objective value using the shared objective function
            objective_value = objective_fn(result)

            if _is_better(objective_value, best_objective):
                best_objective = objective_value

            # Store trial result
            trial_result = {
                "trial_id": trial_num,
                "objective_value": round(objective_value, 6) if isinstance(objective_value, float) else objective_value,
                "parameters": {k: round(v, 6) if isinstance(v, float) else v
                              for k, v in trial_params.items()},
                "metrics": {
                    "sharpe_ratio": round(result.metrics.get('sharpe_ratio', 0), 4),
                    "sortino_ratio": round(result.metrics.get('sortino_ratio', 0), 4),
                    "total_pnl_pct": round(result.metrics.get('total_pnl_pct', 0) * 100, 4),
                    "win_rate": round(result.metrics.get('win_rate', 0) * 100, 2),
                    "total_trades": result.metrics.get('total_trades', 0),
                    "max_drawdown_pct": round(result.metrics.get('max_drawdown_pct', 0) * 100, 4),
                    "profit_factor": round(result.metrics.get('profit_factor', 0), 4),
                    "calmar_ratio": round(result.metrics.get('calmar_ratio', 0), 4) if result.metrics.get('calmar_ratio') else None,
                    "avg_pnl_pct": round(result.metrics.get('avg_pnl_pct', 0) * 100, 4),
                }
            }
            trial_results.append(trial_result)

            # Update task progress
            progress_pct = (trial_num / n_trials) * 95
            best_display = round(best_objective, 4) if isinstance(best_objective, float) and best_objective != float('-inf') and best_objective != float('inf') else None
            tasks[task_id]["progress"] = progress_pct
            tasks[task_id]["progress_data"] = {
                "current_trial": trial_num,
                "total_trials": n_trials,
                "best_objective": best_display,
                "progress_pct": progress_pct,
                "message": f"Trial {trial_num}/{n_trials}: objective = {objective_value:.4f}"
            }

            # Garbage collection every 10 trials
            if trial_num % 10 == 0:
                gc.collect()

            return result

        # Replace evaluator with tracking version
        optimizer.set_eval_function(tracking_evaluator)

        # Run optimization
        tasks[task_id]["progress_data"]["message"] = f"Running {params.method} optimization with {n_trials} trials..."

        try:
            summary = optimizer.optimize(
                n_trials=n_trials,
                verbose=False,
                save_results=False  # We'll save manually
            )
        except StopIteration:
            logger.info(f"Optimization {task_id} cancelled")

        # Build final results (works for both completed and cancelled)
        def _build_results(cancelled: bool = False):
            if not trial_results:
                return

            # Sort by objective (handle both maximize and minimize)
            is_maximize = objective_fn.direction == 'maximize'
            trial_results.sort(key=lambda x: x["objective_value"], reverse=is_maximize)
            best_trial = trial_results[0]

            results[task_id] = {
                "best_parameters": best_trial["parameters"],
                "best_objective": best_trial["objective_value"],
                "best_metrics": best_trial["metrics"],
                "total_trials": len(trial_results),
                "successful_trials": len(trial_results),
                "trials": trial_results[:20],  # Top 20 trials
                "data_file": str(Path(data_file).name),
                "timestamp": datetime.now().isoformat(),
                "method": params.method,
                "objective_function": params.objective,
                "parameter_space": {
                    p.name: {
                        'type': p.param_type.value,
                        'min': p.min_value, 'max': p.max_value,
                        'default': p.default
                    } for p in param_space.parameters
                },
            }
            if cancelled:
                results[task_id]["cancelled"] = True

        # Check if cancelled
        if tasks[task_id].get("cancelled", False):
            _build_results(cancelled=True)
            tasks[task_id]["progress_data"]["message"] = "Optimization cancelled by user"
            return

        _build_results(cancelled=False)

        tasks[task_id]["status"] = "completed"
        tasks[task_id]["progress"] = 100
        tasks[task_id]["progress_data"]["progress_pct"] = 100

        best_obj_str = f"{results[task_id]['best_objective']:.4f}" if task_id in results else "N/A"
        tasks[task_id]["progress_data"]["message"] = f"Optimization completed! Best {params.objective}: {best_obj_str}"

        logger.info(f"Optimization completed: {len(trial_results)} trials, best objective: {best_obj_str}")

    except Exception as e:
        logger.error(f"Optimization failed: {e}")
        traceback.print_exc()
        tasks[task_id]["status"] = "failed"
        tasks[task_id]["error"] = str(e)
        if "progress_data" in tasks[task_id]:
            tasks[task_id]["progress_data"]["message"] = f"Failed: {str(e)}"


def generate_mock_optimization_results(params: OptimizationParams) -> Dict[str, Any]:
    """Generate mock optimization results."""
    trials = []
    for i in range(params.n_trials):
        trials.append({
            "trial_id": i + 1,
            "objective_value": random.uniform(-0.5, 2.0),
            "parameters": {
                "orderbook_imbalance_threshold": round(random.uniform(0.1, 0.5), 3),
                "volume_imbalance_threshold": round(random.uniform(0.3, 0.8), 3),
                "take_profit_pct": round(random.uniform(0.005, 0.03), 4),
                "stop_loss_pct": round(random.uniform(0.003, 0.02), 4),
            },
            "metrics": {
                "sharpe_ratio": round(random.uniform(0.5, 2.5), 2),
                "total_pnl_pct": round(random.uniform(-2, 5), 2),
                "win_rate": round(random.uniform(0.35, 0.65), 2),
            }
        })

    trials.sort(key=lambda x: x["objective_value"], reverse=True)

    return {
        "best_parameters": trials[0]["parameters"],
        "best_objective": trials[0]["objective_value"],
        "best_metrics": trials[0]["metrics"],
        "total_trials": params.n_trials,
        "trials": trials,
        "timestamp": datetime.now().isoformat(),
    }


# ========================
# Optimization Endpoints
# ========================

@router.post("/run")
async def run_optimization(params: OptimizationParams):
    """Start parameter optimization."""
    task_id = str(uuid.uuid4())

    tasks[task_id] = {
        "type": "optimization",
        "status": "running",
        "progress": 0,
        "started_at": datetime.now().isoformat(),
        "params": params.model_dump(),
        "progress_data": {
            "current_trial": 0,
            "total_trials": params.n_trials,
            "best_objective": None,
            "progress_pct": 0,
            "message": "Initializing optimization..."
        }
    }

    # Use a daemon thread to run optimization (prevents blocking the event loop)
    def run_optimization_wrapper():
        execute_optimization(task_id, params)

    thread = threading.Thread(target=run_optimization_wrapper, daemon=True)
    thread.start()

    return {"task_id": task_id, "status": "running"}


@router.get("/status/{task_id}")
async def get_optimization_status(task_id: str):
    """Get optimization task status."""
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")

    task = tasks[task_id]
    return {
        "task_id": task_id,
        "status": task["status"],
        "progress": task["progress"],
        "progress_data": task.get("progress_data"),
        "error": task.get("error")
    }


@router.get("/results/{task_id}")
async def get_optimization_results(task_id: str):
    """Get optimization results."""
    if task_id not in results:
        raise HTTPException(status_code=404, detail="Results not found")

    return results[task_id]


@router.post("/cancel/{task_id}")
async def cancel_optimization(task_id: str):
    """Cancel a running optimization task."""
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")

    task = tasks[task_id]

    if task["status"] == "running":
        task["status"] = "cancelled"
        task["cancelled"] = True
        logger.info(f"Optimization task {task_id} cancelled by user")
        return {"status": "cancelled", "message": "Optimization cancelled successfully"}
    elif task["status"] == "completed":
        return {"status": "completed", "message": "Task already completed"}
    elif task["status"] == "cancelled":
        return {"status": "cancelled", "message": "Task already cancelled"}
    else:
        return {"status": task["status"], "message": f"Task in state: {task['status']}"}
