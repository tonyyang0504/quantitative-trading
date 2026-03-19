"""
Grid Search and Random Search Optimizers

Simple but effective optimization algorithms:
- Grid Search: Exhaustive search over parameter grid
- Random Search: Random sampling from parameter space
"""

import itertools
import random
from datetime import datetime
from typing import Any, Callable, Dict, Iterator, List, Optional, Tuple

from .base_optimizer import BaseOptimizer, OptimizationConfig, OptimizationSummary
from .parameter_space import ParameterSpace, Parameter, ParameterType
from .objective_functions import ObjectiveFunction, OptimizationResult


class GridSearchOptimizer(BaseOptimizer):
    """
    Grid Search Optimizer.
    
    Exhaustively searches through a grid of parameter combinations.
    Best for small parameter spaces with discrete/categorical parameters.
    
    Note: Grid size grows exponentially with number of parameters!
    """
    
    def __init__(
        self,
        parameter_space: ParameterSpace,
        objective: ObjectiveFunction = None,
        eval_function: Callable[[Dict[str, Any]], OptimizationResult] = None,
        config: OptimizationConfig = None,
        n_grid_points: int = 5
    ):
        """
        Initialize Grid Search optimizer.
        
        Args:
            parameter_space: Parameter space to search
            objective: Objective function to optimize
            eval_function: Function that evaluates parameters
            config: Optimization configuration
            n_grid_points: Number of grid points for continuous parameters
        """
        super().__init__(parameter_space, objective, eval_function, config)
        self.n_grid_points = n_grid_points
    
    def _generate_grid_values(self, param: Parameter) -> List[Any]:
        """Generate grid values for a single parameter."""
        if param.param_type == ParameterType.CONTINUOUS:
            if param.step is not None:
                # Use step to generate values
                values = []
                v = param.min_value
                while v <= param.max_value:
                    values.append(round(v, 10))  # Avoid floating point issues
                    v += param.step
                return values
            else:
                # Use n_grid_points
                step = (param.max_value - param.min_value) / (self.n_grid_points - 1)
                return [param.min_value + i * step for i in range(self.n_grid_points)]
        
        elif param.param_type == ParameterType.DISCRETE:
            step = param.step or 1
            values = []
            v = int(param.min_value)
            while v <= param.max_value:
                values.append(v)
                v += step
            return values
        
        elif param.param_type in (ParameterType.CATEGORICAL, ParameterType.BOOLEAN):
            return param.choices
        
        return [param.default]
    
    def _generate_grid(self) -> Iterator[Dict[str, Any]]:
        """Generate all parameter combinations in the grid."""
        param_names = []
        param_values = []
        
        for param in self.parameter_space.parameters:
            param_names.append(param.name)
            param_values.append(self._generate_grid_values(param))
        
        # Calculate total grid size
        total_combinations = 1
        for values in param_values:
            total_combinations *= len(values)
        
        self.logger.info(f"Grid search: {total_combinations} total combinations")
        
        for combination in itertools.product(*param_values):
            yield dict(zip(param_names, combination))
    
    def optimize(self) -> OptimizationSummary:
        """
        Run grid search optimization.
        
        Returns:
            OptimizationSummary with best parameters found
        """
        self.reset()
        self.start_time = datetime.now()
        
        self.logger.info("Starting Grid Search optimization...")
        
        for params in self._generate_grid():
            # Check timeout
            if self._check_timeout():
                self.logger.warning("Grid search stopped due to timeout")
                break
            
            # Check max trials
            if self.config.n_trials and self.n_trials_completed >= self.config.n_trials:
                self.logger.info(f"Reached max trials limit: {self.config.n_trials}")
                break
            
            try:
                self.evaluate(params)
            except Exception as e:
                self.logger.warning(f"Trial failed: {e}")
                continue
        
        summary = self._create_summary()
        
        if self.config.verbose:
            summary.print_summary()
        
        return summary
    
    def estimate_grid_size(self) -> int:
        """Estimate total number of grid combinations."""
        total = 1
        for param in self.parameter_space.parameters:
            values = self._generate_grid_values(param)
            total *= len(values)
        return total


