"""
Walk-Forward Optimization

Implements walk-forward optimization to prevent overfitting.
Trains on historical data and validates on out-of-sample data,
then rolls forward.
"""

import logging
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple
import json

from .parameter_optimizer import ParameterOptimizer
from .parameter_space import ParameterSpace
from .objective_functions import ObjectiveFunction, OptimizationResult, get_default_objective
from .base_optimizer import OptimizationConfig, OptimizationSummary


@dataclass
class WalkForwardWindow:
    """A single walk-forward window."""
    window_id: int
    train_files: List[str]
    test_files: List[str]
    train_start: str = ""
    train_end: str = ""
    test_start: str = ""
    test_end: str = ""
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'window_id': self.window_id,
            'train_files': self.train_files,
            'test_files': self.test_files,
            'train_start': self.train_start,
            'train_end': self.train_end,
            'test_start': self.test_start,
            'test_end': self.test_end
        }


@dataclass
class WalkForwardResult:
    """Result from a single walk-forward window."""
    window: WalkForwardWindow
    optimized_params: Dict[str, Any]
    train_metrics: Dict[str, float]
    test_metrics: Dict[str, float]
    train_objective: float
    test_objective: float
    optimization_duration: float
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'window': self.window.to_dict(),
            'optimized_params': self.optimized_params,
            'train_metrics': self.train_metrics,
            'test_metrics': self.test_metrics,
            'train_objective': self.train_objective,
            'test_objective': self.test_objective,
            'optimization_duration': self.optimization_duration
        }


