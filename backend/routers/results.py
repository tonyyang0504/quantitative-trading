"""
Results router - endpoints for viewing, downloading, and analyzing backtest results.

Endpoints:
    GET  /api/results/download/{filename}
    GET  /api/results/view/{result_id:path}
    GET  /api/results/trades/{result_id:path}
    GET  /api/results/files
    DELETE /api/results/cache/{result_id:path}
    GET  /api/metrics/dashboard
    GET  /api/trades
"""

import gzip
import json
import logging
import random
import time
import traceback

import numpy as np
import pandas as pd

from datetime import datetime
from pathlib import Path

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, Response

from backend.state import results

logger = logging.getLogger(__name__)

router = APIRouter(tags=["results"])


# ========================
# Results Download
# ========================

@router.get("/api/results/download/{filename}")
async def download_result_file(filename: str):
    """Download a result CSV file."""
    results_dir = Path(__file__).parent.parent.parent / "results"
    file_path = results_dir / filename

    if not file_path.exists():
        raise HTTPException(status_code=404, detail="File not found")

    # Security check - only allow CSV files from results directory
    if not filename.endswith('.csv') or '..' in filename:
        raise HTTPException(status_code=400, detail="Invalid file request")

    return FileResponse(
        path=file_path,
        filename=filename,
        media_type='text/csv'
    )


