#!/usr/bin/env python3
"""
Parameter Optimization Runner

Runs optimization across multiple datasets using the quick parameter space.
Uses Optuna TPE (Bayesian) for efficient multi-dimensional search.
Memory-efficient: loads datasets one at a time per trial.
"""

import sys
import os
import gc
import json
import time
import glob
import logging
import re
import numpy as np
from pathlib import Path
from datetime import datetime
from copy import deepcopy

# Add project root to path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))
os.chdir(project_root)

from config.backtest_config_manager import load_config
from src.optimization.backtest_adapter import create_strategy_with_params
from src.optimization.objective_functions import SharpeRatioObjective
from src.optimization.parameter_space import get_quick_parameter_space
from scripts.backtest_all_detailed import run_backtest, load_backtest_data, calculate_strategy_metrics

logging.basicConfig(level=logging.WARNING)
logger = logging.getLogger(__name__)


def select_optimization_datasets(data_dir: str, min_hours: float = 18.0, max_hours: float = 73.0):
    """Select datasets for optimization."""
    files = sorted(glob.glob(os.path.join(data_dir, "*.h5")))
    selected = []
    for f in files:
        match = re.search(r'(\d+\.?\d*)h', os.path.basename(f))
        if match:
            hours = float(match.group(1))
            if min_hours <= hours <= max_hours:
                selected.append(f)
    return selected


def select_one_per_symbol(datasets: list, target_hours: float = 32.0):
    """Select one dataset per symbol, closest to target duration."""
    by_symbol = {}
    for ds in datasets:
        name = os.path.basename(ds)
        sym = name.split('_')[0]
        match = re.search(r'(\d+\.?\d*)h', name)
        hours = float(match.group(1)) if match else 0
        if sym not in by_symbol or abs(hours - target_hours) < abs(by_symbol[sym][1] - target_hours):
            by_symbol[sym] = (ds, hours)
    return [v[0] for v in sorted(by_symbol.values(), key=lambda x: x[0])]


def select_stratified_per_symbol(datasets: list):
    """Select one dataset per symbol per duration bucket (short/medium/long).

    This ensures optimization finds parameters that generalize across
    different time horizons, not just one duration range.

    Buckets:
      - short:  < 8h
      - medium: 8h - 20h
      - long:   > 20h
    """
    BUCKETS = [
        ("short", 0, 8),
        ("medium", 8, 20),
        ("long", 20, float("inf")),
    ]

    # Group datasets by (symbol, bucket)
    by_sym_bucket = {}
    for ds in datasets:
        name = os.path.basename(ds)
        sym = name.split('_')[0]
        match = re.search(r'(\d+\.?\d*)h', name)
        if not match:
            continue
        hours = float(match.group(1))
        for bucket_name, lo, hi in BUCKETS:
            if lo <= hours < hi:
                key = (sym, bucket_name)
                # Pick the dataset closest to the bucket midpoint
                mid = (lo + min(hi, 120)) / 2
                if key not in by_sym_bucket or abs(hours - mid) < abs(by_sym_bucket[key][1] - mid):
                    by_sym_bucket[key] = (ds, hours)
                break

    selected = [v[0] for v in sorted(by_sym_bucket.values(), key=lambda x: x[0])]
    return selected


class LRUDatasetCache:
    """Memory-aware LRU cache for loaded datasets.

    Keeps the most recently used datasets in memory and evicts the oldest
    when the cache exceeds ``max_memory_gb``.  This prevents OOM when
    optimizing across all 231 datasets.
    """

    def __init__(self, max_memory_gb: float = 20.0):
        self._cache: dict[str, dict] = {}
        self._access_order: list[str] = []  # Most recent at the end
        self._max_bytes = int(max_memory_gb * 1024**3)

    def _estimate_size(self, data: dict) -> int:
        """Rough byte estimate for a loaded dataset dict."""
        total = 0
        for v in data.values():
            if hasattr(v, 'memory_usage'):
                # pandas DataFrame / Series
                total += int(v.memory_usage(deep=True).sum() if hasattr(v.memory_usage(deep=True), 'sum') else v.memory_usage(deep=True))
            elif hasattr(v, 'nbytes'):
                total += v.nbytes
        return max(total, 1)

    def _current_size(self) -> int:
        return sum(self._estimate_size(v) for v in self._cache.values())

    def get(self, key: str):
        if key in self._cache:
            # Move to end (most recent)
            self._access_order.remove(key)
            self._access_order.append(key)
            return self._cache[key]
        return None

    def put(self, key: str, data: dict) -> None:
        if key in self._cache:
            self._access_order.remove(key)
            self._access_order.append(key)
            return

        self._cache[key] = data
        self._access_order.append(key)

        # Evict oldest entries until under memory limit
        while self._current_size() > self._max_bytes and len(self._access_order) > 1:
            oldest = self._access_order.pop(0)
            del self._cache[oldest]
            gc.collect()

    def __contains__(self, key: str) -> bool:
        return key in self._cache


