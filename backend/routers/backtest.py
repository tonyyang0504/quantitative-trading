"""
Backtest router for the backend API.

Handles all backtest-related endpoints:
- POST /run           - Start a new backtest
- GET  /status/{id}   - Get backtest task status
- GET  /results/{id}  - Get backtest results
- GET  /results       - List all backtest results
- POST /cancel/{id}   - Cancel a running backtest
"""

import glob
import logging
import threading
import traceback
import uuid

import pandas as pd

from datetime import datetime
from pathlib import Path
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException

from backend.state import tasks, results, executor
from backend.models import BacktestParams

# Project imports
from src.backtesting.composite_signal_strategy import CompositeSignalStrategy
from config.backtest_config_manager import load_config
from scripts.backtest_all_detailed import run_backtest, calculate_strategy_metrics

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/backtest", tags=["backtest"])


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


def create_strategy_from_config(config) -> 'CompositeSignalStrategy':
    """Create a CompositeSignalStrategy instance from config file ONLY.

    This is EXACTLY like backtest_all_detailed.py main() - all parameters
    come from the config file, no frontend overrides.
    """
    return CompositeSignalStrategy.from_config(config)


def create_strategy_from_params(params: BacktestParams, config) -> 'CompositeSignalStrategy':
    """Create a CompositeSignalStrategy instance from frontend form parameters.

    All parameters come from the form - the form matches the config file structure.
    """
    strategy = CompositeSignalStrategy(
        # 4-component signal weights
        ob_weight=params.ob_weight,
        volume_signal_weight=params.volume_signal_weight,
        volume_confirmation_weight=params.volume_confirmation_weight,
        velocity_weight=params.velocity_weight,

        # Thresholds
        base_threshold=params.base_threshold,
        min_volume_confidence=params.min_volume_confidence,
        volume_veto_threshold=params.volume_veto_threshold,

        # Dynamic threshold
        use_dynamic_orderbook_threshold=params.use_dynamic_orderbook_threshold,
        use_dynamic_volume_threshold=params.use_dynamic_volume_threshold,
        target_volatility=params.target_volatility,
        min_vol_adjustment=params.min_vol_adjustment,
        max_vol_adjustment=params.max_vol_adjustment,
        volatility_lookback=params.volatility_lookback,

        # TP/SL
        use_dynamic_tp_sl=params.use_dynamic_tp_sl,
        use_dynamic_rr_ratio=params.use_dynamic_rr_ratio,
        target_rr_ratio=params.target_rr_ratio,
        trailing_stop_ratio=params.trailing_stop_ratio,
        min_edge_pct=params.min_edge_pct,
        static_stop_loss_pct=params.static_stop_loss_pct,
        static_take_profit_pct=params.static_take_profit_pct,
        static_trailing_stop_pct=params.static_trailing_stop_pct,
        min_stop_loss_pct=params.min_stop_loss_pct,
        max_stop_loss_pct=params.max_stop_loss_pct,
        min_take_profit_pct=params.min_take_profit_pct,
        max_take_profit_pct=params.max_take_profit_pct,

        # Fees
        maker_fee_rate=params.maker_fee_rate,
        taker_fee_rate=params.taker_fee_rate,
        max_spread_pct=params.max_spread_pct,

        # Risk management
        circuit_breaker_loss_pct=params.circuit_breaker_loss_pct,
        circuit_breaker_duration=params.circuit_breaker_duration,
        max_position_size_pct=params.max_position_size_pct,
        max_total_exposure_pct=params.max_total_exposure_pct,
        max_daily_loss_pct=params.max_daily_loss_pct,
        max_drawdown_pct=params.max_drawdown_pct,
        min_volatility=params.min_volatility,
        max_volatility=params.max_volatility,
        max_hold_periods=params.max_hold_periods,

        # Volume analyzer
        lookback_periods=params.lookback_periods,
        volume_surge_threshold=params.volume_surge_threshold,
        imbalance_threshold=params.imbalance_threshold,
        institutional_threshold=params.institutional_threshold,
        min_trades_for_signal=params.min_trades_for_signal,
        min_volume_multiplier=params.min_volume_multiplier,
        min_volume_confirmation_threshold=config.signal_generation.min_volume_confirmation_threshold,
        volume_breakout_multiplier=params.volume_breakout_multiplier,
        signal_combination_method=config.signal_generation.signal_combination_method,

        # Volume analyzer detection parameters (keep from config - too advanced for form)
        volume_surge_max_confidence_ratio=config.volume_analyzer.volume_surge_max_confidence_ratio,
        institutional_large_trade_ratio=config.volume_analyzer.institutional_large_trade_ratio,
        institutional_buy_sell_ratio=config.volume_analyzer.institutional_buy_sell_ratio,
        institutional_max_confidence_trades=config.volume_analyzer.institutional_max_confidence_trades,
        institutional_recent_trades_lookback=config.volume_analyzer.institutional_recent_trades_lookback,
        accumulation_min_bars=config.volume_analyzer.accumulation_min_bars,
        accumulation_imbalance_threshold=config.volume_analyzer.accumulation_imbalance_threshold,
        accumulation_consistency_threshold=config.volume_analyzer.accumulation_consistency_threshold,
        accumulation_strength_multiplier=config.volume_analyzer.accumulation_strength_multiplier,
        breakout_min_bars=config.volume_analyzer.breakout_min_bars,
        breakout_recent_bars_exclude=config.volume_analyzer.breakout_recent_bars_exclude,
        breakout_volume_ratio=config.volume_analyzer.breakout_volume_ratio,
        breakout_price_threshold=config.volume_analyzer.breakout_price_threshold,
        exhaustion_lookback_bars=config.volume_analyzer.exhaustion_lookback_bars,
        exhaustion_recent_bars=config.volume_analyzer.exhaustion_recent_bars,
        exhaustion_volume_trend_threshold=config.volume_analyzer.exhaustion_volume_trend_threshold,
        exhaustion_price_move_threshold=config.volume_analyzer.exhaustion_price_move_threshold,

        # Signal type weights (keep from config - too advanced for form)
        signal_type_weights=config.signal_type_weights.to_dict(),

        # Orderbook dynamics
        ob_dynamics_lookback_seconds=params.ob_lookback_seconds,
        ob_dynamics_num_levels=params.ob_num_levels,
        ob_dynamics_min_observations=params.ob_min_observations,
        ob_dynamics_time_window=params.ob_time_window,
        ob_dynamics_confidence_factor=params.ob_confidence_factor,

        # Expected value
        ev_base_probability=params.ev_base_probability,
        ev_strength_multiplier=params.ev_strength_multiplier,
        ev_confidence_multiplier=params.ev_confidence_multiplier,
        ev_confirmation_multiplier=params.ev_confirmation_multiplier,
        min_expected_value=params.min_expected_value,

        # Capital
        initial_capital=params.initial_capital,
    )

    # Update orderbook dynamics settings
    strategy.orderbook_dynamics.trending_rr_ratio = params.trending_rr_ratio
    strategy.orderbook_dynamics.normal_rr_ratio = params.normal_rr_ratio
    strategy.orderbook_dynamics.ranging_rr_ratio = params.ranging_rr_ratio
    strategy.orderbook_dynamics.trending_velocity_threshold = config.orderbook_dynamics.trending_velocity_threshold
    strategy.orderbook_dynamics.ranging_velocity_threshold = config.orderbook_dynamics.ranging_velocity_threshold

    return strategy


