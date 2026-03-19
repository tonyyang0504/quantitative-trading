"""
Backtest Adapter for Optimization Module

This module bridges the optimization framework with backtest_all_detailed.py's run_backtest function.
It ensures optimization trials produce the exact same results as running backtest_all_detailed.py directly.

Usage:
    from src.optimization.backtest_adapter import create_backtest_evaluator
    
    # Create evaluator for a specific data file
    evaluator = create_backtest_evaluator(
        data_file="data/backtesting_sets/btcfdusd_2h.h5",
        base_config=load_config()
    )
    
    # Use with ParameterOptimizer
    optimizer = ParameterOptimizer(...)
    optimizer.set_eval_function(evaluator)
    result = optimizer.optimize(n_trials=50)
"""

import sys
import logging
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union
from copy import deepcopy

# Add project root to path
project_root = Path(__file__).resolve().parent.parent.parent
sys.path.insert(0, str(project_root))

from src.backtesting.composite_signal_strategy import CompositeSignalStrategy
from src.optimization.objective_functions import OptimizationResult
from config.backtest_config_manager import BacktestConfig, load_config

# Import run_backtest, calculate_strategy_metrics, and load_backtest_data from backtest_all_detailed
from scripts.backtest_all_detailed import run_backtest, calculate_strategy_metrics, load_backtest_data

logger = logging.getLogger(__name__)


# ============================================================================
# PARAMETER TO CONFIG MAPPING: Maps optimization param names to config fields
# ============================================================================
# Maps param_name → (config_section, field_name) for applying overrides to
# a BacktestConfig before passing it to CompositeSignalStrategy.from_config().

PARAM_TO_CONFIG = {
    # ===== TP/SL Parameters =====
    'static_stop_loss_pct': ('tp_sl', 'static_stop_loss_pct'),
    'static_take_profit_pct': ('tp_sl', 'static_take_profit_pct'),
    'static_trailing_stop_pct': ('tp_sl', 'static_trailing_stop_pct'),
    'target_rr_ratio': ('tp_sl', 'target_rr_ratio'),
    'trailing_stop_ratio': ('tp_sl', 'trailing_stop_ratio'),
    'min_edge_pct': ('tp_sl', 'min_edge_pct'),
    'min_stop_loss_pct': ('tp_sl', 'min_stop_loss_pct'),
    'max_stop_loss_pct': ('tp_sl', 'max_stop_loss_pct'),
    'min_take_profit_pct': ('tp_sl', 'min_take_profit_pct'),
    'max_take_profit_pct': ('tp_sl', 'max_take_profit_pct'),
    'enable_trailing_stop': ('tp_sl', 'enable_trailing_stop'),

    # ===== Dynamic Threshold Parameters =====
    'base_threshold': ('signal_generation', 'base_threshold'),
    'target_volatility': ('dynamic_threshold', 'target_volatility'),
    'min_vol_adjustment': ('dynamic_threshold', 'min_vol_adjustment'),
    'max_vol_adjustment': ('dynamic_threshold', 'max_vol_adjustment'),
    'volatility_lookback': ('dynamic_threshold', 'volatility_lookback'),

    # ===== Signal Generation Parameters =====
    'ob_weight': ('signal_generation', 'ob_weight'),
    'volume_signal_weight': ('signal_generation', 'volume_signal_weight'),
    'volume_confirmation_weight': ('signal_generation', 'volume_confirmation_weight'),
    'velocity_weight': ('signal_generation', 'velocity_weight'),
    'volume_veto_threshold': ('signal_generation', 'volume_veto_threshold'),
    'min_volume_confidence': ('signal_generation', 'min_volume_confidence'),
    'min_volume_confirmation_threshold': ('signal_generation', 'min_volume_confirmation_threshold'),
    'volume_breakout_multiplier': ('signal_generation', 'volume_breakout_multiplier'),

    # ===== Volume Analyzer Parameters =====
    'volume_surge_threshold': ('volume_analyzer', 'volume_surge_threshold'),
    'imbalance_threshold': ('volume_analyzer', 'imbalance_threshold'),
    'institutional_threshold': ('volume_analyzer', 'institutional_threshold'),
    'lookback_periods': ('volume_analyzer', 'lookback_periods'),

    # ===== Orderbook Dynamics Parameters =====
    'ob_lookback_seconds': ('orderbook_dynamics', 'lookback_seconds'),
    'ob_num_levels': ('orderbook_dynamics', 'num_levels'),
    'ob_min_observations': ('orderbook_dynamics', 'min_observations'),
    'ob_confidence_factor': ('orderbook_dynamics', 'confidence_factor'),
    'trending_rr_ratio': ('orderbook_dynamics', 'trending_rr_ratio'),
    'normal_rr_ratio': ('orderbook_dynamics', 'normal_rr_ratio'),
    'ranging_rr_ratio': ('orderbook_dynamics', 'ranging_rr_ratio'),

    # ===== Risk Management Parameters =====
    'max_hold_periods': ('risk_management', 'max_hold_periods'),
    'max_position_size_pct': ('risk_management', 'max_position_size_pct'),
    'max_drawdown_pct': ('risk_management', 'max_drawdown_pct'),
    'max_daily_loss_pct': ('risk_management', 'max_daily_loss_pct'),
    'circuit_breaker_loss_pct': ('risk_management', 'circuit_breaker_loss_pct'),
    'circuit_breaker_duration': ('risk_management', 'circuit_breaker_duration'),

    # ===== Fee Parameters =====
    'maker_fee_rate': ('fees', 'maker_fee_rate'),
    'taker_fee_rate': ('fees', 'taker_fee_rate'),
    'max_spread_pct': ('fees', 'max_spread_pct'),

    # ===== Expected Value Parameters =====
    'ev_base_probability': ('expected_value', 'ev_base_probability'),
    'ev_strength_multiplier': ('expected_value', 'ev_strength_multiplier'),
    'ev_confidence_multiplier': ('expected_value', 'ev_confidence_multiplier'),
    'ev_confirmation_multiplier': ('expected_value', 'ev_confirmation_multiplier'),
    'min_expected_value': ('expected_value', 'min_expected_value'),

    # ===== Boolean Flags =====
    'use_dynamic_orderbook_threshold': ('dynamic_threshold', 'use_dynamic_orderbook_threshold'),
    'use_dynamic_volume_threshold': ('dynamic_threshold', 'use_dynamic_volume_threshold'),
    'use_dynamic_tp_sl': ('tp_sl', 'use_dynamic_tp_sl'),
    'use_dynamic_rr_ratio': ('tp_sl', 'use_dynamic_rr_ratio'),
}