def evaluate_params_on_datasets(params: dict, dataset_files: list, config, preloaded_cache):
    """Evaluate parameters across datasets. Loads data lazily with LRU eviction."""
    objective_fn = SharpeRatioObjective(min_trades=10)
    scores = []
    total_trades = 0
    total_pnl = 0.0

    for ds_file in dataset_files:
        try:
            # Lazy load with LRU cache
            preloaded = preloaded_cache.get(ds_file)
            if preloaded is None:
                preloaded = load_backtest_data(ds_file)
                preloaded_cache.put(ds_file, preloaded)

            strategy = create_strategy_with_params(config, params)

            backtest_kwargs = {
                'confidence_threshold': config.signal_generation.confidence_threshold,
                'use_latency_simulation': False,
                'preloaded_data': preloaded,
            }

            # Suppress output
            import io
            old_stdout = sys.stdout
            sys.stdout = io.StringIO()
            try:
                detailed_trades, metrics, _ = run_backtest(ds_file, strategy, **backtest_kwargs)
            finally:
                sys.stdout = old_stdout

            score = objective_fn.calculate(
                type('R', (), {'metrics': metrics, 'get_metric': lambda self, k, d=0.0: self.metrics.get(k, d)})()
            )
            scores.append(score)
            total_trades += metrics.get('total_trades', 0)
            total_pnl += metrics.get('total_pnl_pct', 0.0)
        except Exception as e:
            scores.append(-1e6)

    avg_score = np.mean(scores) if scores else -1e6
    return avg_score, total_trades, total_pnl, scores