def execute_backtest_sync(task_id: str, params: BacktestParams):
    """Execute backtest synchronously in thread pool."""
    try:
        result = run_real_backtest(task_id, params)

        results[task_id] = result
        tasks[task_id]["status"] = "completed"
        tasks[task_id]["progress"] = 100
        tasks[task_id]["completed_at"] = datetime.now().isoformat()
        logger.info(f"Backtest {task_id} completed successfully")

    except Exception as e:
        logger.error(f"Backtest {task_id} failed: {e}")
        traceback.print_exc()
        tasks[task_id]["status"] = "failed"
        tasks[task_id]["error"] = str(e)


def run_real_backtest(task_id: str, params: BacktestParams) -> Dict[str, Any]:
    """Run the actual backtest using CompositeSignalStrategy.

    When use_config_defaults=True, this runs EXACTLY like backtest_all_detailed.py,
    loading all parameters from the config file.
    """
    try:
        # Load config
        config = load_config()

        # Update progress
        tasks[task_id]["progress"] = 10

        # Find data files
        data_dir = Path(__file__).parent.parent.parent / "data" / params.data_source

        # Map frontend symbol names to file patterns
        symbol_map = {
            "BTCUSDT": "btc",
            "ETHUSDT": "eth",
            "BNBUSDT": "bnb",
            "SOLUSDT": "sol",
            "XRPUSDT": "xrp",
            "DOGEUSDT": "doge",
        }

        if params.symbol == "all":
            pattern = str(data_dir / "*.h5")
        else:
            # Try exact match first, then mapped symbol
            symbol_pattern = symbol_map.get(params.symbol, params.symbol.lower().replace("usdt", ""))
            pattern = str(data_dir / f"*{symbol_pattern}*.h5")

        files = sorted(glob.glob(pattern))

        if not files:
            # List available files
            all_files = list(data_dir.glob("*.h5"))
            available = [f.name for f in all_files[:5]]
            raise ValueError(f"No data files found for symbol '{params.symbol}'. Available: {available}")

        # Use first file or all files
        data_file = files[0]  # For single run

        tasks[task_id]["progress"] = 20

        # Create strategy - use config defaults or frontend params
        if params.use_config_defaults:
            # Create strategy exactly like backtest_all_detailed.py main()
            strategy = create_strategy_from_config(config)
            initial_capital = config.capital.initial_capital
            confidence_threshold = config.signal_generation.confidence_threshold
            use_latency = config.latency_simulation.enabled
            latency_ms = config.latency_simulation.execution_latency_ms
            jitter_ms = config.latency_simulation.latency_jitter_ms
            min_bars_1m = config.warmup.min_1m_bars
            min_bars_5m = config.warmup.min_5m_bars
        else:
            # Use frontend parameters
            strategy = create_strategy_from_params(params, config)
            initial_capital = params.initial_capital
            confidence_threshold = params.confidence_threshold
            use_latency = params.latency_enabled
            latency_ms = params.execution_latency_ms
            jitter_ms = params.latency_jitter_ms
            min_bars_1m = params.min_1m_bars
            min_bars_5m = params.min_5m_bars

        tasks[task_id]["progress"] = 30

        # Run backtest - same as backtest_all_detailed.py
        trades, metrics, strategy = run_backtest(
            data_file,
            strategy,
            confidence_threshold=confidence_threshold,
            use_latency_simulation=use_latency,
            execution_latency_ms=latency_ms,
            latency_jitter_ms=jitter_ms,
            min_1m_bars=min_bars_1m,
            min_5m_bars=min_bars_5m,
        )

        tasks[task_id]["progress"] = 80

        # Calculate duration from trades (first entry to last exit)
        duration_hours = 0.0
        if trades and len(trades) > 0:
            try:
                first_entry = trades[0].get('entry_timestamp', 0) if isinstance(trades[0], dict) else 0
                last_exit = trades[-1].get('exit_timestamp', 0) if isinstance(trades[-1], dict) else 0
                if first_entry and last_exit and last_exit > first_entry:
                    duration_hours = (last_exit - first_entry) / (1000 * 60 * 60)  # ms to hours
            except Exception as e:
                logger.warning(f"Could not calculate duration: {e}")

        # Calculate metrics
        final_metrics = calculate_strategy_metrics(
            strategy.trade_results,
            trades,
            initial_capital=initial_capital,
            baseline_pnl_pct=0.0,
            duration_hours=duration_hours if duration_hours > 0 else None
        )

        tasks[task_id]["progress"] = 90

        # Format results for frontend
        formatted_trades = []
        equity_curve = [{"time": 0, "value": initial_capital}]
        current_equity = initial_capital

        for i, t in enumerate(trades):
            pnl_pct = t.get('pnl_pct', 0) if isinstance(t, dict) else 0
            pnl = current_equity * pnl_pct
            current_equity += pnl

            formatted_trades.append({
                "id": i + 1,
                "time": t.get('entry_timestamp', '') if isinstance(t, dict) else '',
                "symbol": params.symbol,
                "side": t.get('side', 'unknown').upper() if isinstance(t, dict) else 'UNKNOWN',
                "entry_price": t.get('entry_price', 0) if isinstance(t, dict) else 0,
                "exit_price": t.get('exit_price', 0) if isinstance(t, dict) else 0,
                "pnl": round(pnl, 2),
                "pnl_pct": round(pnl_pct * 100, 4),
                "duration": t.get('hold_duration_seconds', 0) if isinstance(t, dict) else 0,
                "volatility": t.get('volatility', 0) if isinstance(t, dict) else 0,
                "dynamic_threshold": t.get('dynamic_threshold', 0) if isinstance(t, dict) else 0,
            })

            equity_curve.append({
                "time": i + 1,
                "value": round(current_equity, 2)
            })

        # Save CSV files like backtest_all_detailed.py
        output_dir = Path(__file__).parent.parent.parent / "results"
        output_dir.mkdir(exist_ok=True)

        timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")

        # Save detailed trades CSV
        trades_filename = None
        if trades:
            trades_df = pd.DataFrame(trades)
            trades_filename = f"backtest_trades_{timestamp_str}.csv"
            trades_file = output_dir / trades_filename
            trades_df.to_csv(trades_file, index=False)
            logger.info(f"Saved {len(trades)} trades to: {trades_file}")

        # Save metrics CSV
        metrics_filename = None
        metrics_data = {
            'dataset': str(Path(data_file).name),
            'symbol': params.symbol,
            'timestamp': datetime.now().isoformat(),
            'duration_hours': round(duration_hours, 1),
            **final_metrics
        }
        metrics_df = pd.DataFrame([metrics_data])
        metrics_filename = f"backtest_metrics_{timestamp_str}.csv"
        metrics_file = output_dir / metrics_filename
        metrics_df.to_csv(metrics_file, index=False)
        logger.info(f"Saved metrics to: {metrics_file}")

        return {
            "parameters": params.model_dump(),
            "metrics": {
                "total_trades": final_metrics.get('total_trades', 0),
                "winning_trades": final_metrics.get('win_count', 0),
                "losing_trades": final_metrics.get('loss_count', 0),
                "win_rate": round(final_metrics.get('win_rate', 0) * 100, 2),
                "total_pnl": round((current_equity - initial_capital), 2),
                "total_pnl_pct": round(final_metrics.get('total_pnl_pct', 0) * 100, 4),
                "avg_trade_pnl": round(final_metrics.get('avg_pnl_pct', 0) * 100, 4),
                "profit_factor": round(final_metrics.get('profit_factor', 0), 2),
                "sharpe_ratio": round(final_metrics.get('sharpe_ratio', 0), 2),
                "sortino_ratio": round(final_metrics.get('sortino_ratio', 0), 2),
                "max_drawdown": round(final_metrics.get('max_drawdown_pct', 0) * 100, 2),
                "avg_volatility": round(final_metrics.get('avg_volatility', 0), 6),
                "long_count": final_metrics.get('long_count', 0),
                "short_count": final_metrics.get('short_count', 0),
                "long_pnl_pct": round(final_metrics.get('long_pnl_pct', 0) * 100, 4),
                "short_pnl_pct": round(final_metrics.get('short_pnl_pct', 0) * 100, 4),
                "long_win_rate": round(final_metrics.get('long_win_rate', 0) * 100, 2),
                "short_win_rate": round(final_metrics.get('short_win_rate', 0) * 100, 2),
                "avg_hold_duration_seconds": round(final_metrics.get('avg_hold_duration_seconds', 0), 1),
                "final_equity": round(current_equity, 2),
                # Additional metrics from backtest_all_detailed.py
                "avg_win_pct": round(final_metrics.get('avg_win_pct', 0) * 100, 4),
                "avg_loss_pct": round(final_metrics.get('avg_loss_pct', 0) * 100, 4),
                "max_win_pct": round(final_metrics.get('max_win_pct', 0) * 100, 4),
                "max_loss_pct": round(final_metrics.get('max_loss_pct', 0) * 100, 4),
                "baseline_pnl_pct": round(final_metrics.get('baseline_pnl_pct', 0) * 100, 4),
                "strategy_vs_baseline": round(final_metrics.get('strategy_vs_baseline', 0) * 100, 4),
                "min_volatility": round(final_metrics.get('min_volatility', 0), 6),
                "max_volatility": round(final_metrics.get('max_volatility', 0), 6),
                "avg_dynamic_threshold": round(final_metrics.get('avg_dynamic_threshold', 0), 4),
                "duration_hours": round(duration_hours, 1),
            },
            "trades": formatted_trades,
            "raw_trades": trades,  # Include raw trades for CSV generation
            "equity_curve": equity_curve,
            "data_file": str(Path(data_file).name),
            "timestamp": datetime.now().isoformat(),
            "csv_files": {
                "trades": trades_filename,
                "metrics": metrics_filename
            }
        }

    except Exception as e:
        logger.error(f"Real backtest failed: {e}")
        traceback.print_exc()
        raise