# Parameters that are passed as backtest kwargs, not strategy constructor params.
# These are handled specially in the evaluator closure, so skip config mapping for them.
BACKTEST_KWARGS_PARAMS = {'confidence_threshold'}


def _apply_param_to_config(config: BacktestConfig, param_name: str, value: Any) -> bool:
    """
    Apply a single parameter override to a BacktestConfig object.

    Args:
        config: BacktestConfig to modify (mutated in place)
        param_name: Parameter name from PARAM_TO_CONFIG
        value: Value to set

    Returns:
        True if applied, False if param not found
    """
    if param_name in BACKTEST_KWARGS_PARAMS:
        return True  # Handled by evaluator, not config

    if param_name in PARAM_TO_CONFIG:
        section_name, field_name = PARAM_TO_CONFIG[param_name]
        section = getattr(config, section_name)
        if hasattr(section, field_name):
            setattr(section, field_name, value)
            return True
        else:
            logger.warning(f"Config section '{section_name}' has no field '{field_name}'")
            return False
    else:
        logger.warning(f"Unknown optimization parameter: {param_name}")
        return False


def create_strategy_with_params(
    base_config: BacktestConfig,
    override_params: Dict[str, Any]
) -> CompositeSignalStrategy:
    """
    Create a CompositeSignalStrategy with base config and parameter overrides.

    Applies overrides to a deep copy of the config, then delegates to
    CompositeSignalStrategy.from_config() — the single source of truth for
    strategy construction.

    Args:
        base_config: Base configuration loaded from backtest_config.json
        override_params: Dictionary of parameters to override

    Returns:
        Configured CompositeSignalStrategy instance
    """
    # Deep copy to avoid mutating the shared base config
    config = deepcopy(base_config)

    # Apply overrides to config fields
    for param_name, param_value in override_params.items():
        _apply_param_to_config(config, param_name, param_value)

    # Use the canonical from_config() — single source of truth
    strategy = CompositeSignalStrategy.from_config(config)

    return strategy


