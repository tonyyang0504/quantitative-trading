"""
Unified Parameter Optimizer

Provides a single interface to all optimization algorithms.
Automatically selects the best optimizer based on parameter space and configuration.
"""

import logging
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Union

from .base_optimizer import BaseOptimizer, OptimizationConfig, OptimizationSummary
from .parameter_space import ParameterSpace, get_default_parameter_space, get_quick_parameter_space
from .objective_functions import (
    ObjectiveFunction, OptimizationResult, 
    get_objective, get_default_objective
)
from .grid_random_optimizer import GridSearchOptimizer, RandomSearchOptimizer, LatinHypercubeOptimizer


# Try to import Optuna optimizer
try:
    from .optuna_optimizer import OptunaOptimizer, MultiObjectiveOptunaOptimizer, OPTUNA_AVAILABLE
except ImportError:
    OPTUNA_AVAILABLE = False
    OptunaOptimizer = None
    MultiObjectiveOptunaOptimizer = None


class ParameterOptimizer:
    """
    Unified Parameter Optimizer.
    
    Provides a single interface to multiple optimization algorithms:
    - Grid Search
    - Random Search
    - Latin Hypercube Sampling
    - Bayesian Optimization (Optuna TPE)
    - CMA-ES (Optuna)
    
    Example:
        optimizer = ParameterOptimizer(
            parameter_space=get_default_parameter_space(),
            objective="sharpe",
            method="optuna"
        )
        optimizer.set_eval_function(run_backtest)
        result = optimizer.optimize(n_trials=100)
    """
    
    AVAILABLE_METHODS = ["grid", "random", "lhs", "optuna", "tpe", "cmaes"]
    
    def __init__(
        self,
        parameter_space: ParameterSpace = None,
        objective: Union[str, ObjectiveFunction] = None,
        method: str = "optuna",
        config: OptimizationConfig = None,
        logger: logging.Logger = None,
        **kwargs
    ):
        """
        Initialize the unified optimizer.
        
        Args:
            parameter_space: Parameter space to search (default: trading system defaults)
            objective: Objective function name or instance
            method: Optimization method ("grid", "random", "lhs", "optuna", "tpe", "cmaes")
            config: Optimization configuration
            logger: Logger instance
            **kwargs: Additional arguments for specific optimizers
        """
        self.parameter_space = parameter_space or get_default_parameter_space()
        self.config = config or OptimizationConfig()
        self.logger = logger or logging.getLogger(__name__)
        self.method = method.lower()
        self.kwargs = kwargs
        
        # Set up objective
        if objective is None:
            self.objective = get_default_objective()
        elif isinstance(objective, str):
            self.objective = get_objective(objective)
        else:
            self.objective = objective
        
        # Evaluation function (to be set by user)
        self.eval_function: Optional[Callable] = None
        
        # Progress callback (optional, to be set by user)
        self.progress_callback: Optional[Callable] = None
        
        # Internal optimizer instance
        self._optimizer: Optional[BaseOptimizer] = None
        
        # Results storage
        self.last_result: Optional[OptimizationSummary] = None
    
    def set_eval_function(self, func: Callable[[Dict[str, Any]], OptimizationResult]) -> 'ParameterOptimizer':
        """
        Set the evaluation function.
        
        The function should take a dict of parameters and return an OptimizationResult.
        
        Args:
            func: Evaluation function
            
        Returns:
            self for chaining
        """
        self.eval_function = func
        return self
    
    def set_progress_callback(self, callback: Optional[Callable]) -> 'ParameterOptimizer':
        """
        Set the progress callback function.
        
        The callback should accept (trial_number, total_trials, trial_result) and 
        return True to continue or False to stop optimization.
        
        Args:
            callback: Progress callback function or None
            
        Returns:
            self for chaining
        """
        self.progress_callback = callback
        return self
    
    def set_parameter_space(self, space: ParameterSpace) -> 'ParameterOptimizer':
        """Set the parameter space."""
        self.parameter_space = space
        return self
    
    def set_objective(self, objective: Union[str, ObjectiveFunction]) -> 'ParameterOptimizer':
        """Set the objective function."""
        if isinstance(objective, str):
            self.objective = get_objective(objective)
        else:
            self.objective = objective
        return self
    
    def set_method(self, method: str) -> 'ParameterOptimizer':
        """Set the optimization method."""
        self.method = method.lower()
        return self
    
    def _create_optimizer(self) -> BaseOptimizer:
        """Create the appropriate optimizer based on method."""
        method = self.method
        
        if method == "grid":
            return GridSearchOptimizer(
                parameter_space=self.parameter_space,
                objective=self.objective,
                eval_function=self.eval_function,
                config=self.config,
                n_grid_points=self.kwargs.get('n_grid_points', 5)
            )
        
        elif method == "random":
            return RandomSearchOptimizer(
                parameter_space=self.parameter_space,
                objective=self.objective,
                eval_function=self.eval_function,
                config=self.config
            )
        
        elif method == "lhs":
            return LatinHypercubeOptimizer(
                parameter_space=self.parameter_space,
                objective=self.objective,
                eval_function=self.eval_function,
                config=self.config
            )
        
        elif method in ("optuna", "tpe"):
            if not OPTUNA_AVAILABLE:
                self.logger.warning("Optuna not available, falling back to random search")
                return RandomSearchOptimizer(
                    parameter_space=self.parameter_space,
                    objective=self.objective,
                    eval_function=self.eval_function,
                    config=self.config
                )
            
            return OptunaOptimizer(
                parameter_space=self.parameter_space,
                objective=self.objective,
                eval_function=self.eval_function,
                config=self.config,
                sampler="tpe",
                study_name=self.kwargs.get('study_name'),
                storage=self.kwargs.get('storage')
            )
        
        elif method == "cmaes":
            if not OPTUNA_AVAILABLE:
                self.logger.warning("Optuna not available, falling back to random search")
                return RandomSearchOptimizer(
                    parameter_space=self.parameter_space,
                    objective=self.objective,
                    eval_function=self.eval_function,
                    config=self.config
                )
            
            return OptunaOptimizer(
                parameter_space=self.parameter_space,
                objective=self.objective,
                eval_function=self.eval_function,
                config=self.config,
                sampler="cmaes",
                study_name=self.kwargs.get('study_name'),
                storage=self.kwargs.get('storage')
            )
        
        else:
            raise ValueError(
                f"Unknown method: {method}. Available: {self.AVAILABLE_METHODS}"
            )
    
    def optimize(
        self,
        n_trials: int = None,
        timeout: float = None,
        verbose: bool = True,
        save_results: bool = True,
        results_dir: str = None
    ) -> OptimizationSummary:
        """
        Run the optimization.
        
        Args:
            n_trials: Number of trials (overrides config)
            timeout: Timeout in seconds (overrides config)
            verbose: Whether to print progress
            save_results: Whether to save results to file
            results_dir: Directory to save results
            
        Returns:
            OptimizationSummary with best parameters
        """
        if self.eval_function is None:
            raise ValueError("Evaluation function not set. Use set_eval_function() first.")
        
        # Update config
        if n_trials is not None:
            self.config.n_trials = n_trials
        if timeout is not None:
            self.config.timeout = timeout
        self.config.verbose = verbose
        
        # Wrap eval function with progress callback if set
        original_eval_func = self.eval_function
        trial_counter = [0]  # Use list for mutable closure
        cancelled = [False]
        
        def wrapped_eval_function(params):
            """Wrapper that calls progress callback after each evaluation."""
            # Check if cancelled
            if cancelled[0]:
                # Return a minimal result to signal stop
                return OptimizationResult(parameters=params, metrics={'stopped': True})
            
            # Run actual evaluation
            result = original_eval_func(params)
            
            # Increment trial counter
            trial_counter[0] += 1
            
            # Call progress callback if set
            if self.progress_callback is not None:
                try:
                    objective_value = self.objective.calculate(result) if hasattr(self.objective, 'calculate') else 0
                    callback_result = {
                        'trial_num': trial_counter[0],
                        'objective_value': objective_value,
                        'parameters': result.parameters,
                        'metrics': result.metrics
                    }
                    should_continue = self.progress_callback(
                        trial_counter[0], 
                        self.config.n_trials, 
                        callback_result
                    )
                    if not should_continue:
                        cancelled[0] = True
                except Exception as e:
                    self.logger.warning(f"Progress callback error: {e}")
            
            return result
        
        # Temporarily replace eval function with wrapped version
        self.eval_function = wrapped_eval_function
        
        try:
            # Create optimizer
            self._optimizer = self._create_optimizer()
            
            # Run optimization
            self.logger.info(f"Starting optimization with method: {self.method}")
            result = self._optimizer.optimize()
        finally:
            # Restore original eval function
            self.eval_function = original_eval_func
        
        self.last_result = result
        
        # Save results
        if save_results:
            self._save_results(result, results_dir)
        
        return result
    
    def _save_results(self, result: OptimizationSummary, results_dir: str = None) -> None:
        """Save optimization results to file."""
        if results_dir is None:
            results_dir = Path("results/optimization")
        else:
            results_dir = Path(results_dir)
        
        results_dir.mkdir(parents=True, exist_ok=True)
        
        timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
        filename = f"optimization_{self.method}_{timestamp}.json"
        filepath = results_dir / filename
        
        result.save(str(filepath))
        self.logger.info(f"Results saved to: {filepath}")
    
    def quick_optimize(
        self,
        n_trials: int = 50,
        timeout: float = 300
    ) -> OptimizationSummary:
        """
        Quick optimization with reduced parameter space.
        
        Uses only the most impactful parameters for faster results.
        
        Args:
            n_trials: Number of trials
            timeout: Timeout in seconds
            
        Returns:
            OptimizationSummary
        """
        # Use quick parameter space
        self.parameter_space = get_quick_parameter_space()
        
        return self.optimize(
            n_trials=n_trials,
            timeout=timeout,
            verbose=True
        )
    
    def get_best_parameters(self) -> Dict[str, Any]:
        """Get the best parameters from last optimization."""
        if self.last_result is None:
            raise ValueError("No optimization has been run yet.")
        return self.last_result.best_parameters
    
    def get_best_metrics(self) -> Dict[str, float]:
        """Get the metrics for best parameters."""
        if self.last_result is None:
            raise ValueError("No optimization has been run yet.")
        return self.last_result.best_metrics
    
    @staticmethod
    def recommend_method(parameter_space: ParameterSpace, budget: int = 100) -> str:
        """
        Recommend an optimization method based on parameter space and budget.
        
        Args:
            parameter_space: The parameter space to optimize
            budget: Number of evaluations budget
            
        Returns:
            Recommended method name
        """
        n_params = len(parameter_space.parameters)
        n_continuous = sum(1 for p in parameter_space.parameters 
                          if p.param_type.value == "continuous")
        
        # Estimate grid size
        grid_size = 1
        for p in parameter_space.parameters:
            if p.param_type.value == "continuous":
                grid_size *= 5
            elif p.param_type.value == "discrete":
                grid_size *= min(10, p.max_value - p.min_value + 1)
            else:
                grid_size *= len(p.choices) if p.choices else 2
        
        # Recommendation logic
        if grid_size <= budget:
            return "grid"  # Grid search if exhaustive search is feasible
        elif n_continuous > n_params // 2 and OPTUNA_AVAILABLE:
            return "optuna"  # Bayesian for many continuous params
        elif budget < 50:
            return "lhs"  # Latin Hypercube for small budgets
        elif OPTUNA_AVAILABLE:
            return "optuna"  # Default to Optuna if available
        else:
            return "random"  # Fallback to random


# NOTE: create_backtest_eval_function was removed — it was an unused template.
# Use create_backtest_evaluator() from src.optimization.backtest_adapter instead.