def run_optimization(
    datasets: list,
    n_trials: int = 80,
    output_dir: str = "results/optimization",
):
    """Run Optuna optimization across datasets."""
    try:
        import optuna
        optuna.logging.set_verbosity(optuna.logging.WARNING)
    except ImportError:
        print("ERROR: optuna not installed. Run: pip install optuna")
        return None

    config = load_config()
    param_space = get_quick_parameter_space()
    dataset_names = [os.path.basename(ds) for ds in datasets]

    print(f"\n{'='*70}")
    print(f"PARAMETER OPTIMIZATION")
    print(f"{'='*70}")
    print(f"Datasets: {len(datasets)}")
    for name in dataset_names:
        sym = name.split('_')[0].upper()
        match = re.search(r'(\d+\.?\d*)h', name)
        hours = match.group(1) if match else '?'
        print(f"  - {sym:12s} {hours}h  ({name})")
    print(f"Trials: {n_trials}")
    print(f"Parameters: {', '.join(param_space.get_names())}")
    print(f"{'='*70}\n")

    # LRU cache: keeps datasets in memory up to 20 GB, evicts oldest when full.
    # With 231 datasets this avoids OOM while still caching for reuse across trials.
    preloaded_cache = LRUDatasetCache(max_memory_gb=20.0)
    print(f"  Dataset cache initialized (LRU, max 20 GB)\n")

    def optuna_objective(trial):
        params = {}
        for p in param_space.parameters:
            if p.param_type.value == "continuous":
                params[p.name] = trial.suggest_float(p.name, p.min_value, p.max_value)
            elif p.param_type.value == "discrete":
                params[p.name] = trial.suggest_int(p.name, int(p.min_value), int(p.max_value), step=int(p.step or 1))
            elif p.param_type.value == "categorical":
                params[p.name] = trial.suggest_categorical(p.name, p.choices)
            elif p.param_type.value == "boolean":
                params[p.name] = trial.suggest_categorical(p.name, [True, False])

        avg_score, total_trades, total_pnl, scores = evaluate_params_on_datasets(
            params, datasets, config, preloaded_cache
        )

        trial_num = trial.number + 1
        if trial_num % 5 == 0 or trial_num <= 5:
            print(f"  Trial {trial_num:3d}/{n_trials}: "
                  f"avg_sharpe={avg_score:8.2f}, "
                  f"trades={total_trades:5d}, "
                  f"pnl={total_pnl*100:8.4f}%", flush=True)

        return avg_score

    print(f"Starting Optuna TPE optimization ({n_trials} trials)...\n")
    start_time = time.time()

    study = optuna.create_study(direction="maximize", sampler=optuna.samplers.TPESampler(seed=42))
    study.optimize(optuna_objective, n_trials=n_trials, show_progress_bar=False)

    elapsed = time.time() - start_time
    best = study.best_trial

    print(f"\n{'='*70}")
    print(f"OPTIMIZATION COMPLETE")
    print(f"{'='*70}")
    print(f"Duration: {elapsed:.1f}s ({elapsed/60:.1f}min)")
    print(f"Best trial: #{best.number + 1}")
    print(f"Best avg Sharpe: {best.value:.2f}")
    print(f"\nBest Parameters:")
    for k, v in sorted(best.params.items()):
        if isinstance(v, float):
            print(f"  {k:40s} = {v:.6f}")
        else:
            print(f"  {k:40s} = {v}")

    # Validate best params
    print(f"\n{'='*70}")
    print(f"VALIDATION: Best params on each dataset")
    print(f"{'='*70}")
    _, _, _, _ = evaluate_params_on_datasets({}, datasets, config, preloaded_cache)  # baseline
    avg_score, total_trades, total_pnl, scores = evaluate_params_on_datasets(
        best.params, datasets, config, preloaded_cache
    )
    total_pnl_val = 0.0
    total_trades_val = 0
    wins = 0
    for i, ds in enumerate(datasets):
        strategy = create_strategy_with_params(config, best.params)
        preloaded = preloaded_cache.get(ds)
        if preloaded is None:
            preloaded = load_backtest_data(ds)
            preloaded_cache.put(ds, preloaded)
        import io
        old_stdout = sys.stdout
        sys.stdout = io.StringIO()
        try:
            dt, m, _ = run_backtest(ds, strategy, confidence_threshold=config.signal_generation.confidence_threshold,
                                    use_latency_simulation=False, preloaded_data=preloaded)
        finally:
            sys.stdout = old_stdout
        pnl = m.get('total_pnl_pct', 0.0) * 100
        total_pnl_val += pnl
        total_trades_val += m.get('total_trades', 0)
        if pnl > 0:
            wins += 1
        sym = dataset_names[i].split('_')[0].upper()
        print(f"  {sym:12s} | trades={m.get('total_trades',0):4d} | "
              f"WR={m.get('win_rate',0)*100:5.1f}% | "
              f"PnL={pnl:8.4f}% | "
              f"Sharpe={scores[i]:8.2f} | "
              f"PF={m.get('profit_factor',0):.2f}")

    print(f"\n  Summary: {wins}/{len(datasets)} profitable, "
          f"total PnL={total_pnl_val:.4f}%, total trades={total_trades_val}")

    # Save results
    os.makedirs(output_dir, exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    result_file = os.path.join(output_dir, f"optimization_optuna_{timestamp}.json")

    top_trials = sorted(study.trials, key=lambda t: t.value if t.value is not None else -1e9, reverse=True)[:10]

    result_data = {
        "timestamp": timestamp,
        "n_trials": n_trials,
        "n_datasets": len(datasets),
        "datasets": dataset_names,
        "duration_seconds": elapsed,
        "best_objective_value": best.value,
        "best_parameters": best.params,
        "top_10_trials": [
            {"trial": t.number, "value": t.value, "params": t.params}
            for t in top_trials
        ],
        "parameter_space": {p.name: {"min": p.min_value, "max": p.max_value, "default": p.default}
                           for p in param_space.parameters},
    }

    with open(result_file, 'w') as f:
        json.dump(result_data, f, indent=2, default=str)

    print(f"\n  Results saved to: {result_file}")
    return result_data


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Run parameter optimization")
    parser.add_argument("--trials", "-n", type=int, default=80, help="Number of optimization trials")
    parser.add_argument("--min-hours", type=float, default=24.0, help="Minimum dataset duration (hours)")
    parser.add_argument("--max-hours", type=float, default=35.0, help="Maximum dataset duration (hours)")
    parser.add_argument("--all", action="store_true", help="Use ALL datasets (no duration filtering)")
    parser.add_argument("--one-per-symbol", action="store_true", help="Select one dataset per symbol (closest to midpoint)")
    parser.add_argument("--stratified", action="store_true", help="Select one dataset per symbol per duration bucket (short/medium/long)")
    parser.add_argument("--output-dir", "-o", type=str, default="results/optimization")
    args = parser.parse_args()

    data_dir = "data/backtesting_sets"

    if args.all:
        datasets = sorted(glob.glob(os.path.join(data_dir, "*.h5")))
    else:
        datasets = select_optimization_datasets(data_dir, args.min_hours, args.max_hours)
        if args.stratified and datasets:
            datasets = select_stratified_per_symbol(datasets)
        elif args.one_per_symbol and datasets:
            datasets = select_one_per_symbol(datasets, target_hours=(args.min_hours + args.max_hours) / 2)

    if not datasets:
        print(f"ERROR: No datasets found in {data_dir}")
        sys.exit(1)

    print(f"Found {len(datasets)} datasets")

    run_optimization(
        datasets=datasets,
        n_trials=args.trials,
        output_dir=args.output_dir,
    )