def create_backtest_evaluator(
    data_file: Union[str, Path],
    base_config: BacktestConfig = None,
    confidence_threshold: float = None,
    use_latency_simulation: bool = None,
    execution_latency_ms: int = None,
    latency_jitter_ms: int = None,
    min_1m_bars: int = None,
    min_5m_bars: int = None,
    quiet: bool = True
) -> Callable[[Dict[str, Any]], OptimizationResult]:
    """
    Create an evaluation function for the optimization module.
    
    This function creates a closure that:
    1. Takes parameter dict from optimizer
    2. Creates a CompositeSignalStrategy with those parameters
    3. Runs backtest using run_backtest() from backtest_all_detailed.py
    4. Returns OptimizationResult with metrics
    
    Args:
        data_file: Path to HDF5 backtest data file
        base_config: Base configuration (loads default if None)
        confidence_threshold: Override confidence threshold (None = use config)
        use_latency_simulation: Override latency simulation setting
        execution_latency_ms: Override execution latency
        latency_jitter_ms: Override latency jitter
        min_1m_bars: Override warmup min 1m bars
        min_5m_bars: Override warmup min 5m bars
        quiet: If True, suppress print output from run_backtest
        
    Returns:
        Callable that takes params dict and returns OptimizationResult
    """
    # Load config if not provided
    if base_config is None:
        base_config = load_config()
    
    # Resolve data file path
    data_file = Path(data_file)
    if not data_file.exists():
        raise FileNotFoundError(f"Data file not found: {data_file}")
    
    # Determine backtest kwargs from config or overrides
    backtest_kwargs = {
        'confidence_threshold': confidence_threshold if confidence_threshold is not None 
            else base_config.signal_generation.confidence_threshold,
        'use_latency_simulation': use_latency_simulation if use_latency_simulation is not None
            else base_config.latency_simulation.enabled,
        'execution_latency_ms': execution_latency_ms if execution_latency_ms is not None
            else base_config.latency_simulation.execution_latency_ms,
        'latency_jitter_ms': latency_jitter_ms if latency_jitter_ms is not None
            else base_config.latency_simulation.latency_jitter_ms,
        'min_1m_bars': min_1m_bars if min_1m_bars is not None
            else base_config.warmup.min_1m_bars,
        'min_5m_bars': min_5m_bars if min_5m_bars is not None
            else base_config.warmup.min_5m_bars,
    }
    
    # Preload data once — avoids re-reading HDF5 file on every optimization trial
    logger.info(f"Preloading backtest data from {data_file}...")
    _preloaded_data = load_backtest_data(str(data_file))
    logger.info(f"  Preloaded {len(_preloaded_data['trades_df']):,} trades, "
                f"{len(_preloaded_data['ob_df']):,} OB snapshots (cached in memory)")
    
    def evaluator(params: Dict[str, Any]) -> OptimizationResult:
        """
        Evaluate a set of parameters by running a backtest.
        
        Args:
            params: Dictionary of parameter names to values
            
        Returns:
            OptimizationResult with metrics
        """
        import io
        import sys as _sys
        
        # Create strategy with these parameters
        strategy = create_strategy_with_params(base_config, params)
        
        # Check if confidence_threshold is in params (special case - it's a backtest kwarg, not strategy param)
        local_backtest_kwargs = backtest_kwargs.copy()
        if 'confidence_threshold' in params:
            local_backtest_kwargs['confidence_threshold'] = params['confidence_threshold']
        
        # Pass preloaded data to avoid re-reading H5 file
        local_backtest_kwargs['preloaded_data'] = _preloaded_data
        
        # Suppress output if quiet mode
        if quiet:
            old_stdout = _sys.stdout
            _sys.stdout = io.StringIO()
        
        try:
            # Run backtest - this is the EXACT same function used by backtest_all_detailed.py
            detailed_trades, metrics, strategy = run_backtest(
                str(data_file),
                strategy,
                **local_backtest_kwargs
            )
        finally:
            if quiet:
                _sys.stdout = old_stdout
        
        # Convert to OptimizationResult format
        return OptimizationResult(
            parameters=params,
            metrics=metrics,
            trades=[],  # Don't store full trades to save memory
            detailed_trades=detailed_trades if len(detailed_trades) <= 100 else detailed_trades[:100]
        )
    
    return evaluator


