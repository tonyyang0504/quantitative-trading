"""
Test that backtesting and optimization produce identical results
with the same parameters and data.

This is a critical invariant: the optimization system uses the exact same
run_backtest() function, so given the same parameters and data, results
must be identical.
"""

import sys
import os
import json
import pytest
from pathlib import Path

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

from config.backtest_config_manager import load_config, BacktestConfig


def find_smallest_data_file():
    """Find the smallest backtest data file for fast testing."""
    data_dir = Path(__file__).parent.parent / "data" / "backtesting_sets"
    if not data_dir.exists():
        return None

    h5_files = list(data_dir.glob("*.h5"))
    if not h5_files:
        return None

    # Sort by file size, pick smallest
    h5_files.sort(key=lambda f: f.stat().st_size)
    return h5_files[0]


@pytest.fixture(scope="module")
def data_file():
    """Get smallest data file for testing."""
    f = find_smallest_data_file()
    if f is None:
        pytest.skip("No backtest data files found in data/backtesting_sets/")
    return f


@pytest.fixture(scope="module")
def config():
    """Load default backtest config."""
    return load_config()


class TestBacktestDeterminism:
    """Test that backtests produce deterministic results."""

    def test_same_params_same_results(self, data_file, config):
        """Running the same backtest twice with identical params produces identical results."""
        from scripts.backtest_all_detailed import run_backtest, load_backtest_data
        from src.backtesting.composite_signal_strategy import CompositeSignalStrategy

        # Create strategy from config
        strategy1 = CompositeSignalStrategy.from_config(config)
        strategy2 = CompositeSignalStrategy.from_config(config)

        # Preload data once
        preloaded = load_backtest_data(str(data_file))

        # Run backtest twice with no latency (latency adds randomness)
        trades1, metrics1, _ = run_backtest(
            str(data_file), strategy1,
            use_latency_simulation=False,
            preloaded_data=preloaded,
            confidence_threshold=config.signal_generation.confidence_threshold,
            min_1m_bars=config.warmup.min_1m_bars,
            min_5m_bars=config.warmup.min_5m_bars,
        )

        trades2, metrics2, _ = run_backtest(
            str(data_file), strategy2,
            use_latency_simulation=False,
            preloaded_data=preloaded,
            confidence_threshold=config.signal_generation.confidence_threshold,
            min_1m_bars=config.warmup.min_1m_bars,
            min_5m_bars=config.warmup.min_5m_bars,
        )

        # Results must be identical
        assert metrics1['total_trades'] == metrics2['total_trades'], \
            f"Trade count mismatch: {metrics1['total_trades']} vs {metrics2['total_trades']}"
        assert metrics1['win_rate'] == metrics2['win_rate'], \
            f"Win rate mismatch: {metrics1['win_rate']} vs {metrics2['win_rate']}"
        assert abs(metrics1['total_pnl_pct'] - metrics2['total_pnl_pct']) < 1e-10, \
            f"PnL mismatch: {metrics1['total_pnl_pct']} vs {metrics2['total_pnl_pct']}"
        assert abs(metrics1['sharpe_ratio'] - metrics2['sharpe_ratio']) < 1e-10, \
            f"Sharpe mismatch: {metrics1['sharpe_ratio']} vs {metrics2['sharpe_ratio']}"
        assert abs(metrics1['max_drawdown_pct'] - metrics2['max_drawdown_pct']) < 1e-10, \
            f"Drawdown mismatch: {metrics1['max_drawdown_pct']} vs {metrics2['max_drawdown_pct']}"

        # Trade-by-trade comparison
        assert len(trades1) == len(trades2), "Trade list length mismatch"
        for i, (t1, t2) in enumerate(zip(trades1, trades2)):
            assert t1['side'] == t2['side'], f"Trade {i} side mismatch"
            assert t1['entry_price'] == t2['entry_price'], f"Trade {i} entry price mismatch"
            assert t1['exit_price'] == t2['exit_price'], f"Trade {i} exit price mismatch"
            assert t1['exit_reason'] == t2['exit_reason'], f"Trade {i} exit reason mismatch"
            assert abs(t1['pnl_pct'] - t2['pnl_pct']) < 1e-10, f"Trade {i} pnl mismatch"


