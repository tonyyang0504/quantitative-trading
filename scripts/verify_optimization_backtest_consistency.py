"""
End-to-end verification: optimization results == direct backtest with same params.

For each of 7 symbols and 2 objectives (sharpe, pnl), runs optimization trials,
extracts the best parameters, re-runs a direct backtest with those exact
parameters, and verifies all key metrics match.

Trial counts are adaptive based on file size: smaller files get more trials
(up to 20), larger files fewer (minimum 5) to keep total runtime reasonable.

Usage:
    python scripts/verify_optimization_backtest_consistency.py          # all 7 symbols
    python scripts/verify_optimization_backtest_consistency.py <file>   # single file
"""

import sys
import io
import os
import time
from pathlib import Path
from copy import deepcopy

project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

from config.backtest_config_manager import load_config
from src.optimization.backtest_adapter import (
    create_strategy_with_params,
    create_backtest_evaluator,
    run_quick_optimization,
    PARAM_TO_CONFIG,
    BACKTEST_KWARGS_PARAMS,
)
from src.backtesting.composite_signal_strategy import CompositeSignalStrategy
from scripts.backtest_all_detailed import run_backtest

# One small (~4h) file per symbol for speed
TEST_FILES = [
    "data/backtesting_sets/btcfdusd_backtest_20251213_0045_20251213_0447_4.0h.h5",
    "data/backtesting_sets/ethfdusd_backtest_20251213_0045_20251213_0447_4.0h.h5",
    "data/backtesting_sets/bnbfdusd_backtest_20251213_0045_20251213_0447_4.0h.h5",
    "data/backtesting_sets/solfdusd_backtest_20251213_0045_20251213_0446_4.0h.h5",
    "data/backtesting_sets/xrpfdusd_backtest_20251213_0045_20251213_0446_4.0h.h5",
    "data/backtesting_sets/dogefdusd_backtest_20251213_0045_20251213_0447_4.0h.h5",
    "data/backtesting_sets/linkfdusd_backtest_20251213_0045_20251213_0446_4.0h.h5",
]

OBJECTIVES = ['sharpe', 'pnl']

COMPARE_KEYS = [
    'total_trades', 'win_rate', 'total_pnl_pct', 'sharpe_ratio',
    'max_drawdown_pct', 'profit_factor', 'avg_pnl_pct',
    'win_count', 'loss_count', 'final_equity',
]


def extract_symbol(filepath: str) -> str:
    """Extract symbol name from filepath like '...btcfdusd_backtest_...'."""
    name = Path(filepath).stem
    return name.split("_backtest_")[0].upper()


def trials_for_file(filepath: str) -> int:
    """Adaptive trial count based on file size.

    Larger files have more orderbook snapshots and take much longer per trial.
    BTC 4MB ≈ 180s/trial, LINK 245K ≈ 1.3s/trial.
    Scale trials to keep per-symbol time ≈ 2-3 min max.
    """
    size_mb = os.path.getsize(filepath) / (1024 * 1024)
    if size_mb >= 3.0:
        return 5
    elif size_mb >= 1.5:
        return 10
    elif size_mb >= 0.5:
        return 15
    else:
        return 20


def verify_single(data_file: str, n_trials: int, objective: str) -> dict:
    """Run optimization + direct backtest comparison for one file/objective combo.

    Returns dict with: file, symbol, objective, n_trades, result, mismatches[], elapsed
    """
    symbol = extract_symbol(data_file)
    result = {
        'file': data_file,
        'symbol': symbol,
        'objective': objective,
        'n_trades': 0,
        'n_trials': n_trials,
        'result': 'UNKNOWN',
        'mismatches': [],
        'elapsed': 0.0,
    }

    config = load_config()
    t0 = time.time()

    # ── Phase 1: Run optimization ──
    print(f"\n{'─'*60}")
    print(f"  {symbol} / {objective} — {n_trials} trials")
    print(f"{'─'*60}")
    print(f"  Phase 1: Running {n_trials}-trial random optimization...")

    opt_result = run_quick_optimization(
        data_file=data_file,
        n_trials=n_trials,
        objective=objective,
        method='random',
        quiet=True,
    )
    best_params = opt_result.best_parameters
    opt_metrics = opt_result.best_metrics
    n_trades = opt_metrics.get('total_trades', 0)
    result['n_trades'] = n_trades

    t1 = time.time()
    print(f"  Opt: trades={n_trades}, "
          f"pnl={opt_metrics.get('total_pnl_pct', 0):.6f}, "
          f"sharpe={opt_metrics.get('sharpe_ratio', 0):.4f} "
          f"({t1-t0:.0f}s)")

    # 0-trade results: skip comparison
    if n_trades == 0:
        result['elapsed'] = t1 - t0
        print(f"  SKIP — 0 trades (legitimate for this param combo on short data)")
        result['result'] = 'SKIP'
        return result

    # ── Phase 2: Direct backtest with same params ──
    print(f"  Phase 2: Direct backtest with same parameters...")

    strategy = create_strategy_with_params(config, best_params)

    bk = {
        'confidence_threshold': best_params.get(
            'confidence_threshold',
            config.signal_generation.confidence_threshold),
        'use_latency_simulation': config.latency_simulation.enabled,
        'execution_latency_ms': config.latency_simulation.execution_latency_ms,
        'latency_jitter_ms': config.latency_simulation.latency_jitter_ms,
        'min_1m_bars': config.warmup.min_1m_bars,
        'min_5m_bars': config.warmup.min_5m_bars,
    }

    old_stdout = sys.stdout
    sys.stdout = io.StringIO()
    try:
        _, direct_metrics, _ = run_backtest(str(data_file), strategy, **bk)
    finally:
        sys.stdout = old_stdout

    t2 = time.time()
    result['elapsed'] = t2 - t0

    print(f"  Direct: trades={direct_metrics.get('total_trades', 0)}, "
          f"pnl={direct_metrics.get('total_pnl_pct', 0):.6f}, "
          f"sharpe={direct_metrics.get('sharpe_ratio', 0):.4f} "
          f"({t2-t1:.0f}s)")

    # ── Phase 3: Compare ──
    all_ok = True
    for k in COMPARE_KEYS:
        a, b = opt_metrics.get(k, 0), direct_metrics.get(k, 0)
        if isinstance(a, float) and isinstance(b, float):
            ok = abs(a - b) < 1e-6
        else:
            ok = a == b
        if not ok:
            all_ok = False
            result['mismatches'].append((k, a, b))

    if all_ok:
        print(f"  PASS — all {len(COMPARE_KEYS)} metrics match ({result['elapsed']:.0f}s total)")
        result['result'] = 'PASS'
    else:
        print(f"  FAIL — mismatches:")
        for k, a, b in result['mismatches']:
            print(f"    {k}: opt={a}  direct={b}")
        result['result'] = 'FAIL'

    return result