def create_multi_file_evaluator(
    data_files: List[Union[str, Path]],
    base_config: BacktestConfig = None,
    aggregation: str = 'mean',
    quiet: bool = True,
    **kwargs
) -> Callable[[Dict[str, Any]], OptimizationResult]:
    """
    Create an evaluator that tests on multiple data files and aggregates results.
    
    This is useful for walk-forward optimization or robustness testing.
    
    Args:
        data_files: List of HDF5 data file paths
        base_config: Base configuration
        aggregation: How to aggregate metrics ('mean', 'median', 'min', 'sum')
        quiet: Suppress print output
        **kwargs: Additional arguments passed to create_backtest_evaluator
        
    Returns:
        Callable that takes params dict and returns aggregated OptimizationResult
    """
    import numpy as np
    
    # Load config if not provided
    if base_config is None:
        base_config = load_config()
    
    # Create individual evaluators
    evaluators = []
    for data_file in data_files:
        evaluator = create_backtest_evaluator(
            data_file=data_file,
            base_config=base_config,
            quiet=quiet,
            **kwargs
        )
        evaluators.append(evaluator)
    
    def multi_evaluator(params: Dict[str, Any]) -> OptimizationResult:
        """Evaluate params across multiple files and aggregate."""
        all_metrics = []
        all_trades = []
        
        for evaluator in evaluators:
            result = evaluator(params)
            all_metrics.append(result.metrics)
            all_trades.extend(result.detailed_trades or [])
        
        # Aggregate metrics
        aggregated_metrics = {}
        metric_keys = all_metrics[0].keys() if all_metrics else []
        
        for key in metric_keys:
            values = [m.get(key, 0) for m in all_metrics if m.get(key) is not None]
            if values:
                if aggregation == 'mean':
                    aggregated_metrics[key] = float(np.mean(values))
                elif aggregation == 'median':
                    aggregated_metrics[key] = float(np.median(values))
                elif aggregation == 'min':
                    aggregated_metrics[key] = float(np.min(values))
                elif aggregation == 'sum':
                    aggregated_metrics[key] = float(np.sum(values))
                else:
                    aggregated_metrics[key] = float(np.mean(values))
        
        # Special handling for total_trades (sum, not mean)
        if 'total_trades' in metric_keys:
            aggregated_metrics['total_trades'] = sum(
                m.get('total_trades', 0) for m in all_metrics
            )
        
        return OptimizationResult(
            parameters=params,
            metrics=aggregated_metrics,
            trades=[],
            detailed_trades=all_trades[:100] if all_trades else []
        )
    
    return multi_evaluator


# ============================================================================
# CONVENIENCE FUNCTION: Quick optimization setup
# ============================================================================

def run_quick_optimization(
    data_file: Union[str, Path],
    n_trials: int = 50,
    objective: str = 'sharpe',
    method: str = 'random',
    parameters: List[str] = None,
    config_path: str = 'config/backtest_config.json',
    quiet: bool = True
) -> 'OptimizationSummary':
    """
    Run a quick optimization on a single data file.
    
    This is a convenience function for running optimization without 
    manually setting up all the components.
    
    Args:
        data_file: Path to HDF5 backtest data file
        n_trials: Number of optimization trials
        objective: Objective function ('sharpe', 'pnl', 'win_rate', etc.)
        method: Optimization method ('random', 'grid', 'lhs', 'optuna')
        parameters: List of parameter names to optimize (None = use defaults)
        config_path: Path to backtest config file
        quiet: Suppress backtest output
        
    Returns:
        OptimizationSummary with results
        
    Example:
        result = run_quick_optimization(
            data_file='data/backtesting_sets/btcfdusd_2h.h5',
            n_trials=100,
            objective='sharpe',
            parameters=['static_stop_loss_pct', 'static_take_profit_pct']
        )
        result.print_summary()
    """
    from src.optimization import (
        ParameterOptimizer,
        get_quick_parameter_space,
        get_objective,
        OptimizationConfig
    )
    
    # Load config
    config = load_config(config_path)
    
    # Create evaluator
    evaluator = create_backtest_evaluator(
        data_file=data_file,
        base_config=config,
        quiet=quiet
    )
    
    # Get parameter space
    param_space = get_quick_parameter_space()
    
    # Filter to specific parameters if requested
    if parameters:
        from src.optimization.parameter_space import ParameterSpace
        filtered_space = ParameterSpace()
        for param in param_space.parameters:
            if param.name in parameters:
                filtered_space.add_parameter(param)
        if len(filtered_space) == 0:
            logger.warning(f"No matching parameters found for {parameters}, using all")
        else:
            param_space = filtered_space
    
    # Create optimizer
    opt_config = OptimizationConfig(
        n_trials=n_trials,
        verbose=True,
        save_all_trials=True
    )
    
    optimizer = ParameterOptimizer(
        parameter_space=param_space,
        objective=objective,
        method=method,
        config=opt_config
    )
    optimizer.set_eval_function(evaluator)
    
    # Run optimization
    result = optimizer.optimize(
        n_trials=n_trials,
        verbose=True,
        save_results=True
    )
    
    return result