class RandomSearchOptimizer(BaseOptimizer):
    """
    Random Search Optimizer.
    
    Randomly samples parameter combinations from the search space.
    Often more efficient than grid search for high-dimensional spaces.
    """
    
    def __init__(
        self,
        parameter_space: ParameterSpace,
        objective: ObjectiveFunction = None,
        eval_function: Callable[[Dict[str, Any]], OptimizationResult] = None,
        config: OptimizationConfig = None
    ):
        """
        Initialize Random Search optimizer.
        
        Args:
            parameter_space: Parameter space to search
            objective: Objective function to optimize
            eval_function: Function that evaluates parameters
            config: Optimization configuration
        """
        super().__init__(parameter_space, objective, eval_function, config)
        self.rng = random.Random(config.seed if config else None)
    
    def optimize(self) -> OptimizationSummary:
        """
        Run random search optimization.
        
        Returns:
            OptimizationSummary with best parameters found
        """
        self.reset()
        self.start_time = datetime.now()
        
        n_trials = self.config.n_trials or 100
        no_improvement_count = 0
        
        self.logger.info(f"Starting Random Search optimization ({n_trials} trials)...")
        
        for i in range(n_trials):
            # Check timeout
            if self._check_timeout():
                self.logger.warning("Random search stopped due to timeout")
                break
            
            # Check early stopping
            if self.config.early_stopping_rounds:
                if no_improvement_count >= self.config.early_stopping_rounds:
                    self.logger.info(
                        f"Early stopping: no improvement for {self.config.early_stopping_rounds} rounds"
                    )
                    break
            
            # Sample parameters
            params = self.sample_parameters(self.rng)
            
            try:
                old_best = self.best_value
                self.evaluate(params)
                
                # Track improvement
                if self.objective.is_better(self.best_value, old_best):
                    no_improvement_count = 0
                else:
                    no_improvement_count += 1
                    
            except Exception as e:
                self.logger.warning(f"Trial {i+1} failed: {e}")
                no_improvement_count += 1
                continue
        
        summary = self._create_summary()
        
        if self.config.verbose:
            summary.print_summary()
        
        return summary


class LatinHypercubeOptimizer(BaseOptimizer):
    """
    Latin Hypercube Sampling Optimizer.
    
    A more sophisticated random sampling that ensures better coverage
    of the parameter space than pure random sampling.
    """
    
    def __init__(
        self,
        parameter_space: ParameterSpace,
        objective: ObjectiveFunction = None,
        eval_function: Callable[[Dict[str, Any]], OptimizationResult] = None,
        config: OptimizationConfig = None
    ):
        super().__init__(parameter_space, objective, eval_function, config)
        self.rng = random.Random(config.seed if config else None)
    
    def _latin_hypercube_sample(self, n_samples: int) -> List[Dict[str, Any]]:
        """Generate Latin Hypercube samples."""
        n_params = len(self.parameter_space.parameters)
        
        # Generate Latin Hypercube intervals
        intervals = []
        for _ in range(n_params):
            perm = list(range(n_samples))
            self.rng.shuffle(perm)
            intervals.append(perm)
        
        samples = []
        for i in range(n_samples):
            params = {}
            for j, param in enumerate(self.parameter_space.parameters):
                # Get the interval for this sample
                interval_idx = intervals[j][i]
                
                if param.param_type == ParameterType.CONTINUOUS:
                    # Sample within the interval
                    interval_size = (param.max_value - param.min_value) / n_samples
                    low = param.min_value + interval_idx * interval_size
                    high = low + interval_size
                    
                    if param.log_scale:
                        import math
                        log_low = math.log(max(low, 1e-10))
                        log_high = math.log(max(high, 1e-10))
                        params[param.name] = math.exp(self.rng.uniform(log_low, log_high))
                    else:
                        params[param.name] = self.rng.uniform(low, high)
                
                elif param.param_type == ParameterType.DISCRETE:
                    # Map interval to discrete values
                    range_size = param.max_value - param.min_value + 1
                    interval_size = range_size / n_samples
                    value = int(param.min_value + interval_idx * interval_size)
                    params[param.name] = max(param.min_value, min(param.max_value, value))
                
                elif param.param_type in (ParameterType.CATEGORICAL, ParameterType.BOOLEAN):
                    # Cycle through choices based on interval
                    choice_idx = interval_idx % len(param.choices)
                    params[param.name] = param.choices[choice_idx]
            
            samples.append(params)
        
        return samples
    
    def optimize(self) -> OptimizationSummary:
        """
        Run Latin Hypercube optimization.
        
        Returns:
            OptimizationSummary with best parameters found
        """
        self.reset()
        self.start_time = datetime.now()
        
        n_trials = self.config.n_trials or 100
        
        self.logger.info(f"Starting Latin Hypercube optimization ({n_trials} trials)...")
        
        # Generate all samples upfront
        samples = self._latin_hypercube_sample(n_trials)
        
        for i, params in enumerate(samples):
            # Check timeout
            if self._check_timeout():
                self.logger.warning("Optimization stopped due to timeout")
                break
            
            try:
                self.evaluate(params)
            except Exception as e:
                self.logger.warning(f"Trial {i+1} failed: {e}")
                continue
        
        summary = self._create_summary()
        
        if self.config.verbose:
            summary.print_summary()
        
        return summary
