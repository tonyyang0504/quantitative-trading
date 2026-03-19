"""
Optimization Module

A comprehensive parameter optimization framework for trading strategies.

Features:
- Multiple optimization algorithms (Grid, Random, LHS, Optuna/Bayesian)
- Flexible parameter space definition
- Multiple objective functions (Sharpe, Sortino, PnL, etc.)
- Walk-forward optimization for robustness testing
- Comprehensive reporting and visualization

Quick Start:
    from src.optimization import (
        ParameterOptimizer,
        get_default_parameter_space,
        get_default_objective
    )
    
    # Create optimizer
    optimizer = ParameterOptimizer(
        parameter_space=get_default_parameter_space(),
        objective='sharpe',
        method='optuna'
    )
    
    # Set your evaluation function
    optimizer.set_eval_function(your_backtest_function)
    
    # Run optimization
    result = optimizer.optimize(n_trials=100)
    result.print_summary()
"""

# Core components
from .parameter_space import (
    Parameter,
    ParameterType,
    ParameterSpace,
    get_default_parameter_space,
    get_quick_parameter_space,
    get_asset_specific_space
)

from .objective_functions import (
    ObjectiveFunction,
    OptimizationResult,
    SharpeRatioObjective,
    SortinoRatioObjective,
    TotalPnLObjective,
    WinRateObjective,
    ProfitFactorObjective,
    MaxDrawdownObjective,
    AlphaObjective,
    CalmarRatioObjective,
    CompositeObjective,
    RiskAdjustedReturnObjective,
    ConsistencyObjective,
    CustomObjective,
    get_objective,
    get_default_objective,
    AVAILABLE_OBJECTIVES
)

from .base_optimizer import (
    OptimizationConfig,
    TrialResult,
    OptimizationSummary,
    BaseOptimizer,
    NumpyJSONEncoder
)

from .grid_random_optimizer import (
    GridSearchOptimizer,
    RandomSearchOptimizer,
    LatinHypercubeOptimizer
)

from .optuna_optimizer import (
    OptunaOptimizer,
    MultiObjectiveOptunaOptimizer
)

from .parameter_optimizer import (
    ParameterOptimizer,
)

from .walk_forward import (
    WalkForwardWindow,
    WalkForwardResult,
    WalkForwardSummary,
    WalkForwardOptimizer
)

from .optimization_report import (
    ReportConfig,
    OptimizationReportGenerator
)

from .backtest_adapter import (
    create_backtest_evaluator,
    create_multi_file_evaluator,
    create_strategy_with_params,
    run_quick_optimization,
    verify_backtest_consistency,
    PARAM_TO_CONFIG,
    BACKTEST_KWARGS_PARAMS
)


__all__ = [
    # Parameter Space
    'Parameter',
    'ParameterType',
    'ParameterSpace',
    'get_default_parameter_space',
    'get_quick_parameter_space',
    'get_asset_specific_space',
    
    # Objectives
    'ObjectiveFunction',
    'OptimizationResult',
    'SharpeRatioObjective',
    'SortinoRatioObjective',
    'TotalPnLObjective',
    'WinRateObjective',
    'ProfitFactorObjective',
    'MaxDrawdownObjective',
    'AlphaObjective',
    'CalmarRatioObjective',
    'CompositeObjective',
    'RiskAdjustedReturnObjective',
    'ConsistencyObjective',
    'CustomObjective',
    'get_objective',
    'get_default_objective',
    'AVAILABLE_OBJECTIVES',
    
    # Optimizer Base
    'OptimizationConfig',
    'TrialResult',
    'OptimizationSummary',
    'BaseOptimizer',
    
    # Grid/Random Optimizers
    'GridSearchOptimizer',
    'RandomSearchOptimizer',
    'LatinHypercubeOptimizer',
    
    # Optuna Optimizer
    'OptunaOptimizer',
    'MultiObjectiveOptunaOptimizer',
    
    # Unified Interface
    'ParameterOptimizer',
    
    # Backtest Adapter (bridges optimization to backtest_all_detailed.py)
    'create_backtest_evaluator',
    'create_multi_file_evaluator',
    'create_strategy_with_params',
    'run_quick_optimization',
    'verify_backtest_consistency',
    'PARAM_TO_CONFIG',
    'BACKTEST_KWARGS_PARAMS',
    
    # Walk-Forward
    'WalkForwardWindow',
    'WalkForwardResult',
    'WalkForwardSummary',
    'WalkForwardOptimizer',
    
    # Reporting
    'ReportConfig',
    'OptimizationReportGenerator',
]


__version__ = '1.0.0'