# ============================================================================
# TEST FUNCTION: Verify optimization produces same results as backtest_all_detailed
# ============================================================================

def verify_backtest_consistency(
    data_file: Union[str, Path],
    config_path: str = 'config/backtest_config.json'
) -> bool:
    """
    Verify that the optimization adapter produces identical results 
    to running backtest_all_detailed.py directly.
    
    Args:
        data_file: Path to HDF5 backtest data file
        config_path: Path to backtest config file
        
    Returns:
        True if results match, False otherwise
    """
    print("=" * 60)
    print("VERIFYING BACKTEST CONSISTENCY")
    print("=" * 60)
    
    # Load config
    config = load_config(config_path)
    
    # IMPORTANT: Disable latency simulation for deterministic comparison
    # Latency simulation uses random jitter which causes different results each run
    use_latency = False
    
    print(f"\nNote: Latency simulation DISABLED for deterministic comparison")
    print(f"      (Config has latency_simulation.enabled = {config.latency_simulation.enabled})")
    
    # Create evaluator with empty params and latency disabled
    evaluator = create_backtest_evaluator(
        data_file=data_file,
        base_config=config,
        use_latency_simulation=use_latency,  # Force disable for consistency
        quiet=False  # Show output for comparison
    )
    
    # Run with empty params (should use all config defaults)
    print("\n--- Running via Optimization Adapter ---")
    result = evaluator({})
    
    print("\n--- Metrics from Optimization Adapter ---")
    for key, value in result.metrics.items():
        if isinstance(value, float):
            print(f"  {key}: {value:.6f}")
        else:
            print(f"  {key}: {value}")
    
    print("\n--- Running backtest_all_detailed.py directly ---")
    
    # Create strategy directly like main() does
    from scripts.backtest_all_detailed import run_backtest
    
    strategy = create_strategy_with_params(config, {})
    
    detailed_trades, metrics, _ = run_backtest(
        str(data_file),
        strategy,
        confidence_threshold=config.signal_generation.confidence_threshold,
        use_latency_simulation=use_latency,  # Same setting as adapter
        execution_latency_ms=config.latency_simulation.execution_latency_ms,
        latency_jitter_ms=config.latency_simulation.latency_jitter_ms,
        min_1m_bars=config.warmup.min_1m_bars,
        min_5m_bars=config.warmup.min_5m_bars,
    )
    
    print("\n--- Metrics from Direct Run ---")
    for key, value in metrics.items():
        if isinstance(value, float):
            print(f"  {key}: {value:.6f}")
        else:
            print(f"  {key}: {value}")
    
    # Compare key metrics
    print("\n--- Comparison ---")
    key_metrics = ['total_trades', 'win_rate', 'total_pnl_pct', 'sharpe_ratio', 'max_drawdown_pct']
    all_match = True
    
    for key in key_metrics:
        adapter_val = result.metrics.get(key, 0)
        direct_val = metrics.get(key, 0)
        
        # Allow small floating point differences
        if isinstance(adapter_val, float) and isinstance(direct_val, float):
            match = abs(adapter_val - direct_val) < 1e-6
        else:
            match = adapter_val == direct_val
        
        status = "✓" if match else "✗"
        print(f"  {key}: Adapter={adapter_val}, Direct={direct_val} {status}")
        
        if not match:
            all_match = False
    
    print("\n" + "=" * 60)
    if all_match:
        print("✓ VERIFICATION PASSED: Results are consistent!")
    else:
        print("✗ VERIFICATION FAILED: Results differ!")
    print("=" * 60)
    
    return all_match


if __name__ == "__main__":
    # Test the adapter
    import sys
    
    if len(sys.argv) > 1:
        data_file = sys.argv[1]
    else:
        # Default test file
        data_file = "data/backtesting_sets/btcfdusd_2h.h5"
    
    verify_backtest_consistency(data_file)