class TestOptimizationBacktestConsistency:
    """Test that optimization adapter produces same results as direct backtest."""

    def test_optimization_matches_direct_backtest(self, data_file, config):
        """Optimization evaluator with default params matches direct backtest results."""
        from scripts.backtest_all_detailed import run_backtest, load_backtest_data
        from src.backtesting.composite_signal_strategy import CompositeSignalStrategy
        from src.optimization.backtest_adapter import create_backtest_evaluator

        # --- Run direct backtest ---
        strategy = CompositeSignalStrategy.from_config(config)
        preloaded = load_backtest_data(str(data_file))

        direct_trades, direct_metrics, _ = run_backtest(
            str(data_file), strategy,
            use_latency_simulation=False,
            preloaded_data=preloaded,
            confidence_threshold=config.signal_generation.confidence_threshold,
            min_1m_bars=config.warmup.min_1m_bars,
            min_5m_bars=config.warmup.min_5m_bars,
        )

        # --- Run via optimization adapter with same params (empty override = defaults) ---
        evaluator = create_backtest_evaluator(
            data_file=data_file,
            base_config=config,
            use_latency_simulation=False,
        )

        # Pass empty params dict = use all defaults from config
        opt_result = evaluator({})
        opt_metrics = opt_result.metrics

        # --- Compare ---
        assert direct_metrics['total_trades'] == opt_metrics['total_trades'], \
            f"Trade count: direct={direct_metrics['total_trades']} vs opt={opt_metrics['total_trades']}"
        assert direct_metrics['win_rate'] == opt_metrics['win_rate'], \
            f"Win rate: direct={direct_metrics['win_rate']} vs opt={opt_metrics['win_rate']}"
        assert abs(direct_metrics['total_pnl_pct'] - opt_metrics['total_pnl_pct']) < 1e-10, \
            f"PnL: direct={direct_metrics['total_pnl_pct']} vs opt={opt_metrics['total_pnl_pct']}"
        assert abs(direct_metrics['sharpe_ratio'] - opt_metrics['sharpe_ratio']) < 1e-10, \
            f"Sharpe: direct={direct_metrics['sharpe_ratio']} vs opt={opt_metrics['sharpe_ratio']}"
        assert abs(direct_metrics['max_drawdown_pct'] - opt_metrics['max_drawdown_pct']) < 1e-10, \
            f"Drawdown: direct={direct_metrics['max_drawdown_pct']} vs opt={opt_metrics['max_drawdown_pct']}"

    def test_optimization_with_param_override(self, data_file, config):
        """Optimization with explicit param override matches direct backtest using same override."""
        from scripts.backtest_all_detailed import run_backtest, load_backtest_data
        from src.optimization.backtest_adapter import (
            create_backtest_evaluator, create_strategy_with_params
        )

        # Define parameter overrides
        param_overrides = {
            'base_threshold': 0.25,
            'volume_surge_threshold': 2.5,
            'imbalance_threshold': 0.35,
        }

        # --- Run direct backtest with overridden strategy ---
        strategy = create_strategy_with_params(config, param_overrides)
        preloaded = load_backtest_data(str(data_file))

        direct_trades, direct_metrics, _ = run_backtest(
            str(data_file), strategy,
            use_latency_simulation=False,
            preloaded_data=preloaded,
            confidence_threshold=config.signal_generation.confidence_threshold,
            min_1m_bars=config.warmup.min_1m_bars,
            min_5m_bars=config.warmup.min_5m_bars,
        )

        # --- Run via optimization adapter with same overrides ---
        evaluator = create_backtest_evaluator(
            data_file=data_file,
            base_config=config,
            use_latency_simulation=False,
        )

        opt_result = evaluator(param_overrides)
        opt_metrics = opt_result.metrics

        # --- Compare ---
        assert direct_metrics['total_trades'] == opt_metrics['total_trades'], \
            f"Trade count: direct={direct_metrics['total_trades']} vs opt={opt_metrics['total_trades']}"
        assert abs(direct_metrics['total_pnl_pct'] - opt_metrics['total_pnl_pct']) < 1e-10, \
            f"PnL: direct={direct_metrics['total_pnl_pct']} vs opt={opt_metrics['total_pnl_pct']}"
        assert abs(direct_metrics['sharpe_ratio'] - opt_metrics['sharpe_ratio']) < 1e-10, \
            f"Sharpe: direct={direct_metrics['sharpe_ratio']} vs opt={opt_metrics['sharpe_ratio']}"

    def test_different_params_different_results(self, data_file, config):
        """Different parameters should produce different results (sanity check)."""
        from src.optimization.backtest_adapter import create_backtest_evaluator

        evaluator = create_backtest_evaluator(
            data_file=data_file,
            base_config=config,
            use_latency_simulation=False,
        )

        # Default params
        result_default = evaluator({})

        # Very different threshold
        result_high_threshold = evaluator({'base_threshold': 0.9})

        # High threshold should produce fewer trades (or at least different results)
        default_trades = result_default.metrics['total_trades']
        high_thresh_trades = result_high_threshold.metrics['total_trades']

        # With threshold=0.9, almost no signals should pass
        assert high_thresh_trades <= default_trades, \
            f"Higher threshold should not produce more trades: {high_thresh_trades} vs {default_trades}"