def verify_all():
    """Run verification across all 7 symbols x 2 objectives = 14 tests."""
    results = []
    total_start = time.time()

    # Calculate trial counts
    trial_counts = {}
    total_backtests = 0
    for f in TEST_FILES:
        if Path(f).exists():
            n = trials_for_file(f)
            trial_counts[f] = n
            total_backtests += n * len(OBJECTIVES)

    print("=" * 60)
    print("Optimization <-> Backtest Consistency Verification")
    print(f"  Files: {len(TEST_FILES)} symbols")
    print(f"  Objectives: {OBJECTIVES}")
    print(f"  Trials: adaptive (5-20 based on file size)")
    print(f"  Total backtests: ~{total_backtests}")
    print("=" * 60)

    for f in TEST_FILES:
        if not Path(f).exists():
            symbol = extract_symbol(f)
            print(f"\n  WARNING: {f} not found, skipping {symbol}")
            for obj in OBJECTIVES:
                results.append({
                    'symbol': symbol, 'objective': obj,
                    'n_trades': 0, 'n_trials': 0, 'result': 'SKIP',
                    'mismatches': [], 'elapsed': 0.0,
                })
            continue

        n_trials = trial_counts[f]
        for obj in OBJECTIVES:
            r = verify_single(f, n_trials=n_trials, objective=obj)
            results.append(r)

    total_elapsed = time.time() - total_start

    # ── Summary table ──
    print("\n" + "=" * 60)
    print("SUMMARY")
    print("=" * 60)
    print(f"  {'Symbol':<12} {'Objective':<10} {'Trials':>6} {'Trades':>7}  {'Time':>6}  {'Result'}")
    print(f"  {'─'*12} {'─'*10} {'─'*6} {'─'*7}  {'─'*6}  {'─'*6}")
    for r in results:
        elapsed_str = f"{r['elapsed']:.0f}s" if r['elapsed'] > 0 else "-"
        print(f"  {r['symbol']:<12} {r['objective']:<10} {r.get('n_trials',0):>6} {r['n_trades']:>7}  {elapsed_str:>6}  {r['result']}")
        if r['result'] == 'FAIL':
            for k, a, b in r['mismatches']:
                print(f"    -> {k}: opt={a}  direct={b}")

    n_pass = sum(1 for r in results if r['result'] == 'PASS')
    n_fail = sum(1 for r in results if r['result'] == 'FAIL')
    n_skip = sum(1 for r in results if r['result'] == 'SKIP')

    print(f"\n  PASS: {n_pass}  FAIL: {n_fail}  SKIP: {n_skip}  TOTAL: {len(results)}")
    print(f"  Total time: {total_elapsed:.0f}s ({total_elapsed/60:.1f} min)")
    print("=" * 60)

    if n_fail > 0:
        print("RESULT: FAILURES DETECTED — investigation needed")
        return False
    else:
        print("RESULT: ALL TESTS PASSED — optimization <-> backtest consistent")
        return True


if __name__ == "__main__":
    # Support legacy single-file mode via CLI arg
    if len(sys.argv) > 1:
        ok = verify_single(sys.argv[1], n_trials=20, objective='sharpe')
        sys.exit(0 if ok.get('result') != 'FAIL' else 1)
    else:
        ok = verify_all()
        sys.exit(0 if ok else 1)