@dataclass
class WalkForwardSummary:
    """Summary of complete walk-forward optimization."""
    windows: List[WalkForwardResult] = field(default_factory=list)
    avg_train_objective: float = 0.0
    avg_test_objective: float = 0.0
    robustness_ratio: float = 0.0  # test/train performance ratio
    consistent_params: Dict[str, Any] = field(default_factory=dict)
    total_duration: float = 0.0
    
    def to_dict(self) -> Dict[str, Any]:
        return {
            'windows': [w.to_dict() for w in self.windows],
            'avg_train_objective': self.avg_train_objective,
            'avg_test_objective': self.avg_test_objective,
            'robustness_ratio': self.robustness_ratio,
            'consistent_params': self.consistent_params,
            'total_duration': self.total_duration
        }
    
    def save(self, filepath: str) -> None:
        """Save to JSON file."""
        with open(filepath, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    def print_summary(self) -> None:
        """Print formatted summary."""
        print("\n" + "=" * 70)
        print("WALK-FORWARD OPTIMIZATION SUMMARY")
        print("=" * 70)
        print(f"Total Windows: {len(self.windows)}")
        print(f"Total Duration: {self.total_duration:.1f} seconds")
        print(f"\nAverage Train Objective: {self.avg_train_objective:.6f}")
        print(f"Average Test Objective:  {self.avg_test_objective:.6f}")
        print(f"Robustness Ratio (Test/Train): {self.robustness_ratio:.2%}")
        
        if self.robustness_ratio >= 0.8:
            print("✓ Good robustness: Strategy generalizes well")
        elif self.robustness_ratio >= 0.5:
            print("⚠ Moderate robustness: Some overfitting detected")
        else:
            print("✗ Poor robustness: Significant overfitting detected")
        
        print("\nMost Consistent Parameters:")
        for name, value in list(self.consistent_params.items())[:10]:
            print(f"  {name}: {value}")
        
        print("\nPer-Window Results:")
        for wf in self.windows:
            print(f"  Window {wf.window.window_id}: "
                  f"Train={wf.train_objective:.4f}, "
                  f"Test={wf.test_objective:.4f}, "
                  f"Ratio={wf.test_objective/max(wf.train_objective, 0.0001):.2%}")
        print("=" * 70)


class WalkForwardOptimizer:
    """
    Walk-Forward Optimizer.
    
    Performs rolling optimization:
    1. Split data into windows
    2. For each window: optimize on train, validate on test
    3. Roll forward and repeat
    4. Aggregate results to assess robustness
    
    This helps prevent overfitting by ensuring parameters work on
    out-of-sample data.
    """
    
    def __init__(
        self,
        parameter_space: ParameterSpace,
        objective: ObjectiveFunction = None,
        train_eval_function: Callable[[Dict[str, Any], List[str]], OptimizationResult] = None,
        test_eval_function: Callable[[Dict[str, Any], List[str]], OptimizationResult] = None,
        optimization_method: str = "optuna",
        n_trials_per_window: int = 50,
        logger: logging.Logger = None
    ):
        """
        Initialize Walk-Forward Optimizer.
        
        Args:
            parameter_space: Parameter space to optimize
            objective: Objective function
            train_eval_function: Function to evaluate params on train data
                Signature: (params, file_list) -> OptimizationResult
            test_eval_function: Function to evaluate params on test data
                Signature: (params, file_list) -> OptimizationResult
            optimization_method: Method for inner optimization
            n_trials_per_window: Number of trials per window
            logger: Logger instance
        """
        self.parameter_space = parameter_space
        self.objective = objective or get_default_objective()
        self.train_eval_function = train_eval_function
        self.test_eval_function = test_eval_function
        self.optimization_method = optimization_method
        self.n_trials_per_window = n_trials_per_window
        self.logger = logger or logging.getLogger(__name__)
    
    def create_windows(
        self,
        data_files: List[str],
        n_windows: int = 5,
        train_ratio: float = 0.7
    ) -> List[WalkForwardWindow]:
        """
        Create walk-forward windows from data files.
        
        Args:
            data_files: List of data file paths (should be chronologically ordered)
            n_windows: Number of walk-forward windows
            train_ratio: Ratio of train to total in each window
            
        Returns:
            List of WalkForwardWindow objects
        """
        n_files = len(data_files)
        if n_files < n_windows * 2:
            raise ValueError(f"Need at least {n_windows * 2} files for {n_windows} windows")
        
        windows = []
        
        # Calculate window size with overlap
        files_per_window = n_files // n_windows
        step_size = max(1, files_per_window // 2)  # 50% overlap
        
        for i in range(n_windows):
            start_idx = i * step_size
            end_idx = min(start_idx + files_per_window, n_files)
            
            if end_idx - start_idx < 2:
                break
            
            window_files = data_files[start_idx:end_idx]
            split_point = int(len(window_files) * train_ratio)
            
            train_files = window_files[:split_point]
            test_files = window_files[split_point:]
            
            if not train_files or not test_files:
                continue
            
            windows.append(WalkForwardWindow(
                window_id=i + 1,
                train_files=train_files,
                test_files=test_files
            ))
        
        return windows
    
    def create_anchored_windows(
        self,
        data_files: List[str],
        n_windows: int = 5,
        expanding: bool = True
    ) -> List[WalkForwardWindow]:
        """
        Create anchored walk-forward windows.
        
        In anchored mode, training always starts from the beginning
        and test window rolls forward.
        
        Args:
            data_files: List of data file paths
            n_windows: Number of windows
            expanding: If True, training expands; if False, it's fixed
            
        Returns:
            List of WalkForwardWindow objects
        """
        n_files = len(data_files)
        test_size = n_files // (n_windows + 1)
        
        windows = []
        
        for i in range(n_windows):
            test_start = (i + 1) * test_size
            test_end = min(test_start + test_size, n_files)
            
            if expanding:
                train_files = data_files[:test_start]
            else:
                train_start = max(0, test_start - test_size * 2)
                train_files = data_files[train_start:test_start]
            
            test_files = data_files[test_start:test_end]
            
            if train_files and test_files:
                windows.append(WalkForwardWindow(
                    window_id=i + 1,
                    train_files=train_files,
                    test_files=test_files
                ))
        
        return windows
    
    def optimize_window(self, window: WalkForwardWindow) -> WalkForwardResult:
        """
        Optimize a single walk-forward window.
        
        Args:
            window: Walk-forward window to optimize
            
        Returns:
            WalkForwardResult with train/test performance
        """
        start_time = datetime.now()
        
        self.logger.info(f"Optimizing window {window.window_id}...")
        self.logger.info(f"  Train files: {len(window.train_files)}")
        self.logger.info(f"  Test files: {len(window.test_files)}")
        
        # Create evaluation function for this window's training data
        def window_train_eval(params: Dict[str, Any]) -> OptimizationResult:
            return self.train_eval_function(params, window.train_files)
        
        # Create optimizer for this window
        config = OptimizationConfig(
            n_trials=self.n_trials_per_window,
            verbose=False,
            save_all_trials=False
        )
        
        optimizer = ParameterOptimizer(
            parameter_space=self.parameter_space,
            objective=self.objective,
            method=self.optimization_method,
            config=config
        )
        optimizer.set_eval_function(window_train_eval)
        
        # Run optimization
        opt_result = optimizer.optimize(
            n_trials=self.n_trials_per_window,
            verbose=False,
            save_results=False
        )
        
        best_params = opt_result.best_parameters
        train_metrics = opt_result.best_metrics
        train_objective = opt_result.best_objective_value
        
        # Evaluate on test data
        test_result = self.test_eval_function(best_params, window.test_files)
        test_objective = self.objective.calculate(test_result)
        test_metrics = test_result.metrics
        
        duration = (datetime.now() - start_time).total_seconds()
        
        self.logger.info(
            f"  Window {window.window_id} complete: "
            f"Train={train_objective:.4f}, Test={test_objective:.4f}"
        )
        
        return WalkForwardResult(
            window=window,
            optimized_params=best_params,
            train_metrics=train_metrics,
            test_metrics=test_metrics,
            train_objective=train_objective,
            test_objective=test_objective,
            optimization_duration=duration
        )
    
    def optimize(
        self,
        data_files: List[str],
        n_windows: int = 5,
        train_ratio: float = 0.7,
        anchored: bool = False,
        expanding: bool = True
    ) -> WalkForwardSummary:
        """
        Run complete walk-forward optimization.
        
        Args:
            data_files: List of data files (chronologically ordered)
            n_windows: Number of walk-forward windows
            train_ratio: Train/total ratio for rolling windows
            anchored: Use anchored windows
            expanding: For anchored mode, use expanding training window
            
        Returns:
            WalkForwardSummary with aggregated results
        """
        if self.train_eval_function is None or self.test_eval_function is None:
            raise ValueError("Train and test evaluation functions must be set")
        
        start_time = datetime.now()
        
        # Create windows
        if anchored:
            windows = self.create_anchored_windows(data_files, n_windows, expanding)
        else:
            windows = self.create_windows(data_files, n_windows, train_ratio)
        
        self.logger.info(f"Created {len(windows)} walk-forward windows")
        
        # Optimize each window
        results = []
        for window in windows:
            result = self.optimize_window(window)
            results.append(result)
        
        # Calculate summary statistics
        train_objectives = [r.train_objective for r in results]
        test_objectives = [r.test_objective for r in results]
        
        avg_train = sum(train_objectives) / len(train_objectives) if train_objectives else 0
        avg_test = sum(test_objectives) / len(test_objectives) if test_objectives else 0
        
        # Robustness ratio: how well does test compare to train
        # Use absolute values to handle negative objectives correctly
        if avg_train != 0:
            robustness = avg_test / abs(avg_train)
        else:
            robustness = 0
        
        # Find consistent parameters (parameters that are similar across windows)
        consistent_params = self._find_consistent_params(results)
        
        total_duration = (datetime.now() - start_time).total_seconds()
        
        summary = WalkForwardSummary(
            windows=results,
            avg_train_objective=avg_train,
            avg_test_objective=avg_test,
            robustness_ratio=robustness,
            consistent_params=consistent_params,
            total_duration=total_duration
        )
        
        summary.print_summary()
        
        return summary
    
    def _find_consistent_params(self, results: List[WalkForwardResult]) -> Dict[str, Any]:
        """
        Find parameters that are consistent across windows.
        
        For continuous parameters, returns the median.
        For categorical, returns the mode.
        """
        if not results:
            return {}
        
        import statistics
        
        # Collect all parameter values
        param_values: Dict[str, List] = {}
        for result in results:
            for name, value in result.optimized_params.items():
                if name not in param_values:
                    param_values[name] = []
                param_values[name].append(value)
        
        # Calculate consistent value for each parameter
        consistent = {}
        for name, values in param_values.items():
            if not values:
                continue
            
            # Check if numeric
            if all(isinstance(v, (int, float)) for v in values):
                consistent[name] = statistics.median(values)
            else:
                # Mode for categorical
                try:
                    consistent[name] = statistics.mode(values)
                except statistics.StatisticsError:
                    consistent[name] = values[0]
        
        return consistent
    
    def get_robust_parameters(
        self,
        summary: WalkForwardSummary,
        robustness_threshold: float = 0.7
    ) -> Optional[Dict[str, Any]]:
        """
        Get robust parameters if walk-forward results meet threshold.
        
        Args:
            summary: Walk-forward summary
            robustness_threshold: Minimum robustness ratio
            
        Returns:
            Robust parameters if threshold met, None otherwise
        """
        if summary.robustness_ratio >= robustness_threshold:
            return summary.consistent_params
        
        self.logger.warning(
            f"Robustness ratio {summary.robustness_ratio:.2%} below threshold "
            f"{robustness_threshold:.2%}. Parameters may be overfit."
        )
        return None