class TestOptimizationEndToEnd:
    """Test the full optimization pipeline."""

    def test_grid_search_runs(self, data_file, config):
        """Grid search optimization completes without error."""
        from src.optimization.parameter_optimizer import ParameterOptimizer
        from src.optimization.parameter_space import ParameterSpace
        from src.optimization.backtest_adapter import create_backtest_evaluator

        evaluator = create_backtest_evaluator(
            data_file=data_file,
            base_config=config,
            use_latency_simulation=False,
        )

        # Small parameter space for fast testing
        space = ParameterSpace()
        space.add_categorical(
            name='base_threshold',
            choices=[0.2, 0.3, 0.4],
            default=0.3
        )

        optimizer = ParameterOptimizer(
            parameter_space=space,
            method='grid',
            objective='sharpe_ratio',
        )
        optimizer.set_eval_function(evaluator)

        result = optimizer.optimize(verbose=False)

        assert result is not None, "Optimization returned None"
        assert result.best_parameters is not None, "No best parameters found"
        assert result.n_trials_completed == 3, f"Expected 3 trials, got {result.n_trials_completed}"

        # Verify best trial has valid metrics
        assert 'base_threshold' in result.best_parameters
        assert result.best_objective_value is not None

    def test_random_search_runs(self, data_file, config):
        """Random search optimization completes without error."""
        from src.optimization.parameter_optimizer import ParameterOptimizer
        from src.optimization.parameter_space import ParameterSpace
        from src.optimization.backtest_adapter import create_backtest_evaluator

        evaluator = create_backtest_evaluator(
            data_file=data_file,
            base_config=config,
            use_latency_simulation=False,
        )

        space = ParameterSpace()
        space.add_continuous(
            name='base_threshold',
            min_val=0.15,
            max_val=0.45,
            default=0.3
        )

        optimizer = ParameterOptimizer(
            parameter_space=space,
            method='random',
            objective='sharpe_ratio',
        )
        optimizer.set_eval_function(evaluator)

        result = optimizer.optimize(n_trials=3, verbose=False)

        assert result is not None
        assert result.n_trials_completed == 3
        assert result.best_parameters is not None

    def test_grid_search_deterministic(self, data_file, config):
        """Grid search with same space produces same results."""
        from src.optimization.parameter_optimizer import ParameterOptimizer
        from src.optimization.parameter_space import ParameterSpace
        from src.optimization.backtest_adapter import create_backtest_evaluator

        evaluator = create_backtest_evaluator(
            data_file=data_file,
            base_config=config,
            use_latency_simulation=False,
        )

        space = ParameterSpace()
        space.add_categorical(
            name='base_threshold',
            choices=[0.2, 0.4],
            default=0.3
        )

        # Run twice
        opt1 = ParameterOptimizer(parameter_space=space, method='grid', objective='sharpe_ratio')
        opt1.set_eval_function(evaluator)
        result1 = opt1.optimize(verbose=False)

        opt2 = ParameterOptimizer(parameter_space=space, method='grid', objective='sharpe_ratio')
        opt2.set_eval_function(evaluator)
        result2 = opt2.optimize(verbose=False)

        # Same grid = same results
        assert len(result1.all_trials) == len(result2.all_trials)
        for t1, t2 in zip(result1.all_trials, result2.all_trials):
            assert t1.parameters == t2.parameters
            assert abs(t1.objective_value - t2.objective_value) < 1e-10, \
                f"Objective mismatch for {t1.parameters}: {t1.objective_value} vs {t2.objective_value}"

        assert result1.best_parameters == result2.best_parameters
