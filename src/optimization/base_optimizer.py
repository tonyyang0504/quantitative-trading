"""
Base Optimizer Class

Abstract base class for all optimization algorithms.
Provides common interface and utilities.
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Tuple
import json
import logging
import time
import numpy as np

from .parameter_space import ParameterSpace, Parameter, ParameterType
from .objective_functions import ObjectiveFunction, OptimizationResult, get_default_objective


class NumpyJSONEncoder(json.JSONEncoder):
    """Custom JSON encoder that handles numpy types."""
    def default(self, obj):
        if isinstance(obj, np.integer):
            return int(obj)
        elif isinstance(obj, np.floating):
            return float(obj)
        elif isinstance(obj, np.ndarray):
            return obj.tolist()
        elif isinstance(obj, np.bool_):
            return bool(obj)
        elif isinstance(obj, (np.str_, np.bytes_)):
            return str(obj)
        return super().default(obj)


@dataclass
class OptimizationConfig:
    """Configuration for optimization run."""
    n_trials: int = 100  # Number of trials/iterations
    n_jobs: int = 1  # Parallel jobs (-1 for all cores)
    timeout: Optional[float] = None  # Max time in seconds
    seed: Optional[int] = None  # Random seed for reproducibility
    early_stopping_rounds: Optional[int] = None  # Stop if no improvement
    verbose: bool = True
    save_all_trials: bool = False  # Save results of all trials
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'n_trials': self.n_trials,
            'n_jobs': self.n_jobs,
            'timeout': self.timeout,
            'seed': self.seed,
            'early_stopping_rounds': self.early_stopping_rounds,
            'verbose': self.verbose,
            'save_all_trials': self.save_all_trials
        }


@dataclass
class TrialResult:
    """Result of a single optimization trial."""
    trial_number: int
    parameters: Dict[str, Any]
    objective_value: float
    metrics: Dict[str, float]
    duration_seconds: float
    is_best: bool = False
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'trial_number': self.trial_number,
            'parameters': self.parameters,
            'objective_value': self.objective_value,
            'metrics': self.metrics,
            'duration_seconds': self.duration_seconds,
            'is_best': self.is_best
        }


@dataclass
class OptimizationSummary:
    """Summary of complete optimization run."""
    best_parameters: Dict[str, Any]
    best_objective_value: float
    best_metrics: Dict[str, float]
    n_trials_completed: int
    total_duration_seconds: float
    objective_name: str
    parameter_space: ParameterSpace
    all_trials: List[TrialResult] = field(default_factory=list)
    start_time: str = ""
    end_time: str = ""
    optimizer_type: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'best_parameters': self.best_parameters,
            'best_objective_value': self.best_objective_value,
            'best_metrics': self.best_metrics,
            'n_trials_completed': self.n_trials_completed,
            'total_duration_seconds': self.total_duration_seconds,
            'objective_name': self.objective_name,
            'parameter_space': self.parameter_space.to_dict(),
            'all_trials': [t.to_dict() for t in self.all_trials] if self.all_trials else [],
            'start_time': self.start_time,
            'end_time': self.end_time,
            'optimizer_type': self.optimizer_type
        }
    
    def save(self, filepath: str) -> None:
        """Save optimization summary to JSON file."""
        with open(filepath, 'w') as f:
            json.dump(self.to_dict(), f, indent=2, cls=NumpyJSONEncoder)
    
    def print_summary(self) -> None:
        """Print a formatted summary."""
        print("\n" + "=" * 60)
        print("OPTIMIZATION SUMMARY")
        print("=" * 60)
        print(f"Optimizer: {self.optimizer_type}")
        print(f"Objective: {self.objective_name}")
        print(f"Trials Completed: {self.n_trials_completed}")
        print(f"Total Duration: {self.total_duration_seconds:.1f} seconds")
        print(f"\nBest Objective Value: {self.best_objective_value:.6f}")
        print("\nBest Parameters:")
        for name, value in self.best_parameters.items():
            print(f"  {name}: {value}")
        print("\nBest Metrics:")
        for name, value in self.best_metrics.items():
            if isinstance(value, float):
                print(f"  {name}: {value:.6f}")
            else:
                print(f"  {name}: {value}")
        print("=" * 60)


class BaseOptimizer(ABC):
    """
    Abstract base class for parameter optimizers.
    
    All optimization algorithms should inherit from this class
    and implement the optimize() method.
    """
    
    def __init__(
        self,
        parameter_space: ParameterSpace,
        objective: ObjectiveFunction = None,
        eval_function: Callable[[Dict[str, Any]], OptimizationResult] = None,
        config: OptimizationConfig = None,
        logger: logging.Logger = None
    ):
        """
        Initialize the optimizer.
        
        Args:
            parameter_space: Parameter space to search
            objective: Objective function to optimize
            eval_function: Function that evaluates parameters and returns result
            config: Optimization configuration
            logger: Logger instance
        """
        self.parameter_space = parameter_space
        self.objective = objective or get_default_objective()
        self.eval_function = eval_function
        self.config = config or OptimizationConfig()
        self.logger = logger or logging.getLogger(__name__)
        
        # State
        self.best_params: Optional[Dict[str, Any]] = None
        self.best_value: float = self.objective.worst_value()
        self.best_result: Optional[OptimizationResult] = None
        self.trials: List[TrialResult] = []
        self.n_trials_completed: int = 0
        self.start_time: Optional[datetime] = None
        self.end_time: Optional[datetime] = None
    
    @abstractmethod
    def optimize(self) -> OptimizationSummary:
        """
        Run the optimization process.
        
        Returns:
            OptimizationSummary with best parameters and metrics
        """
        pass
    
    def set_eval_function(self, func: Callable[[Dict[str, Any]], OptimizationResult]) -> None:
        """Set the evaluation function."""
        self.eval_function = func
    
    def evaluate(self, params: Dict[str, Any]) -> Tuple[float, OptimizationResult]:
        """
        Evaluate a set of parameters.
        
        Args:
            params: Parameters to evaluate
            
        Returns:
            Tuple of (objective_value, OptimizationResult)
        """
        if self.eval_function is None:
            raise ValueError("Evaluation function not set. Use set_eval_function() first.")
        
        start_time = time.time()
        result = self.eval_function(params)
        duration = time.time() - start_time
        
        objective_value = self.objective.calculate(result)
        
        # Track trial
        is_best = self.objective.is_better(objective_value, self.best_value)
        trial = TrialResult(
            trial_number=self.n_trials_completed + 1,
            parameters=params.copy(),
            objective_value=objective_value,
            metrics=result.metrics.copy(),
            duration_seconds=duration,
            is_best=is_best
        )
        
        if self.config.save_all_trials:
            self.trials.append(trial)
        
        # Update best if improved
        if is_best:
            self.best_params = params.copy()
            self.best_value = objective_value
            self.best_result = result
            
            if self.config.verbose:
                self.logger.info(
                    f"Trial {trial.trial_number}: New best! "
                    f"Objective={objective_value:.6f}, "
                    f"Params={self._format_params(params)}"
                )
        elif self.config.verbose and self.n_trials_completed % 10 == 0:
            self.logger.info(f"Trial {trial.trial_number}: Objective={objective_value:.6f}")
        
        self.n_trials_completed += 1
        return objective_value, result
    
    def _format_params(self, params: Dict[str, Any], max_params: int = 5) -> str:
        """Format parameters for logging."""
        items = list(params.items())[:max_params]
        formatted = ", ".join(f"{k}={v:.4f}" if isinstance(v, float) else f"{k}={v}" 
                              for k, v in items)
        if len(params) > max_params:
            formatted += f", ... (+{len(params) - max_params} more)"
        return f"{{{formatted}}}"
    
    def _check_timeout(self) -> bool:
        """Check if optimization should stop due to timeout."""
        if self.config.timeout is None or self.start_time is None:
            return False
        elapsed = (datetime.now() - self.start_time).total_seconds()
        return elapsed >= self.config.timeout
    
    def _create_summary(self) -> OptimizationSummary:
        """Create optimization summary from current state."""
        self.end_time = datetime.now()
        
        return OptimizationSummary(
            best_parameters=self.best_params or {},
            best_objective_value=self.best_value,
            best_metrics=self.best_result.metrics if self.best_result else {},
            n_trials_completed=self.n_trials_completed,
            total_duration_seconds=(self.end_time - self.start_time).total_seconds() if self.start_time else 0,
            objective_name=self.objective.name,
            parameter_space=self.parameter_space,
            all_trials=self.trials if self.config.save_all_trials else [],
            start_time=self.start_time.isoformat() if self.start_time else "",
            end_time=self.end_time.isoformat() if self.end_time else "",
            optimizer_type=self.__class__.__name__
        )
    
    def sample_parameter(self, param: Parameter, rng=None) -> Any:
        """
        Sample a value for a parameter.
        
        Args:
            param: Parameter definition
            rng: Random number generator (optional)
            
        Returns:
            Sampled value
        """
        import random
        rng = rng or random
        
        if param.param_type == ParameterType.CONTINUOUS:
            if param.log_scale:
                import math
                log_min = math.log(param.min_value)
                log_max = math.log(param.max_value)
                return math.exp(rng.uniform(log_min, log_max))
            return rng.uniform(param.min_value, param.max_value)
        
        elif param.param_type == ParameterType.DISCRETE:
            return rng.randint(int(param.min_value), int(param.max_value))
        
        elif param.param_type in (ParameterType.CATEGORICAL, ParameterType.BOOLEAN):
            return rng.choice(param.choices)
        
        return param.default
    
    def sample_parameters(self, rng=None) -> Dict[str, Any]:
        """
        Sample a complete set of parameters.
        
        Returns:
            Dictionary of parameter values
        """
        return {p.name: self.sample_parameter(p, rng) for p in self.parameter_space.parameters}
    
    def reset(self) -> None:
        """Reset optimizer state."""
        self.best_params = None
        self.best_value = self.objective.worst_value()
        self.best_result = None
        self.trials = []
        self.n_trials_completed = 0
        self.start_time = None
        self.end_time = None