@router.get("/api/results/view/{result_id:path}")
async def view_result_file(result_id: str):
    """Get result file contents for display with comprehensive analysis.

    Supports two modes:
    1. Individual dataset: result_id = "backtest_metrics_YYYYMMDD_HHMMSS::dataset_name"
    2. Aggregate view: result_id = "backtest_metrics_YYYYMMDD_HHMMSS"

    Will use pre-computed analysis JSON if available (for aggregate view only).
    """
    results_dir = Path(__file__).parent.parent.parent / "results"

    # Security check
    if '..' in result_id:
        raise HTTPException(status_code=400, detail="Invalid result ID")

    # Check if this is a request for a specific dataset
    dataset_filter = None
    is_aggregate = True
    if '::' in result_id:
        parts = result_id.split('::', 1)
        file_id = parts[0]
        dataset_filter = parts[1]
        is_aggregate = False
    else:
        file_id = result_id

    # ========================================
    # CHECK FOR PRE-COMPUTED ANALYSIS CACHE
    # Only for aggregate view (not filtered by dataset)
    # ========================================
    if is_aggregate:
        timestamp_part = file_id.replace('backtest_metrics_', '')
        analysis_gz_file = results_dir / f"backtest_analysis_{timestamp_part}.json.gz"
        analysis_json_file = results_dir / f"backtest_analysis_{timestamp_part}.json"

        # Prefer pre-compressed .json.gz (fastest: just read and send bytes)
        if analysis_gz_file.exists():
            try:
                logger.info(f"Serving pre-compressed cache: {analysis_gz_file.name}")
                with open(analysis_gz_file, 'rb') as f:
                    compressed_bytes = f.read()
                return Response(
                    content=compressed_bytes,
                    media_type="application/json",
                    headers={
                        "Content-Encoding": "gzip",
                        "Cache-Control": "no-cache",
                    }
                )
            except Exception as e:
                logger.warning(f"Failed to serve pre-compressed cache: {e}")

        # Fallback: uncompressed JSON cache
        elif analysis_json_file.exists():
            try:
                with open(analysis_json_file, 'r') as f:
                    pre_computed = json.load(f)

                logger.info(f"Using pre-computed analysis: {analysis_json_file.name}")

                # Return pre-computed data — trades excluded (lazy-loaded separately)
                result = {
                    "id": result_id,
                    "metrics": pre_computed.get("metrics", []),
                    "trades": [],
                    "summary": pre_computed.get("summary", {}),
                    "analysis": pre_computed.get("analysis", {}),
                    "aggregate_analysis": pre_computed.get("aggregate_analysis", {}),
                    "total_trades_in_file": pre_computed.get("total_trades_in_file", 0),
                    "is_aggregate": True,
                    "dataset_filter": None,
                    "strategy_parameters": pre_computed.get("strategy_parameters", {}),
                    "equity_curve": pre_computed.get("equity_curve", []),
                    "equity_curve_by_symbol": pre_computed.get("equity_curve_by_symbol", {}),
                    "has_baseline": pre_computed.get("has_baseline", False),
                    "pre_computed": True,
                    "trades_endpoint": f"/api/results/trades/{result_id}"
                }

                # Add deep_analysis if available
                if "deep_analysis" in pre_computed:
                    if "aggregate_analysis" not in result:
                        result["aggregate_analysis"] = {}
                    result["aggregate_analysis"]["deep_analysis"] = pre_computed["deep_analysis"]

                return result
            except Exception as e:
                logger.warning(f"Failed to load pre-computed analysis: {e}, falling back to on-the-fly calculation")

    # ========================================
    # FALL BACK TO ON-THE-FLY CALCULATION
    # ========================================
    metrics_file = results_dir / f"{file_id}.csv"
    trades_filename = file_id.replace('backtest_metrics_', 'backtest_trades_') + ".csv"
    trades_file = results_dir / trades_filename

    result = {
        "id": result_id,
        "metrics": [],
        "trades": [],
        "summary": {},
        "analysis": {},
        "total_trades_in_file": 0,
        "is_aggregate": is_aggregate,
        "dataset_filter": dataset_filter,
        "strategy_parameters": {}
    }

    # Load strategy parameters from backtest_config.json
    try:
        config_path = Path(__file__).parent.parent.parent / "config" / "backtest_config.json"
        if config_path.exists():
            with open(config_path, 'r') as f:
                config = json.load(f)

            # Extract key strategy parameters for display
            result["strategy_parameters"] = {
                "volume_analyzer": {
                    "volume_surge_threshold": config.get("volume_analyzer", {}).get("volume_surge_threshold", 2.0),
                    "imbalance_threshold": config.get("volume_analyzer", {}).get("imbalance_threshold", 0.3),
                    "institutional_threshold": config.get("volume_analyzer", {}).get("institutional_threshold", 5.0),
                },
                "signal_generation": {
                    "base_threshold": config.get("signal_generation", {}).get("base_threshold", 0.3),
                    "confidence_threshold": config.get("signal_generation", {}).get("confidence_threshold", 0.2),
                    "volume_veto_threshold": config.get("signal_generation", {}).get("volume_veto_threshold", -0.7),
                    "min_volume_confirmation_threshold": config.get("signal_generation", {}).get("min_volume_confirmation_threshold", 0.3),
                },
                "signal_weights": {
                    "ob_weight": config.get("signal_generation", {}).get("ob_weight", 0.25),
                    "volume_signal_weight": config.get("signal_generation", {}).get("volume_signal_weight", 0.25),
                    "volume_confirmation_weight": config.get("signal_generation", {}).get("volume_confirmation_weight", 0.25),
                    "velocity_weight": config.get("signal_generation", {}).get("velocity_weight", 0.25),
                },
                "tp_sl": {
                    "use_dynamic_tp_sl": config.get("tp_sl", {}).get("use_dynamic_tp_sl", True),
                    "target_rr_ratio": config.get("tp_sl", {}).get("target_rr_ratio", 1.5),
                    "static_stop_loss_pct": config.get("tp_sl", {}).get("static_stop_loss_pct", 0.002),
                    "static_take_profit_pct": config.get("tp_sl", {}).get("static_take_profit_pct", 0.005),
                    "enable_trailing_stop": config.get("tp_sl", {}).get("enable_trailing_stop", False),
                },
                "market_regime_rr": {
                    "trending_rr_ratio": config.get("orderbook_dynamics", {}).get("trending_rr_ratio", 1.5),
                    "normal_rr_ratio": config.get("orderbook_dynamics", {}).get("normal_rr_ratio", 1.5),
                    "ranging_rr_ratio": config.get("orderbook_dynamics", {}).get("ranging_rr_ratio", 1.5),
                },
                "fees": {
                    "maker_fee_rate": config.get("fees", {}).get("maker_fee_rate", 0.0),
                    "taker_fee_rate": config.get("fees", {}).get("taker_fee_rate", 0.001),
                },
                "latency": {
                    "enabled": config.get("latency_simulation", {}).get("enabled", True),
                    "execution_latency_ms": config.get("latency_simulation", {}).get("execution_latency_ms", 100),
                    "latency_jitter_ms": config.get("latency_simulation", {}).get("latency_jitter_ms", 50),
                },
                "capital": {
                    "initial_capital": config.get("capital", {}).get("initial_capital", 10000),
                }
            }
    except Exception as e:
        logger.warning(f"Failed to load strategy parameters: {e}")

    # Helper to safely get numeric value
    def safe_val(val, default=0):
        try:
            if hasattr(val, 'mean'):
                val = val.mean()
            if pd.isna(val) or np.isinf(val):
                return default
            return float(val)
        except:
            return default

    def safe_pct(val, default=0):
        return round(safe_val(val, default) * 100, 2)

    # Read metrics
    metrics_df = None
    if metrics_file.exists():
        try:
            metrics_df = pd.read_csv(metrics_file)
            metrics_df = metrics_df.replace([np.inf, -np.inf], np.nan)

            # Filter by dataset if specified
            if dataset_filter and 'dataset' in metrics_df.columns:
                metrics_df = metrics_df[metrics_df['dataset'] == dataset_filter]

            result["metrics"] = metrics_df.fillna(0).to_dict(orient='records')

            if len(metrics_df) > 0:
                if is_aggregate and len(metrics_df) > 1:
                    # AGGREGATE: Calculate combined metrics from all datasets
                    total_trades = int(metrics_df['total_trades'].sum()) if 'total_trades' in metrics_df.columns else 0
                    total_pnl_pct = metrics_df['total_pnl_pct'].sum() if 'total_pnl_pct' in metrics_df.columns else 0

                    # Weighted average win rate
                    if 'win_rate' in metrics_df.columns and 'total_trades' in metrics_df.columns:
                        weights = metrics_df['total_trades']
                        if weights.sum() > 0:
                            win_rate = (metrics_df['win_rate'] * weights).sum() / weights.sum()
                        else:
                            win_rate = metrics_df['win_rate'].mean()
                    else:
                        win_rate = metrics_df['win_rate'].mean() if 'win_rate' in metrics_df.columns else 0

                    # Weighted average for other metrics
                    def weighted_avg(col):
                        if col in metrics_df.columns and 'total_trades' in metrics_df.columns:
                            w = metrics_df['total_trades']
                            if w.sum() > 0:
                                return (metrics_df[col] * w).sum() / w.sum()
                        return metrics_df[col].mean() if col in metrics_df.columns else 0

                    total_duration = metrics_df['duration_hours'].sum() if 'duration_hours' in metrics_df.columns else 0

                    result["summary"] = {
                        "total_trades": total_trades,
                        "win_rate": safe_pct(win_rate),
                        "total_pnl_pct": safe_pct(total_pnl_pct),
                        "sharpe_ratio": round(safe_val(weighted_avg('sharpe_ratio')), 2),
                        "sortino_ratio": round(safe_val(weighted_avg('sortino_ratio')), 2),
                        "max_drawdown_pct": safe_pct(metrics_df['max_drawdown_pct'].max() if 'max_drawdown_pct' in metrics_df.columns else 0),
                        "profit_factor": round(safe_val(weighted_avg('profit_factor')), 2),
                        "avg_hold_duration": round(safe_val(weighted_avg('avg_hold_duration_seconds')), 1),
                        "final_equity": round(10000 * (1 + safe_val(total_pnl_pct)), 2),
                        "baseline_pnl_pct": safe_pct(metrics_df['baseline_pnl_pct'].sum() if 'baseline_pnl_pct' in metrics_df.columns else 0),
                        "strategy_vs_baseline": safe_pct(metrics_df['strategy_vs_baseline'].sum() if 'strategy_vs_baseline' in metrics_df.columns else 0),
                        "datasets": metrics_df['dataset'].dropna().unique().tolist() if 'dataset' in metrics_df.columns else [],
                        "duration_hours": round(safe_val(total_duration), 1),
                        "dataset_count": len(metrics_df),
                        "profitable_datasets": int((metrics_df['total_pnl_pct'] > 0).sum()) if 'total_pnl_pct' in metrics_df.columns else 0
                    }

                    # ========================================
                    # AGGREGATE-SPECIFIC ANALYSIS
                    # ========================================
                    aggregate_analysis = {}

                    # --- Symbol Breakdown ---
                    if 'dataset' in metrics_df.columns:
                        # Extract symbol from dataset name (e.g., "btcfdusd_backtest_..." -> "BTCFDUSD")
                        metrics_df['_symbol'] = metrics_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()

                        symbol_stats = []
                        for symbol in metrics_df['_symbol'].dropna().unique():
                            sym_data = metrics_df[metrics_df['_symbol'] == symbol]
                            sym_trades = int(sym_data['total_trades'].sum()) if 'total_trades' in sym_data.columns else 0
                            sym_pnl = sym_data['total_pnl_pct'].sum() if 'total_pnl_pct' in sym_data.columns else 0
                            sym_duration = sym_data['duration_hours'].sum() if 'duration_hours' in sym_data.columns else 0
                            sym_datasets = len(sym_data)
                            sym_profitable = int((sym_data['total_pnl_pct'] > 0).sum()) if 'total_pnl_pct' in sym_data.columns else 0

                            # Weighted average win rate
                            if 'win_rate' in sym_data.columns and sym_trades > 0:
                                sym_win_rate = (sym_data['win_rate'] * sym_data['total_trades']).sum() / sym_trades
                            else:
                                sym_win_rate = sym_data['win_rate'].mean() if 'win_rate' in sym_data.columns else 0

                            symbol_stats.append({
                                'symbol': symbol,
                                'trades': sym_trades,
                                'pnl_pct': safe_pct(sym_pnl),
                                'win_rate': safe_pct(sym_win_rate),
                                'duration_hours': round(safe_val(sym_duration), 1),
                                'datasets': sym_datasets,
                                'profitable_datasets': sym_profitable,
                                'trades_per_hour': round(sym_trades / sym_duration, 2) if sym_duration > 0 else 0
                            })

                        # Sort by PnL descending
                        symbol_stats.sort(key=lambda x: x['pnl_pct'], reverse=True)
                        aggregate_analysis['by_symbol'] = symbol_stats

                        # Best and worst symbols
                        if symbol_stats:
                            aggregate_analysis['best_symbol'] = symbol_stats[0]
                            aggregate_analysis['worst_symbol'] = symbol_stats[-1]

                    # --- Top/Bottom Performers ---
                    if 'total_pnl_pct' in metrics_df.columns:
                        top5 = metrics_df.nlargest(5, 'total_pnl_pct')
                        bottom5 = metrics_df.nsmallest(5, 'total_pnl_pct')

                        aggregate_analysis['top_performers'] = [
                            {
                                'dataset': row['dataset'],
                                'pnl_pct': safe_pct(row['total_pnl_pct']),
                                'trades': int(row.get('total_trades', 0)),
                                'win_rate': safe_pct(row.get('win_rate', 0))
                            }
                            for _, row in top5.iterrows()
                        ]

                        aggregate_analysis['bottom_performers'] = [
                            {
                                'dataset': row['dataset'],
                                'pnl_pct': safe_pct(row['total_pnl_pct']),
                                'trades': int(row.get('total_trades', 0)),
                                'win_rate': safe_pct(row.get('win_rate', 0))
                            }
                            for _, row in bottom5.iterrows()
                        ]

                    # --- Long vs Short Overall ---
                    if 'long_pnl_pct' in metrics_df.columns and 'short_pnl_pct' in metrics_df.columns:
                        total_long_pnl = metrics_df['long_pnl_pct'].sum()
                        total_short_pnl = metrics_df['short_pnl_pct'].sum()
                        total_long_trades = metrics_df['long_count'].sum() if 'long_count' in metrics_df.columns else 0
                        total_short_trades = metrics_df['short_count'].sum() if 'short_count' in metrics_df.columns else 0

                        aggregate_analysis['long_short_summary'] = {
                            'long_pnl_pct': safe_pct(total_long_pnl),
                            'short_pnl_pct': safe_pct(total_short_pnl),
                            'long_trades': int(total_long_trades),
                            'short_trades': int(total_short_trades),
                            'long_win_rate': safe_pct((metrics_df['long_win_rate'] * metrics_df['long_count']).sum() / total_long_trades) if total_long_trades > 0 else 0,
                            'short_win_rate': safe_pct((metrics_df['short_win_rate'] * metrics_df['short_count']).sum() / total_short_trades) if total_short_trades > 0 else 0
                        }

                    # --- Dataset Duration Analysis ---
                    if 'duration_hours' in metrics_df.columns and 'total_pnl_pct' in metrics_df.columns:
                        # Bin by duration
                        short_dur = metrics_df[metrics_df['duration_hours'] <= 10]
                        medium_dur = metrics_df[(metrics_df['duration_hours'] > 10) & (metrics_df['duration_hours'] <= 50)]
                        long_dur = metrics_df[metrics_df['duration_hours'] > 50]

                        aggregate_analysis['by_duration'] = {
                            'short': {
                                'label': '0-10h',
                                'count': len(short_dur),
                                'pnl_pct': safe_pct(short_dur['total_pnl_pct'].sum()),
                                'avg_pnl_pct': safe_pct(short_dur['total_pnl_pct'].mean()) if len(short_dur) > 0 else 0
                            },
                            'medium': {
                                'label': '10-50h',
                                'count': len(medium_dur),
                                'pnl_pct': safe_pct(medium_dur['total_pnl_pct'].sum()),
                                'avg_pnl_pct': safe_pct(medium_dur['total_pnl_pct'].mean()) if len(medium_dur) > 0 else 0
                            },
                            'long': {
                                'label': '50h+',
                                'count': len(long_dur),
                                'pnl_pct': safe_pct(long_dur['total_pnl_pct'].sum()),
                                'avg_pnl_pct': safe_pct(long_dur['total_pnl_pct'].mean()) if len(long_dur) > 0 else 0
                            }
                        }

                    result["aggregate_analysis"] = aggregate_analysis

                else:
                    # SINGLE DATASET: Use first/only row
                    m = metrics_df.iloc[0]
                    result["summary"] = {
                        "total_trades": int(safe_val(m.get('total_trades', 0))),
                        "win_rate": safe_pct(m.get('win_rate', 0)),
                        "total_pnl_pct": safe_pct(m.get('total_pnl_pct', 0)),
                        "sharpe_ratio": round(safe_val(m.get('sharpe_ratio', 0)), 2),
                        "sortino_ratio": round(safe_val(m.get('sortino_ratio', 0)), 2),
                        "max_drawdown_pct": safe_pct(m.get('max_drawdown_pct', 0)),
                        "profit_factor": round(safe_val(m.get('profit_factor', 0)), 2),
                        "avg_hold_duration": round(safe_val(m.get('avg_hold_duration_seconds', 0)), 1),
                        "final_equity": round(safe_val(m.get('final_equity', 10000)), 2),
                        "baseline_pnl_pct": safe_pct(m.get('baseline_pnl_pct', 0)),
                        "strategy_vs_baseline": safe_pct(m.get('strategy_vs_baseline', 0)),
                        "datasets": [m.get('dataset', '')] if 'dataset' in m else [],
                        "duration_hours": round(safe_val(m.get('duration_hours', 0)), 1),
                        "dataset_count": 1
                    }
        except Exception as e:
            logger.warning(f"Failed to read metrics file: {e}")

    # Read trades and perform analysis
    trades_df = None
    if trades_file.exists():
        try:
            trades_df = pd.read_csv(trades_file)

            # Filter by dataset if specified
            if dataset_filter and 'dataset' in trades_df.columns:
                trades_df = trades_df[trades_df['dataset'] == dataset_filter]

            result["total_trades_in_file"] = len(trades_df)

            # Select key columns for display
            display_cols = ['trade_number', 'timestamp', 'side', 'entry_price', 'exit_price',
                           'exit_reason', 'pnl_pct', 'hold_duration_seconds', 'dataset']
            available_cols = [c for c in display_cols if c in trades_df.columns]
            df_display = trades_df[available_cols].copy()
            df_display = df_display.replace([np.inf, -np.inf], np.nan).fillna('')
            result["trades"] = df_display.to_dict(orient='records')

            # ========================================
            # COMPREHENSIVE TRADE ANALYSIS
            # ========================================
            analysis = {}

            # --- 1. Performance by Side (Long vs Short) ---
            if 'side' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                long_trades = trades_df[trades_df['side'] == 'long']
                short_trades = trades_df[trades_df['side'] == 'short']

                analysis['by_side'] = {
                    'long': {
                        'count': len(long_trades),
                        'win_count': len(long_trades[long_trades['pnl_pct'] > 0]),
                        'win_rate': safe_pct(len(long_trades[long_trades['pnl_pct'] > 0]) / len(long_trades)) if len(long_trades) > 0 else 0,
                        'total_pnl': safe_pct(long_trades['pnl_pct'].sum()),
                        'avg_pnl': safe_pct(long_trades['pnl_pct'].mean()),
                    },
                    'short': {
                        'count': len(short_trades),
                        'win_count': len(short_trades[short_trades['pnl_pct'] > 0]),
                        'win_rate': safe_pct(len(short_trades[short_trades['pnl_pct'] > 0]) / len(short_trades)) if len(short_trades) > 0 else 0,
                        'total_pnl': safe_pct(short_trades['pnl_pct'].sum()),
                        'avg_pnl': safe_pct(short_trades['pnl_pct'].mean()),
                    }
                }

            # --- 2. Exit Reason Breakdown ---
            if 'exit_reason' in trades_df.columns:
                exit_counts = trades_df['exit_reason'].value_counts().to_dict()
                exit_pnl = trades_df.groupby('exit_reason')['pnl_pct'].agg(['sum', 'mean', 'count']).to_dict('index')

                analysis['by_exit_reason'] = {}
                for reason, count in exit_counts.items():
                    stats = exit_pnl.get(reason, {})
                    analysis['by_exit_reason'][reason] = {
                        'count': int(count),
                        'pct_of_total': round(count / len(trades_df) * 100, 1),
                        'total_pnl': safe_pct(stats.get('sum', 0)),
                        'avg_pnl': safe_pct(stats.get('mean', 0)),
                    }

            # --- 3. Win/Loss Analysis ---
            if 'pnl_pct' in trades_df.columns:
                wins = trades_df[trades_df['pnl_pct'] > 0]
                losses = trades_df[trades_df['pnl_pct'] <= 0]

                analysis['win_loss'] = {
                    'win_count': len(wins),
                    'loss_count': len(losses),
                    'avg_win': safe_pct(wins['pnl_pct'].mean()) if len(wins) > 0 else 0,
                    'avg_loss': safe_pct(losses['pnl_pct'].mean()) if len(losses) > 0 else 0,
                    'max_win': safe_pct(wins['pnl_pct'].max()) if len(wins) > 0 else 0,
                    'max_loss': safe_pct(losses['pnl_pct'].min()) if len(losses) > 0 else 0,
                    'win_loss_ratio': round(abs(safe_val(wins['pnl_pct'].mean()) / safe_val(losses['pnl_pct'].mean())) if len(losses) > 0 and safe_val(losses['pnl_pct'].mean()) != 0 else 0, 2),
                    'expectancy': safe_pct(trades_df['pnl_pct'].mean()),
                }

                # Win/Loss streaks
                pnl_signs = (trades_df['pnl_pct'] > 0).astype(int)
                streak_changes = pnl_signs.diff().fillna(0) != 0
                streak_groups = streak_changes.cumsum()
                streaks = trades_df.groupby(streak_groups).size()
                win_streaks = streaks[pnl_signs.groupby(streak_groups).first() == 1]
                loss_streaks = streaks[pnl_signs.groupby(streak_groups).first() == 0]

                analysis['win_loss']['max_win_streak'] = int(win_streaks.max()) if len(win_streaks) > 0 else 0
                analysis['win_loss']['max_loss_streak'] = int(loss_streaks.max()) if len(loss_streaks) > 0 else 0

            # --- 4. Hold Duration Analysis ---
            if 'hold_duration_seconds' in trades_df.columns:
                durations = trades_df['hold_duration_seconds'].dropna()
                analysis['hold_duration'] = {
                    'avg': round(safe_val(durations.mean()), 1),
                    'min': round(safe_val(durations.min()), 1),
                    'max': round(safe_val(durations.max()), 1),
                    'median': round(safe_val(durations.median()), 1),
                }

                # Duration by outcome
                if 'pnl_pct' in trades_df.columns:
                    wins = trades_df[trades_df['pnl_pct'] > 0]
                    losses = trades_df[trades_df['pnl_pct'] <= 0]
                    analysis['hold_duration']['avg_win_duration'] = round(safe_val(wins['hold_duration_seconds'].mean()), 1)
                    analysis['hold_duration']['avg_loss_duration'] = round(safe_val(losses['hold_duration_seconds'].mean()), 1)

            # --- 5. Risk Analysis ---
            if 'pnl_pct' in trades_df.columns:
                pnl_series = trades_df['pnl_pct'].dropna()
                analysis['risk'] = {
                    'volatility': round(safe_val(pnl_series.std()) * 100, 4),
                    'skewness': round(safe_val(pnl_series.skew()), 2),
                    'positive_pct': round(len(pnl_series[pnl_series > 0]) / len(pnl_series) * 100, 1) if len(pnl_series) > 0 else 0,
                }

                # PnL distribution buckets
                if len(pnl_series) > 0:
                    pnl_pct_values = pnl_series * 100  # Convert to percentage
                    analysis['risk']['pnl_distribution'] = {
                        'large_loss': int(len(pnl_pct_values[pnl_pct_values < -0.1])),  # < -0.1%
                        'small_loss': int(len(pnl_pct_values[(pnl_pct_values >= -0.1) & (pnl_pct_values < 0)])),
                        'small_win': int(len(pnl_pct_values[(pnl_pct_values >= 0) & (pnl_pct_values < 0.1)])),
                        'large_win': int(len(pnl_pct_values[pnl_pct_values >= 0.1])),  # >= 0.1%
                    }

            # --- 6. Signal Analysis (if available) ---
            if 'order_book_signal' in trades_df.columns or 'volume_signal' in trades_df.columns:
                signal_cols = ['order_book_signal', 'volume_signal', 'volume_confirmation', 'combined_strength', 'confidence']
                available_signal_cols = [c for c in signal_cols if c in trades_df.columns]

                if available_signal_cols:
                    analysis['signals'] = {}
                    for col in available_signal_cols:
                        analysis['signals'][col] = {
                            'avg': round(safe_val(trades_df[col].mean()), 4),
                            'min': round(safe_val(trades_df[col].min()), 4),
                            'max': round(safe_val(trades_df[col].max()), 4),
                        }

                    # Signal strength vs outcome correlation
                    if 'combined_strength' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                        corr = trades_df[['combined_strength', 'pnl_pct']].corr().iloc[0, 1]
                        analysis['signals']['strength_pnl_correlation'] = round(safe_val(corr), 3)

            # --- 7. Market Regime Analysis (if available) ---
            if 'market_regime' in trades_df.columns:
                regime_stats = trades_df.groupby('market_regime').agg({
                    'pnl_pct': ['count', 'sum', 'mean']
                }).round(4)

                analysis['by_market_regime'] = {}
                for regime in trades_df['market_regime'].unique():
                    regime_trades = trades_df[trades_df['market_regime'] == regime]
                    analysis['by_market_regime'][regime] = {
                        'count': len(regime_trades),
                        'win_rate': safe_pct(len(regime_trades[regime_trades['pnl_pct'] > 0]) / len(regime_trades)) if len(regime_trades) > 0 else 0,
                        'total_pnl': safe_pct(regime_trades['pnl_pct'].sum()),
                        'avg_pnl': safe_pct(regime_trades['pnl_pct'].mean()),
                    }

            # --- 8. Risk Level Analysis (if available) ---
            if 'risk_level' in trades_df.columns:
                analysis['by_risk_level'] = {}
                for level in trades_df['risk_level'].unique():
                    level_trades = trades_df[trades_df['risk_level'] == level]
                    analysis['by_risk_level'][str(level)] = {
                        'count': len(level_trades),
                        'win_rate': safe_pct(len(level_trades[level_trades['pnl_pct'] > 0]) / len(level_trades)) if len(level_trades) > 0 else 0,
                        'total_pnl': safe_pct(level_trades['pnl_pct'].sum()),
                        'avg_pnl': safe_pct(level_trades['pnl_pct'].mean()),
                    }

            # --- 9. Volatility Analysis (if available) ---
            if 'volatility' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                vol_median = trades_df['volatility'].median()
                low_vol = trades_df[trades_df['volatility'] <= vol_median]
                high_vol = trades_df[trades_df['volatility'] > vol_median]

                analysis['by_volatility'] = {
                    'low_volatility': {
                        'count': len(low_vol),
                        'win_rate': safe_pct(len(low_vol[low_vol['pnl_pct'] > 0]) / len(low_vol)) if len(low_vol) > 0 else 0,
                        'total_pnl': safe_pct(low_vol['pnl_pct'].sum()),
                        'avg_pnl': safe_pct(low_vol['pnl_pct'].mean()),
                    },
                    'high_volatility': {
                        'count': len(high_vol),
                        'win_rate': safe_pct(len(high_vol[high_vol['pnl_pct'] > 0]) / len(high_vol)) if len(high_vol) > 0 else 0,
                        'total_pnl': safe_pct(high_vol['pnl_pct'].sum()),
                        'avg_pnl': safe_pct(high_vol['pnl_pct'].mean()),
                    },
                    'avg_volatility': round(safe_val(trades_df['volatility'].mean()) * 100, 2),
                }

            # --- 10. Equity Curve Data ---
            if 'pnl_pct' in trades_df.columns:
                try:
                    # Determine timestamp column - prefer exit_timestamp, fall back to timestamp
                    time_col = 'exit_timestamp' if 'exit_timestamp' in trades_df.columns else 'timestamp'

                    # Sort by timestamp - include side for markers
                    cols_needed = [time_col, 'pnl_pct', 'entry_price', 'exit_price']
                    if 'side' in trades_df.columns:
                        cols_needed.append('side')
                    if 'dataset' in trades_df.columns:
                        cols_needed.append('dataset')

                    # Only include columns that exist
                    cols_needed = [c for c in cols_needed if c in trades_df.columns]
                    curve_df = trades_df[cols_needed].copy()

                    # Convert timestamp - handle both Unix timestamp (numeric) and string formats
                    time_values = curve_df[time_col]
                    if pd.api.types.is_numeric_dtype(time_values):
                        # Unix timestamp in seconds (e.g., 1765618000)
                        curve_df['_timestamp'] = pd.to_datetime(time_values, unit='s', errors='coerce')
                    else:
                        # String timestamp (e.g., "2025-12-13 01:15:31")
                        curve_df['_timestamp'] = pd.to_datetime(time_values, errors='coerce')
                    curve_df = curve_df.dropna(subset=['_timestamp', 'pnl_pct'])
                    curve_df = curve_df.sort_values('_timestamp')

                    if len(curve_df) > 0:
                        # Calculate cumulative equity (starting at $10,000)
                        # pnl_pct is stored as decimal ratio (0.001 = 0.1% per trade)
                        # Use cumulative SUM for non-compounding returns (each trade is independent)
                        # Formula: equity = initial * (1 + sum(pnl_pct))
                        curve_df['cumulative_pnl'] = 10000 * (1 + curve_df['pnl_pct'].cumsum())

                        # For single-dataset: Calculate baseline using entry/exit prices (buy & hold)
                        # For aggregate (multiple datasets/symbols): Use flat baseline
                        is_multi_dataset = 'dataset' in curve_df.columns and curve_df['dataset'].nunique() > 1

                        if 'entry_price' not in curve_df.columns or 'exit_price' not in curve_df.columns:
                            curve_df['baseline'] = 10000
                        elif is_multi_dataset:
                            # For aggregate: compute per-dataset buy-and-hold returns cumulatively
                            # Track the last B&H return per dataset, sum them for combined baseline
                            curve_df['baseline'] = 10000.0
                            dataset_first_prices = {}
                            dataset_last_bh = {}  # last known B&H return per dataset

                            for i, row in curve_df.iterrows():
                                ds = row.get('dataset', 'default')
                                ep = row.get('entry_price')
                                xp = row.get('exit_price')

                                # Record first entry price per dataset
                                if ds not in dataset_first_prices and pd.notna(ep) and ep > 0:
                                    dataset_first_prices[ds] = float(ep)

                                # Calculate B&H return for this dataset at this trade's exit point
                                fp = dataset_first_prices.get(ds)
                                if fp and pd.notna(xp) and fp > 0:
                                    dataset_last_bh[ds] = (float(xp) - fp) / fp

                                # Combined baseline = $10k * (1 + sum of all datasets' latest B&H returns)
                                total_bh = sum(dataset_last_bh.values())
                                curve_df.at[i, 'baseline'] = round(10000 * (1 + total_bh), 4)
                        else:
                            # For single dataset: use buy & hold baseline
                            curve_df_clean = curve_df.dropna(subset=['entry_price', 'exit_price'])
                            if len(curve_df_clean) > 0:
                                first_price = curve_df_clean['entry_price'].iloc[0]
                                if first_price and first_price > 0:
                                    curve_df['baseline'] = (curve_df['exit_price'] / first_price) * 10000
                                else:
                                    curve_df['baseline'] = 10000
                            else:
                                curve_df['baseline'] = 10000

                        # Fill any remaining NaN in baseline
                        curve_df['baseline'] = curve_df['baseline'].fillna(10000)

                        # Build equity curve data for chart
                        # lightweight-charts requires STRICTLY ASCENDING timestamps
                        equity_curve = []
                        last_ts = -1

                        for idx, (_, row) in enumerate(curve_df.iterrows()):
                            # Use millisecond precision if available, otherwise add index offset
                            if pd.notna(row['_timestamp']):
                                # Get timestamp with millisecond precision
                                ts_float = row['_timestamp'].timestamp()
                                ts = int(ts_float)

                                # If same second as last, add small offset to ensure ascending
                                if ts <= last_ts:
                                    ts = last_ts + 1
                                last_ts = ts
                            else:
                                continue

                            strategy_val = row['cumulative_pnl']
                            baseline_val = row['baseline']

                            # Skip any row with NaN or inf values
                            if pd.isna(strategy_val) or pd.isna(baseline_val) or \
                               np.isinf(strategy_val) or np.isinf(baseline_val):
                                continue

                            point = {
                                'time': ts,
                                'strategy': round(float(strategy_val), 4),
                                'baseline': round(float(baseline_val), 4),
                                'diff': round(float(strategy_val - baseline_val), 4)
                            }

                            # Add side for markers (long=buy, short=sell)
                            if 'side' in row and pd.notna(row['side']):
                                point['side'] = row['side']
                            # Add pnl for win/loss coloring
                            if pd.notna(row['pnl_pct']):
                                point['pnl'] = round(float(row['pnl_pct'] * 100), 3)

                            equity_curve.append(point)

                        if equity_curve:
                            # Add starting point at beginning if we have data
                            first_time = equity_curve[0]['time'] - 1
                            equity_curve.insert(0, {
                                'time': first_time,
                                'strategy': 10000,
                                'baseline': 10000,
                                'diff': 0
                            })

                            result["equity_curve"] = equity_curve
                            # Baseline is always meaningful now (per-dataset B&H for aggregate)
                            result["has_baseline"] = True

                            # --- Per-symbol equity curves (only for multi-dataset) ---
                            if is_multi_dataset and 'dataset' in curve_df.columns:
                                try:
                                    import re as _re
                                    equity_by_symbol = {}

                                    # Group datasets by symbol (multiple datasets may map to same symbol)
                                    symbol_groups = {}  # symbol_label -> list of dataset names
                                    for ds_name in curve_df['dataset'].unique():
                                        m = _re.match(r'^(\w+?(?:USDT|FDUSD|BTC|ETH|BUSD))', str(ds_name), _re.IGNORECASE)
                                        symbol_label = m.group(1).upper() if m else str(ds_name)
                                        if symbol_label not in symbol_groups:
                                            symbol_groups[symbol_label] = []
                                        symbol_groups[symbol_label].append(ds_name)

                                    for symbol_label, ds_names in symbol_groups.items():
                                        # Get all rows for this symbol's datasets
                                        sym_df = curve_df[curve_df['dataset'].isin(ds_names)].sort_values('_timestamp').copy()
                                        if len(sym_df) == 0:
                                            continue

                                        # Strategy: cumulative equity from this symbol's trades
                                        sym_df['sym_strategy'] = 10000 * (1 + sym_df['pnl_pct'].cumsum())

                                        # Baseline: buy & hold per dataset within this symbol
                                        sym_df['sym_baseline'] = 10000.0
                                        ds_first = {}
                                        ds_last_bh = {}
                                        for i, row in sym_df.iterrows():
                                            ds = row.get('dataset', 'default')
                                            ep = row.get('entry_price')
                                            xp = row.get('exit_price')
                                            if ds not in ds_first and pd.notna(ep) and ep > 0:
                                                ds_first[ds] = float(ep)
                                            fp = ds_first.get(ds)
                                            if fp and pd.notna(xp) and fp > 0:
                                                ds_last_bh[ds] = (float(xp) - fp) / fp
                                            total_bh = sum(ds_last_bh.values())
                                            sym_df.at[i, 'sym_baseline'] = round(10000 * (1 + total_bh), 4)
                                        sym_df['sym_baseline'] = sym_df['sym_baseline'].fillna(10000)

                                        # Build per-symbol curve points
                                        sym_curve = []
                                        sym_last_ts = -1
                                        for _, srow in sym_df.iterrows():
                                            if pd.notna(srow['_timestamp']):
                                                sts = int(srow['_timestamp'].timestamp())
                                                if sts <= sym_last_ts:
                                                    sts = sym_last_ts + 1
                                                sym_last_ts = sts
                                            else:
                                                continue
                                            sv = srow['sym_strategy']
                                            bv = srow['sym_baseline']
                                            if pd.isna(sv) or pd.isna(bv) or np.isinf(sv) or np.isinf(bv):
                                                continue
                                            pt = {
                                                'time': sts,
                                                'strategy': round(float(sv), 4),
                                                'baseline': round(float(bv), 4),
                                                'diff': round(float(sv - bv), 4)
                                            }
                                            if 'side' in srow and pd.notna(srow['side']):
                                                pt['side'] = srow['side']
                                            if pd.notna(srow['pnl_pct']):
                                                pt['pnl'] = round(float(srow['pnl_pct'] * 100), 3)
                                            sym_curve.append(pt)

                                        if sym_curve:
                                            sym_curve.insert(0, {
                                                'time': sym_curve[0]['time'] - 1,
                                                'strategy': 10000,
                                                'baseline': 10000,
                                                'diff': 0
                                            })
                                            equity_by_symbol[symbol_label] = sym_curve

                                    if equity_by_symbol:
                                        result["equity_curve_by_symbol"] = equity_by_symbol
                                except Exception as sym_eq_err:
                                    logger.warning(f"Failed to compute per-symbol equity curves: {sym_eq_err}")
                                    import traceback
                                    traceback.print_exc()
                except Exception as e:
                    logger.warning(f"Failed to calculate equity curve: {e}")
                    import traceback
                    traceback.print_exc()

            result["analysis"] = analysis

            # ========================================
            # AGGREGATE DEEP ANALYSIS (using trades_df)
            # Only for aggregate view with multiple datasets
            # ========================================
            if is_aggregate and "aggregate_analysis" in result and len(trades_df) > 0:
                deep_analysis = {}

                # --- 0a. Long vs Short Direction Comparison ---
                if 'side' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        direction_stats = {}
                        for direction in ['long', 'short']:
                            dir_trades = trades_df[trades_df['side'] == direction]
                            if len(dir_trades) > 0:
                                wins = dir_trades[dir_trades['pnl_pct'] > 0]
                                losses = dir_trades[dir_trades['pnl_pct'] <= 0]
                                total_win_pnl = wins['pnl_pct'].sum() if len(wins) > 0 else 0
                                total_loss_pnl = abs(losses['pnl_pct'].sum()) if len(losses) > 0 else 0
                                profit_factor = round(total_win_pnl / total_loss_pnl, 2) if total_loss_pnl > 0 else 0
                                direction_stats[direction] = {
                                    'trades': len(dir_trades),
                                    'win_rate': safe_pct(len(wins) / len(dir_trades)),
                                    'total_pnl': safe_pct(dir_trades['pnl_pct'].sum()),
                                    'avg_pnl': safe_pct(dir_trades['pnl_pct'].mean()),
                                    'avg_win': safe_pct(wins['pnl_pct'].mean()) if len(wins) > 0 else 0,
                                    'avg_loss': safe_pct(losses['pnl_pct'].mean()) if len(losses) > 0 else 0,
                                    'profit_factor': profit_factor
                                }
                            else:
                                direction_stats[direction] = {
                                    'trades': 0, 'win_rate': 0, 'total_pnl': 0, 'avg_pnl': 0,
                                    'avg_win': 0, 'avg_loss': 0, 'profit_factor': 0
                                }
                        deep_analysis['by_direction'] = direction_stats
                    except Exception as e:
                        logger.warning(f"Failed direction analysis: {e}")

                # --- 0b. Per-Symbol Direction Analysis ---
                if 'side' in trades_df.columns and 'dataset' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        trades_df['_sym'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                        symbol_dir_stats = []
                        for symbol in sorted(trades_df['_sym'].dropna().unique()):
                            sym_trades = trades_df[trades_df['_sym'] == symbol]
                            long_t = sym_trades[sym_trades['side'] == 'long']
                            short_t = sym_trades[sym_trades['side'] == 'short']

                            long_wins = long_t[long_t['pnl_pct'] > 0] if len(long_t) > 0 else pd.DataFrame()
                            long_losses = long_t[long_t['pnl_pct'] <= 0] if len(long_t) > 0 else pd.DataFrame()
                            short_wins = short_t[short_t['pnl_pct'] > 0] if len(short_t) > 0 else pd.DataFrame()
                            short_losses = short_t[short_t['pnl_pct'] <= 0] if len(short_t) > 0 else pd.DataFrame()

                            long_win_pnl = long_wins['pnl_pct'].sum() if len(long_wins) > 0 else 0
                            long_loss_pnl = abs(long_losses['pnl_pct'].sum()) if len(long_losses) > 0 else 0
                            short_win_pnl = short_wins['pnl_pct'].sum() if len(short_wins) > 0 else 0
                            short_loss_pnl = abs(short_losses['pnl_pct'].sum()) if len(short_losses) > 0 else 0

                            symbol_dir_stats.append({
                                'symbol': symbol,
                                'long_trades': len(long_t),
                                'long_win_rate': safe_pct(len(long_wins) / len(long_t)) if len(long_t) > 0 else 0,
                                'long_pnl': safe_pct(long_t['pnl_pct'].sum()) if len(long_t) > 0 else 0,
                                'long_avg_pnl': safe_pct(long_t['pnl_pct'].mean()) if len(long_t) > 0 else 0,
                                'long_profit_factor': round(long_win_pnl / long_loss_pnl, 2) if long_loss_pnl > 0 else 0,
                                'short_trades': len(short_t),
                                'short_win_rate': safe_pct(len(short_wins) / len(short_t)) if len(short_t) > 0 else 0,
                                'short_pnl': safe_pct(short_t['pnl_pct'].sum()) if len(short_t) > 0 else 0,
                                'short_avg_pnl': safe_pct(short_t['pnl_pct'].mean()) if len(short_t) > 0 else 0,
                                'short_profit_factor': round(short_win_pnl / short_loss_pnl, 2) if short_loss_pnl > 0 else 0
                            })
                        deep_analysis['by_symbol_direction'] = symbol_dir_stats
                    except Exception as e:
                        logger.warning(f"Failed per-symbol direction analysis: {e}")

                # --- 0c. Per-Symbol Market Regime Analysis ---
                if 'dataset' in trades_df.columns and 'market_regime' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        if '_sym' not in trades_df.columns:
                            trades_df['_sym'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                        symbol_regime_stats = []
                        for symbol in sorted(trades_df['_sym'].dropna().unique()):
                            sym_trades = trades_df[trades_df['_sym'] == symbol]
                            regimes = {}
                            for regime in sym_trades['market_regime'].dropna().unique():
                                r_trades = sym_trades[sym_trades['market_regime'] == regime]
                                if len(r_trades) > 0:
                                    wins = r_trades[r_trades['pnl_pct'] > 0]
                                    regimes[str(regime)] = {
                                        'trades': len(r_trades),
                                        'win_rate': safe_pct(len(wins) / len(r_trades)),
                                        'total_pnl': safe_pct(r_trades['pnl_pct'].sum()),
                                        'avg_pnl': safe_pct(r_trades['pnl_pct'].mean())
                                    }
                            symbol_regime_stats.append({'symbol': symbol, 'regimes': regimes})
                        deep_analysis['by_symbol_regime'] = symbol_regime_stats
                    except Exception as e:
                        logger.warning(f"Failed per-symbol regime analysis: {e}")

                # --- 0d. Per-Symbol Volatility Analysis ---
                if 'dataset' in trades_df.columns and 'volatility' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        if '_sym' not in trades_df.columns:
                            trades_df['_sym'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                        symbol_vol_stats = []
                        for symbol in sorted(trades_df['_sym'].dropna().unique()):
                            sym_trades = trades_df[trades_df['_sym'] == symbol]
                            vol_median = sym_trades['volatility'].median()
                            low_vol = sym_trades[sym_trades['volatility'] <= vol_median]
                            high_vol = sym_trades[sym_trades['volatility'] > vol_median]
                            low_wins = low_vol[low_vol['pnl_pct'] > 0] if len(low_vol) > 0 else pd.DataFrame()
                            high_wins = high_vol[high_vol['pnl_pct'] > 0] if len(high_vol) > 0 else pd.DataFrame()
                            symbol_vol_stats.append({
                                'symbol': symbol,
                                'low_trades': len(low_vol),
                                'low_win_rate': safe_pct(len(low_wins) / len(low_vol)) if len(low_vol) > 0 else 0,
                                'low_pnl': safe_pct(low_vol['pnl_pct'].sum()) if len(low_vol) > 0 else 0,
                                'high_trades': len(high_vol),
                                'high_win_rate': safe_pct(len(high_wins) / len(high_vol)) if len(high_vol) > 0 else 0,
                                'high_pnl': safe_pct(high_vol['pnl_pct'].sum()) if len(high_vol) > 0 else 0
                            })
                        deep_analysis['by_symbol_volatility'] = symbol_vol_stats
                    except Exception as e:
                        logger.warning(f"Failed per-symbol volatility analysis: {e}")

                # --- 0e. Per-Symbol Signal Strength Analysis ---
                if 'dataset' in trades_df.columns and 'combined_strength' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        if '_sym' not in trades_df.columns:
                            trades_df['_sym'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                        symbol_signal_stats = []
                        for symbol in sorted(trades_df['_sym'].dropna().unique()):
                            sym_trades = trades_df[trades_df['_sym'] == symbol]
                            sig_median = sym_trades['combined_strength'].median()
                            low_sig = sym_trades[sym_trades['combined_strength'] <= sig_median]
                            high_sig = sym_trades[sym_trades['combined_strength'] > sig_median]
                            low_wins = low_sig[low_sig['pnl_pct'] > 0] if len(low_sig) > 0 else pd.DataFrame()
                            high_wins = high_sig[high_sig['pnl_pct'] > 0] if len(high_sig) > 0 else pd.DataFrame()
                            corr_val = sym_trades[['combined_strength', 'pnl_pct']].dropna().corr().iloc[0, 1] if len(sym_trades) > 10 else 0
                            symbol_signal_stats.append({
                                'symbol': symbol,
                                'low_trades': len(low_sig),
                                'low_win_rate': safe_pct(len(low_wins) / len(low_sig)) if len(low_sig) > 0 else 0,
                                'low_pnl': safe_pct(low_sig['pnl_pct'].sum()) if len(low_sig) > 0 else 0,
                                'high_trades': len(high_sig),
                                'high_win_rate': safe_pct(len(high_wins) / len(high_sig)) if len(high_sig) > 0 else 0,
                                'high_pnl': safe_pct(high_sig['pnl_pct'].sum()) if len(high_sig) > 0 else 0,
                                'correlation': round(safe_val(corr_val), 4)
                            })
                        deep_analysis['by_symbol_signal'] = symbol_signal_stats
                    except Exception as e:
                        logger.warning(f"Failed per-symbol signal analysis: {e}")

                # --- 0f. Per-Symbol Confidence Analysis ---
                if 'dataset' in trades_df.columns and 'confidence' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        if '_sym' not in trades_df.columns:
                            trades_df['_sym'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                        symbol_conf_stats = []
                        for symbol in sorted(trades_df['_sym'].dropna().unique()):
                            sym_trades = trades_df[trades_df['_sym'] == symbol]
                            conf_median = sym_trades['confidence'].median()
                            low_conf = sym_trades[sym_trades['confidence'] <= conf_median]
                            high_conf = sym_trades[sym_trades['confidence'] > conf_median]
                            low_wins = low_conf[low_conf['pnl_pct'] > 0] if len(low_conf) > 0 else pd.DataFrame()
                            high_wins = high_conf[high_conf['pnl_pct'] > 0] if len(high_conf) > 0 else pd.DataFrame()
                            corr_val = sym_trades[['confidence', 'pnl_pct']].dropna().corr().iloc[0, 1] if len(sym_trades) > 10 else 0
                            symbol_conf_stats.append({
                                'symbol': symbol,
                                'low_trades': len(low_conf),
                                'low_win_rate': safe_pct(len(low_wins) / len(low_conf)) if len(low_conf) > 0 else 0,
                                'low_pnl': safe_pct(low_conf['pnl_pct'].sum()) if len(low_conf) > 0 else 0,
                                'high_trades': len(high_conf),
                                'high_win_rate': safe_pct(len(high_wins) / len(high_conf)) if len(high_conf) > 0 else 0,
                                'high_pnl': safe_pct(high_conf['pnl_pct'].sum()) if len(high_conf) > 0 else 0,
                                'correlation': round(safe_val(corr_val), 4)
                            })
                        deep_analysis['by_symbol_confidence'] = symbol_conf_stats
                    except Exception as e:
                        logger.warning(f"Failed per-symbol confidence analysis: {e}")

                # --- 1. Hour of Day Analysis ---
                if 'timestamp' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        trades_df['_hour'] = pd.to_datetime(trades_df['timestamp'], errors='coerce').dt.hour
                        hour_stats = []
                        for hour in range(24):
                            hour_trades = trades_df[trades_df['_hour'] == hour]
                            if len(hour_trades) > 0:
                                hour_stats.append({
                                    'hour': hour,
                                    'trades': len(hour_trades),
                                    'total_pnl': safe_pct(hour_trades['pnl_pct'].sum()),
                                    'avg_pnl': safe_pct(hour_trades['pnl_pct'].mean()),
                                    'win_rate': safe_pct(len(hour_trades[hour_trades['pnl_pct'] > 0]) / len(hour_trades))
                                })
                        # Sort by total_pnl descending
                        hour_stats.sort(key=lambda x: x['total_pnl'], reverse=True)
                        deep_analysis['by_hour'] = hour_stats

                        if hour_stats:
                            deep_analysis['best_hour'] = hour_stats[0]
                            deep_analysis['worst_hour'] = hour_stats[-1]
                            # Count profitable hours
                            profitable_hours = len([h for h in hour_stats if h['total_pnl'] > 0])
                            deep_analysis['profitable_hours'] = profitable_hours
                            deep_analysis['losing_hours'] = len(hour_stats) - profitable_hours
                    except Exception as e:
                        logger.warning(f"Failed hour analysis: {e}")

                # --- 2. Day of Week Analysis ---
                if 'timestamp' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        trades_df['_dow'] = pd.to_datetime(trades_df['timestamp'], errors='coerce').dt.dayofweek
                        day_names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
                        dow_stats = []
                        for dow in range(7):
                            dow_trades = trades_df[trades_df['_dow'] == dow]
                            if len(dow_trades) > 0:
                                dow_stats.append({
                                    'day': day_names[dow],
                                    'day_num': dow,
                                    'trades': len(dow_trades),
                                    'total_pnl': safe_pct(dow_trades['pnl_pct'].sum()),
                                    'avg_pnl': safe_pct(dow_trades['pnl_pct'].mean()),
                                    'win_rate': safe_pct(len(dow_trades[dow_trades['pnl_pct'] > 0]) / len(dow_trades))
                                })
                        dow_stats.sort(key=lambda x: x['total_pnl'], reverse=True)
                        deep_analysis['by_day_of_week'] = dow_stats

                        if dow_stats:
                            deep_analysis['best_day'] = dow_stats[0]
                            deep_analysis['worst_day'] = dow_stats[-1]
                    except Exception as e:
                        logger.warning(f"Failed day of week analysis: {e}")

                # --- 2b. Day x Hour Heatmap ---
                if '_hour' in trades_df.columns and '_dow' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        day_names = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
                        day_hour_data = []
                        for dow in range(7):
                            for hour in range(24):
                                cell_trades = trades_df[(trades_df['_dow'] == dow) & (trades_df['_hour'] == hour)]
                                if len(cell_trades) > 0:
                                    day_hour_data.append({
                                        'day': dow,
                                        'hour': hour,
                                        'trades': len(cell_trades),
                                        'avg_pnl': safe_pct(cell_trades['pnl_pct'].mean()),
                                        'total_pnl': safe_pct(cell_trades['pnl_pct'].sum()),
                                        'win_rate': safe_pct(len(cell_trades[cell_trades['pnl_pct'] > 0]) / len(cell_trades))
                                    })
                        deep_analysis['by_day_hour'] = day_hour_data
                        deep_analysis['day_hour_labels'] = day_names
                    except Exception as e:
                        logger.warning(f"Failed day×hour analysis: {e}")

                # --- 2c. Per-Symbol Time Analysis ---
                if 'dataset' in trades_df.columns and '_hour' in trades_df.columns and '_dow' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        trades_df['_symbol'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                        symbol_time_data = {}
                        day_names_short = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
                        day_names_full = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']

                        for symbol in sorted(trades_df['_symbol'].dropna().unique()):
                            sym_trades = trades_df[trades_df['_symbol'] == symbol]
                            if len(sym_trades) < 5:
                                continue

                            sym_data = {}

                            # Per-symbol hour stats
                            sym_hour_stats = []
                            for hour in range(24):
                                ht = sym_trades[sym_trades['_hour'] == hour]
                                if len(ht) > 0:
                                    sym_hour_stats.append({
                                        'hour': hour,
                                        'trades': len(ht),
                                        'total_pnl': safe_pct(ht['pnl_pct'].sum()),
                                        'avg_pnl': safe_pct(ht['pnl_pct'].mean()),
                                        'win_rate': safe_pct(len(ht[ht['pnl_pct'] > 0]) / len(ht))
                                    })
                            sym_hour_stats.sort(key=lambda x: x['total_pnl'], reverse=True)
                            sym_data['by_hour'] = sym_hour_stats
                            if sym_hour_stats:
                                sym_data['best_hour'] = sym_hour_stats[0]
                                sym_data['worst_hour'] = sym_hour_stats[-1]
                                profitable_h = len([h for h in sym_hour_stats if h['total_pnl'] > 0])
                                sym_data['profitable_hours'] = profitable_h
                                sym_data['losing_hours'] = len(sym_hour_stats) - profitable_h

                            # Per-symbol day-of-week stats
                            sym_dow_stats = []
                            for dow in range(7):
                                dt = sym_trades[sym_trades['_dow'] == dow]
                                if len(dt) > 0:
                                    sym_dow_stats.append({
                                        'day': day_names_full[dow],
                                        'day_num': dow,
                                        'trades': len(dt),
                                        'total_pnl': safe_pct(dt['pnl_pct'].sum()),
                                        'avg_pnl': safe_pct(dt['pnl_pct'].mean()),
                                        'win_rate': safe_pct(len(dt[dt['pnl_pct'] > 0]) / len(dt))
                                    })
                            sym_dow_stats.sort(key=lambda x: x['total_pnl'], reverse=True)
                            sym_data['by_day_of_week'] = sym_dow_stats
                            if sym_dow_stats:
                                sym_data['best_day'] = sym_dow_stats[0]
                                sym_data['worst_day'] = sym_dow_stats[-1]

                            # Per-symbol day x hour heatmap
                            sym_dh = []
                            for dow in range(7):
                                for hour in range(24):
                                    ct = sym_trades[(sym_trades['_dow'] == dow) & (sym_trades['_hour'] == hour)]
                                    if len(ct) > 0:
                                        sym_dh.append({
                                            'day': dow, 'hour': hour, 'trades': len(ct),
                                            'avg_pnl': safe_pct(ct['pnl_pct'].mean()),
                                            'total_pnl': safe_pct(ct['pnl_pct'].sum()),
                                            'win_rate': safe_pct(len(ct[ct['pnl_pct'] > 0]) / len(ct))
                                        })
                            sym_data['by_day_hour'] = sym_dh

                            symbol_time_data[symbol] = sym_data

                        if symbol_time_data:
                            deep_analysis['by_symbol_time'] = symbol_time_data
                            deep_analysis['day_hour_labels'] = day_names_short
                    except Exception as e:
                        logger.warning(f"Failed per-symbol time analysis: {e}")

                # --- 3. Market Regime Analysis ---
                if 'market_regime' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        regime_stats = []
                        for regime in trades_df['market_regime'].dropna().unique():
                            regime_trades = trades_df[trades_df['market_regime'] == regime]
                            if len(regime_trades) > 0:
                                regime_stats.append({
                                    'regime': str(regime),
                                    'trades': len(regime_trades),
                                    'total_pnl': safe_pct(regime_trades['pnl_pct'].sum()),
                                    'avg_pnl': safe_pct(regime_trades['pnl_pct'].mean()),
                                    'win_rate': safe_pct(len(regime_trades[regime_trades['pnl_pct'] > 0]) / len(regime_trades))
                                })
                        regime_stats.sort(key=lambda x: x['total_pnl'], reverse=True)
                        deep_analysis['by_market_regime'] = regime_stats

                        if regime_stats:
                            deep_analysis['best_regime'] = regime_stats[0]
                            deep_analysis['worst_regime'] = regime_stats[-1]
                    except Exception as e:
                        logger.warning(f"Failed market regime analysis: {e}")

                # --- 4. Signal Strength Quartile Analysis ---
                if 'combined_strength' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        # Use quartiles for signal strength
                        trades_df['_strength_q'] = pd.qcut(trades_df['combined_strength'], q=4, labels=['Q1 (Low)', 'Q2', 'Q3', 'Q4 (High)'], duplicates='drop')
                        strength_stats = []
                        for q in trades_df['_strength_q'].dropna().unique():
                            q_trades = trades_df[trades_df['_strength_q'] == q]
                            if len(q_trades) > 0:
                                strength_stats.append({
                                    'quartile': str(q),
                                    'trades': len(q_trades),
                                    'total_pnl': safe_pct(q_trades['pnl_pct'].sum()),
                                    'avg_pnl': safe_pct(q_trades['pnl_pct'].mean()),
                                    'win_rate': safe_pct(len(q_trades[q_trades['pnl_pct'] > 0]) / len(q_trades))
                                })
                        deep_analysis['by_signal_strength'] = strength_stats

                        # Calculate correlation
                        corr = trades_df[['combined_strength', 'pnl_pct']].corr().iloc[0, 1]
                        deep_analysis['signal_pnl_correlation'] = round(safe_val(corr), 4)
                    except Exception as e:
                        logger.warning(f"Failed signal strength analysis: {e}")

                # --- 5. Confidence Quartile Analysis ---
                if 'confidence' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        trades_df['_conf_q'] = pd.qcut(trades_df['confidence'], q=4, labels=['Q1 (Low)', 'Q2', 'Q3', 'Q4 (High)'], duplicates='drop')
                        conf_stats = []
                        for q in trades_df['_conf_q'].dropna().unique():
                            q_trades = trades_df[trades_df['_conf_q'] == q]
                            if len(q_trades) > 0:
                                conf_stats.append({
                                    'quartile': str(q),
                                    'trades': len(q_trades),
                                    'total_pnl': safe_pct(q_trades['pnl_pct'].sum()),
                                    'avg_pnl': safe_pct(q_trades['pnl_pct'].mean()),
                                    'win_rate': safe_pct(len(q_trades[q_trades['pnl_pct'] > 0]) / len(q_trades))
                                })
                        deep_analysis['by_confidence'] = conf_stats

                        # Calculate correlation
                        corr = trades_df[['confidence', 'pnl_pct']].corr().iloc[0, 1]
                        deep_analysis['confidence_pnl_correlation'] = round(safe_val(corr), 4)
                    except Exception as e:
                        logger.warning(f"Failed confidence analysis: {e}")

                # --- 6. Hold Duration Analysis (by bins) ---
                if 'hold_duration_seconds' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        # Define duration bins
                        duration_bins = [
                            (0, 60, '<1 min'),
                            (60, 180, '1-3 min'),
                            (180, 300, '3-5 min'),
                            (300, 600, '5-10 min'),
                            (600, float('inf'), '>10 min')
                        ]
                        duration_stats = []
                        for min_sec, max_sec, label in duration_bins:
                            bin_trades = trades_df[(trades_df['hold_duration_seconds'] >= min_sec) &
                                                   (trades_df['hold_duration_seconds'] < max_sec)]
                            if len(bin_trades) > 0:
                                duration_stats.append({
                                    'bin': label,
                                    'trades': len(bin_trades),
                                    'total_pnl': safe_pct(bin_trades['pnl_pct'].sum()),
                                    'avg_pnl': safe_pct(bin_trades['pnl_pct'].mean()),
                                    'win_rate': safe_pct(len(bin_trades[bin_trades['pnl_pct'] > 0]) / len(bin_trades))
                                })
                        deep_analysis['by_hold_duration'] = duration_stats

                        # Calculate correlation
                        corr = trades_df[['hold_duration_seconds', 'pnl_pct']].corr().iloc[0, 1]
                        deep_analysis['duration_pnl_correlation'] = round(safe_val(corr), 4)
                    except Exception as e:
                        logger.warning(f"Failed hold duration analysis: {e}")

                # --- 7. Volatility Analysis ---
                if 'volatility' in trades_df.columns and 'pnl_pct' in trades_df.columns:
                    try:
                        vol_median = trades_df['volatility'].median()
                        low_vol = trades_df[trades_df['volatility'] <= vol_median]
                        high_vol = trades_df[trades_df['volatility'] > vol_median]

                        deep_analysis['by_volatility'] = {
                            'low': {
                                'label': f'Low (≤{vol_median:.4f})',
                                'trades': len(low_vol),
                                'total_pnl': safe_pct(low_vol['pnl_pct'].sum()),
                                'avg_pnl': safe_pct(low_vol['pnl_pct'].mean()),
                                'win_rate': safe_pct(len(low_vol[low_vol['pnl_pct'] > 0]) / len(low_vol)) if len(low_vol) > 0 else 0
                            },
                            'high': {
                                'label': f'High (>{vol_median:.4f})',
                                'trades': len(high_vol),
                                'total_pnl': safe_pct(high_vol['pnl_pct'].sum()),
                                'avg_pnl': safe_pct(high_vol['pnl_pct'].mean()),
                                'win_rate': safe_pct(len(high_vol[high_vol['pnl_pct'] > 0]) / len(high_vol)) if len(high_vol) > 0 else 0
                            }
                        }
                    except Exception as e:
                        logger.warning(f"Failed volatility analysis: {e}")

                # --- 8. Critical Insights Summary ---
                insights = []

                # Check for market regime issue
                if 'by_market_regime' in deep_analysis:
                    for regime in deep_analysis['by_market_regime']:
                        if regime['total_pnl'] < -10:  # Major loss
                            insights.append({
                                'type': 'warning',
                                'category': 'market_regime',
                                'message': f"'{regime['regime']}' regime causes {regime['total_pnl']:.2f}% loss ({regime['trades']} trades)"
                            })

                # Check for hour issues
                if 'worst_hour' in deep_analysis and deep_analysis['worst_hour']['total_pnl'] < -5:
                    h = deep_analysis['worst_hour']
                    insights.append({
                        'type': 'warning',
                        'category': 'time',
                        'message': f"Hour {h['hour']:02d}:00 UTC is highly unprofitable ({h['total_pnl']:.2f}%)"
                    })

                # Check for duration issues
                if 'by_hold_duration' in deep_analysis:
                    for dur in deep_analysis['by_hold_duration']:
                        if dur['bin'] == '<1 min' and dur['total_pnl'] < -20:
                            insights.append({
                                'type': 'critical',
                                'category': 'duration',
                                'message': f"Very short trades (<1 min) lose {dur['total_pnl']:.2f}% - consider increasing min hold time"
                            })

                # Check for signal paradox
                if 'signal_pnl_correlation' in deep_analysis and deep_analysis['signal_pnl_correlation'] < -0.001:
                    insights.append({
                        'type': 'critical',
                        'category': 'signals',
                        'message': f"Signal strength is INVERSELY correlated with PnL (r={deep_analysis['signal_pnl_correlation']:.4f}) - signals may need recalibration"
                    })

                if 'confidence_pnl_correlation' in deep_analysis and deep_analysis['confidence_pnl_correlation'] < -0.001:
                    insights.append({
                        'type': 'critical',
                        'category': 'signals',
                        'message': f"Confidence is INVERSELY correlated with PnL (r={deep_analysis['confidence_pnl_correlation']:.4f}) - higher confidence = worse results"
                    })

                # Check for day of week issues
                if 'worst_day' in deep_analysis and deep_analysis['worst_day']['total_pnl'] < -5:
                    d = deep_analysis['worst_day']
                    insights.append({
                        'type': 'warning',
                        'category': 'time',
                        'message': f"{d['day']} is highly unprofitable ({d['total_pnl']:.2f}%) - consider avoiding"
                    })

                deep_analysis['insights'] = insights

                # Add to aggregate_analysis
                result["aggregate_analysis"]["deep_analysis"] = deep_analysis

        except Exception as e:
            logger.warning(f"Failed to read/analyze trades file: {e}")
            traceback.print_exc()

    # ========================================
    # SAVE PRE-COMPUTED ANALYSIS CACHE
    # Saves as both .json and pre-compressed .json.gz
    # The .json.gz is served directly as raw bytes (fastest path)
    # ========================================
    if is_aggregate and result.get("total_trades_in_file", 0) > 0:
        try:
            import gzip as _gzip

            timestamp_part = file_id.replace('backtest_metrics_', '')
            cache_file = results_dir / f"backtest_analysis_{timestamp_part}.json"
            cache_gz_file = results_dir / f"backtest_analysis_{timestamp_part}.json.gz"

            # Build the complete response structure that the frontend expects
            # EXCLUDES trades array — those are lazy-loaded via /api/results/trades/
            cache_response = {
                "id": result_id,
                "metrics": result.get("metrics", []),
                "trades": [],
                "summary": result.get("summary", {}),
                "analysis": result.get("analysis", {}),
                "aggregate_analysis": result.get("aggregate_analysis", {}),
                "total_trades_in_file": result.get("total_trades_in_file", 0),
                "is_aggregate": True,
                "dataset_filter": None,
                "strategy_parameters": result.get("strategy_parameters", {}),
                "equity_curve": result.get("equity_curve", []),
                "equity_curve_by_symbol": result.get("equity_curve_by_symbol", {}),
                "has_baseline": result.get("has_baseline", False),
                "pre_computed": True,
                "trades_endpoint": f"/api/results/trades/{result_id}"
            }

            # Serialize to compact JSON
            json_bytes = json.dumps(cache_response, separators=(',', ':')).encode('utf-8')

            # Save uncompressed JSON (fallback)
            with open(cache_file, 'wb') as f:
                f.write(json_bytes)

            # Save pre-compressed .json.gz (primary — served directly as raw bytes)
            with open(cache_gz_file, 'wb') as f:
                f.write(_gzip.compress(json_bytes, compresslevel=6))

            gz_size = cache_gz_file.stat().st_size / (1024 * 1024)
            json_size = cache_file.stat().st_size / (1024 * 1024)
            logger.info(f"Saved analysis cache: {json_size:.1f} MB JSON, {gz_size:.2f} MB gzipped")
        except Exception as e:
            logger.warning(f"Failed to save analysis cache: {e}")

    return result


@router.get("/api/results/trades/{result_id:path}")
async def get_result_trades(result_id: str):
    """Get trades for a result (lazy-loaded separately from analysis)."""
    results_dir = Path(__file__).parent.parent.parent / "results"

    if '..' in result_id:
        raise HTTPException(status_code=400, detail="Invalid result ID")

    dataset_filter = None
    if '::' in result_id:
        parts = result_id.split('::', 1)
        file_id = parts[0]
        dataset_filter = parts[1]
    else:
        file_id = result_id

    trades_filename = file_id.replace('backtest_metrics_', 'backtest_trades_') + ".csv"
    trades_file = results_dir / trades_filename

    if not trades_file.exists():
        return {"trades": [], "total": 0}

    try:
        trades_df = pd.read_csv(trades_file)

        if dataset_filter and 'dataset' in trades_df.columns:
            trades_df = trades_df[trades_df['dataset'] == dataset_filter]

        display_cols = ['trade_number', 'timestamp', 'side', 'entry_price', 'exit_price',
                       'exit_reason', 'pnl_pct', 'hold_duration_seconds', 'dataset']
        available_cols = [c for c in display_cols if c in trades_df.columns]
        df_display = trades_df[available_cols].copy()
        df_display = df_display.replace([np.inf, -np.inf], np.nan).fillna('')

        return {"trades": df_display.to_dict(orient='records'), "total": len(df_display)}
    except Exception as e:
        logger.warning(f"Failed to load trades: {e}")
        return {"trades": [], "total": 0, "error": str(e)}


@router.get("/api/results/files")
async def list_result_files():
    """List available result files."""
    results_dir = Path(__file__).parent.parent.parent / "results"

    if not results_dir.exists():
        return {"trades": [], "metrics": []}

    trades_files = sorted(results_dir.glob("backtest_trades_*.csv"), reverse=True)
    metrics_files = sorted(results_dir.glob("backtest_metrics_*.csv"), reverse=True)

    return {
        "trades": [{"name": f.name, "size": f"{f.stat().st_size / 1024:.1f} KB"} for f in trades_files[:20]],
        "metrics": [{"name": f.name, "size": f"{f.stat().st_size / 1024:.1f} KB"} for f in metrics_files[:20]]
    }


@router.delete("/api/results/cache/{result_id:path}")
async def clear_result_cache(result_id: str):
    """Delete the pre-computed analysis cache for a result so it recalculates on next view."""
    results_dir = Path(__file__).parent.parent.parent / "results"

    if '..' in result_id:
        raise HTTPException(status_code=400, detail="Invalid result ID")

    file_id = result_id.split('::')[0] if '::' in result_id else result_id
    timestamp_part = file_id.replace('backtest_metrics_', '')

    deleted = []
    for ext in ['.json', '.json.gz']:
        cache_file = results_dir / f"backtest_analysis_{timestamp_part}{ext}"
        if cache_file.exists():
            cache_file.unlink()
            deleted.append(cache_file.name)

    if deleted:
        logger.info(f"Deleted analysis cache: {', '.join(deleted)}")
        return {"status": "deleted", "files": deleted}
    else:
        return {"status": "not_found", "message": "No cache file exists for this result"}


# ========================
# Metrics & Dashboard
# ========================

# Pre-gzipped response-bytes cache for /api/metrics/dashboard.
# Entry is (timestamp, gzip_bytes); served directly on a hit so JSON
# serialization and GZipMiddleware recompression no longer run on the event
# loop per request. Dashboard payload is synthetic random data, so a short
# stale TTL is functionally harmless.
_DASHBOARD_CACHE_TTL = 300  # seconds
_dashboard_response_cache: "tuple[float, bytes] | None" = None


def _gzip_json_response(payload: bytes) -> Response:
    """Build a Response from pre-gzipped JSON bytes, bypassing GZipMiddleware."""
    return Response(
        content=payload,
        media_type="application/json",
        headers={
            "Content-Encoding": "gzip",
            "Vary": "Accept-Encoding",
        },
    )


@router.get("/api/metrics/dashboard")
async def get_dashboard_metrics():
    """Get dashboard metrics."""
    global _dashboard_response_cache

    # Serve pre-gzipped bytes on a fresh cache hit (sub-ms, no event-loop
    # serialize/gzip work).
    cached = _dashboard_response_cache
    if cached is not None and (time.monotonic() - cached[0]) < _DASHBOARD_CACHE_TTL:
        return _gzip_json_response(cached[1])

    # Aggregate metrics from all results
    total_pnl = sum(r.get("metrics", {}).get("total_pnl", 0) for r in results.values())
    total_trades = sum(r.get("metrics", {}).get("total_trades", 0) for r in results.values())

    # Generate recent trades
    recent_trades = []
    for i in range(20):
        pnl = (random.random() - 0.45) * 150
        recent_trades.append({
            "time": datetime.now().isoformat(),
            "symbol": random.choice(["BTCUSDT", "ETHUSDT"]),
            "side": random.choice(["LONG", "SHORT"]),
            "entry": f"{40000 + random.random() * 5000:.2f}",
            "exit": f"{40000 + random.random() * 5000:.2f}",
            "pnl": f"{pnl:.2f}",
            "duration": f"{random.randint(1, 60)}m",
        })

    # Generate equity curve
    equity_curve = []
    value = 10000
    for i in range(100):
        value += (random.random() - 0.45) * 100
        equity_curve.append({
            "time": int(datetime.now().timestamp() * 1000) - (100 - i) * 3600000,
            "value": value
        })

    payload = {
        "total_pnl": total_pnl or random.uniform(5000, 15000),
        "total_pnl_pct": 5.2,
        "win_rate": 58.4,
        "sharpe_ratio": 1.85,
        "max_drawdown": -8.3,
        "total_trades": total_trades or 2943,
        "recent_trades": recent_trades,
        "equity_curve": equity_curve,
    }

    # Serialize + gzip once, cache the bytes, and return them directly so
    # subsequent requests skip both JSON serialization and GZipMiddleware.
    gzip_bytes = gzip.compress(json.dumps(payload).encode("utf-8"), 6)
    _dashboard_response_cache = (time.monotonic(), gzip_bytes)
    return _gzip_json_response(gzip_bytes)


@router.get("/api/trades")
async def get_trade_history(limit: int = 100, offset: int = 0):
    """Get trade history."""
    all_trades = []
    for result in results.values():
        all_trades.extend(result.get("trades", []))

    return all_trades[offset:offset + limit]