# ========================
# Backtest Endpoints
# ========================

@router.post("/run")
async def start_backtest(params: BacktestParams):
    """Start a new backtest."""
    task_id = str(uuid.uuid4())

    tasks[task_id] = {
        "status": "running",
        "progress": 0,
        "started_at": datetime.now().isoformat(),
        "params": params.model_dump()
    }

    # Use a daemon thread to run the backtest
    def run_backtest_wrapper():
        execute_backtest_sync(task_id, params)

    thread = threading.Thread(target=run_backtest_wrapper, daemon=True)
    thread.start()

    return {"task_id": task_id, "status": "running"}


@router.get("/status/{task_id}")
async def get_backtest_status(task_id: str):
    """Get backtest task status."""
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")

    return {
        "task_id": task_id,
        "status": tasks[task_id]["status"],
        "progress": tasks[task_id]["progress"]
    }


@router.get("/results/{task_id}")
async def get_backtest_results(task_id: str):
    """Get backtest results."""
    if task_id not in results:
        raise HTTPException(status_code=404, detail="Results not found")

    return results[task_id]


@router.get("/results")
async def list_backtest_results():
    """List all backtest results from both memory and saved files.

    For multi-dataset files, this returns:
    1. An aggregate entry (id: filename) showing combined metrics
    2. Individual dataset entries (id: filename::dataset_name) for each dataset
    """
    result_list = []

    # First, add results from memory (current session)
    for task_id, result in results.items():
        result_list.append({
            "id": task_id,
            "timestamp": result.get("timestamp"),
            "pnl": result.get("metrics", {}).get("total_pnl", 0),
            "trades": result.get("metrics", {}).get("total_trades", 0),
            "win_rate": result.get("metrics", {}).get("win_rate", 0),
            "duration_hours": result.get("metrics", {}).get("duration_hours", 0),
            "source": "memory"
        })

    # Then, add results from saved CSV files
    results_dir = Path(__file__).parent.parent.parent / "results"
    if results_dir.exists():
        metrics_files = sorted(results_dir.glob("backtest_metrics_*.csv"), reverse=True)

        for metrics_file in metrics_files[:20]:  # Limit to last 20 files
            try:
                # Parse timestamp from filename: backtest_metrics_YYYYMMDD_HHMMSS.csv
                name_parts = metrics_file.stem.split('_')
                if len(name_parts) >= 4:
                    date_str = name_parts[2]
                    time_str = name_parts[3]
                    timestamp = f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}T{time_str[:2]}:{time_str[2:4]}:{time_str[4:6]}"
                else:
                    timestamp = metrics_file.stat().st_mtime

                # Read metrics from CSV
                df = pd.read_csv(metrics_file)

                if len(df) > 0:
                    num_datasets = len(df)
                    has_dataset_column = 'dataset' in df.columns

                    # Calculate aggregate metrics across all datasets
                    total_pnl_pct = df['total_pnl_pct'].sum() if 'total_pnl_pct' in df.columns else 0
                    total_trades = int(df['total_trades'].sum()) if 'total_trades' in df.columns else 0
                    # Weighted average win rate by number of trades
                    if 'win_rate' in df.columns and 'total_trades' in df.columns:
                        weights = df['total_trades']
                        if weights.sum() > 0:
                            win_rate = (df['win_rate'] * weights).sum() / weights.sum() * 100
                        else:
                            win_rate = df['win_rate'].mean() * 100
                    elif 'win_rate' in df.columns:
                        win_rate = df['win_rate'].mean() * 100
                    else:
                        win_rate = 0

                    total_duration = df['duration_hours'].sum() if 'duration_hours' in df.columns else 0

                    # Add AGGREGATE entry for multi-dataset files
                    result_list.append({
                        "id": metrics_file.stem,
                        "timestamp": timestamp,
                        "pnl": round(total_pnl_pct * 100, 2),  # Convert to percentage
                        "trades": total_trades,
                        "win_rate": round(win_rate, 2),
                        "duration_hours": round(float(total_duration), 1),
                        "source": "file",
                        "filename": metrics_file.name,
                        "is_aggregate": True,
                        "dataset_count": num_datasets
                    })

                    # Add INDIVIDUAL dataset entries if file has multiple datasets
                    if has_dataset_column and num_datasets > 1:
                        for idx, row in df.iterrows():
                            dataset_name = row.get('dataset', f'dataset_{idx}')
                            dataset_pnl = row.get('total_pnl_pct', 0) * 100
                            dataset_trades = int(row.get('total_trades', 0))
                            dataset_win_rate = row.get('win_rate', 0) * 100
                            dataset_duration = row.get('duration_hours', 0)

                            # Extract symbol from dataset name (e.g., "btcfdusd_backtest_..." -> "BTCFDUSD")
                            symbol = ""
                            if isinstance(dataset_name, str) and '_backtest_' in dataset_name:
                                symbol = dataset_name.split('_backtest_')[0].upper()

                            result_list.append({
                                "id": f"{metrics_file.stem}::{dataset_name}",
                                "timestamp": timestamp,
                                "pnl": round(dataset_pnl, 2),
                                "trades": dataset_trades,
                                "win_rate": round(dataset_win_rate, 2),
                                "duration_hours": round(float(dataset_duration), 1),
                                "source": "file",
                                "filename": metrics_file.name,
                                "is_aggregate": False,
                                "dataset": dataset_name,
                                "parent_id": metrics_file.stem,
                                "symbol": symbol
                            })

            except Exception as e:
                logger.warning(f"Failed to parse metrics file {metrics_file.name}: {e}")
                continue

    return result_list


@router.post("/cancel/{task_id}")
async def cancel_backtest(task_id: str):
    """Cancel a running backtest."""
    if task_id not in tasks:
        raise HTTPException(status_code=404, detail="Task not found")

    tasks[task_id]["status"] = "cancelled"
    return {"task_id": task_id, "status": "cancelled"}
