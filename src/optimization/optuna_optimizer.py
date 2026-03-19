"""
Optuna-based Bayesian Optimization

Uses Optuna library for efficient hyperparameter optimization.
Supports TPE (Tree-structured Parzen Estimator), CMA-ES, and other samplers.
"""

import logging
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from .base_optimizer import BaseOptimizer, OptimizationConfig, OptimizationSummary
from .parameter_space import ParameterSpace, Parameter, ParameterType
from .objective_functions import ObjectiveFunction, OptimizationResult

# Try to import optuna
try:
    import optuna
    from optuna.samplers import TPESampler, CmaEsSampler, RandomSampler
    from optuna.pruners import MedianPruner, HyperbandPruner
    OPTUNA_AVAILABLE = True
except ImportError:
    OPTUNA_AVAILABLE = False
    optuna = None
    TPESampler = None
    CmaEsSampler = None
    RandomSampler = None
    MedianPruner = None
    HyperbandPruner = None


# Placeholder classes when Optuna is not available
class _OptunaNotAvailable:
    """Placeholder class when Optuna is not installed."""
    
    def __init__(self, *args, **kwargs):
        raise ImportError(
            "Optuna is not installed. Install it with: pip install optuna"
        )


# Define the actual classes only if Optuna is available
if OPTUNA_AVAILABLE:
    class OptunaOptimizer(BaseOptimizer):
        """
        Optuna-based Bayesian Optimizer.
        
        Uses Tree-structured Parzen Estimator (TPE) by default for efficient
        exploration of the parameter space. Much more sample-efficient than
        random search for expensive objective functions.
        
        Requires: pip install optuna
        """
        
        def __init__(
            self,
            parameter_space: ParameterSpace,
            objective: ObjectiveFunction = None,
            eval_function: Callable[[Dict[str, Any]], OptimizationResult] = None,
            config: OptimizationConfig = None,
            sampler: str = "tpe",
            pruner: str = None,
            study_name: str = None,
            storage: str = None
        ):
            """
            Initialize Optuna optimizer.
            
            Args:
                parameter_space: Parameter space to search
                objective: Objective function to optimize
                eval_function: Function that evaluates parameters
                config: Optimization configuration
                sampler: Sampler type ("tpe", "cmaes", "random")
                pruner: Pruner type ("median", "hyperband", None)
                study_name: Name for the Optuna study
                storage: Storage URL for study persistence (e.g., "sqlite:///study.db")
            """
            super().__init__(parameter_space, objective, eval_function, config)
            
            self.sampler_type = sampler
            self.pruner_type = pruner
            self.study_name = study_name or f"optimization_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            self.storage = storage
            
            self.study = None
        
        def _create_sampler(self):
            """Create Optuna sampler based on configuration."""
            seed = self.config.seed
            
            if self.sampler_type == "tpe":
                return TPESampler(seed=seed, multivariate=True)
            elif self.sampler_type == "cmaes":
                return CmaEsSampler(seed=seed)
            elif self.sampler_type == "random":
                return RandomSampler(seed=seed)
            else:
                self.logger.warning(f"Unknown sampler '{self.sampler_type}', using TPE")
                return TPESampler(seed=seed)
        
        def _create_pruner(self):
            """Create Optuna pruner based on configuration."""
            if self.pruner_type is None:
                return None
            elif self.pruner_type == "median":
                return MedianPruner()
            elif self.pruner_type == "hyperband":
                return HyperbandPruner()
            else:
                self.logger.warning(f"Unknown pruner '{self.pruner_type}', using none")
                return None
        
        def _suggest_parameter(self, trial, param: Parameter) -> Any:
            """Suggest a parameter value using Optuna trial."""
            if param.param_type == ParameterType.CONTINUOUS:
                if param.log_scale:
                    return trial.suggest_float(
                        param.name,
                        param.min_value,
                        param.max_value,
                        log=True
                    )
                elif param.step:
                    return trial.suggest_float(
                        param.name,
                        param.min_value,
                        param.max_value,
                        step=param.step
                    )
                else:
                    return trial.suggest_float(
                        param.name,
                        param.min_value,
                        param.max_value
                    )
            
            elif param.param_type == ParameterType.DISCRETE:
                step = param.step or 1
                return trial.suggest_int(
                    param.name,
                    int(param.min_value),
                    int(param.max_value),
                    step=int(step)
                )
            
            elif param.param_type == ParameterType.CATEGORICAL:
                return trial.suggest_categorical(param.name, param.choices)
            
            elif param.param_type == ParameterType.BOOLEAN:
                return trial.suggest_categorical(param.name, [True, False])
            
            return param.default
        
        def _objective_wrapper(self, trial) -> float:
            """Wrapper to convert Optuna trial to our optimization framework."""
            # Suggest all parameters
            params = {}
            for param in self.parameter_space.parameters:
                params[param.name] = self._suggest_parameter(trial, param)
            
            # Evaluate
            try:
                objective_value, result = self.evaluate(params)
                
                # Store metrics as trial attributes for later analysis
                for name, value in result.metrics.items():
                    if isinstance(value, (int, float)):
                        trial.set_user_attr(name, value)
                
                # For minimization objectives, Optuna needs the actual value
                # (Optuna minimizes by default, we handle direction in study creation)
                return objective_value
                
            except Exception as e:
                self.logger.warning(f"Trial failed: {e}")
                raise optuna.TrialPruned()
        
        def optimize(self) -> OptimizationSummary:
            """
            Run Optuna optimization.
            
            Returns:
                OptimizationSummary with best parameters found
            """
            self.reset()
            self.start_time = datetime.now()
            
            # Determine optimization direction
            direction = "maximize" if self.objective.direction == "maximize" else "minimize"
            
            # Create study
            sampler = self._create_sampler()
            pruner = self._create_pruner()
            
            self.study = optuna.create_study(
                study_name=self.study_name,
                storage=self.storage,
                direction=direction,
                sampler=sampler,
                pruner=pruner,
                load_if_exists=True
            )
            
            # Set verbosity
            if not self.config.verbose:
                optuna.logging.set_verbosity(optuna.logging.WARNING)
            else:
                optuna.logging.set_verbosity(optuna.logging.INFO)
            
            n_trials = self.config.n_trials or 100
            
            self.logger.info(
                f"Starting Optuna optimization ({n_trials} trials, sampler={self.sampler_type})..."
            )
            
            # Run optimization
            self.study.optimize(
                self._objective_wrapper,
                n_trials=n_trials,
                timeout=self.config.timeout,
                n_jobs=self.config.n_jobs,
                catch=(Exception,),
                show_progress_bar=self.config.verbose
            )
            
            # Extract best results
            if self.study.best_trial:
                self.best_params = self.study.best_params
                self.best_value = self.study.best_value
            
            summary = self._create_summary()
            
            if self.config.verbose:
                summary.print_summary()
                self._print_optuna_stats()
            
            return summary
        
        def _print_optuna_stats(self) -> None:
            """Print additional Optuna-specific statistics."""
            if self.study is None:
                return
            
            print("\n--- Optuna Statistics ---")
            print(f"Number of finished trials: {len(self.study.trials)}")
            
            # Parameter importance (if enough trials)
            if len(self.study.trials) >= 10:
                try:
                    importance = optuna.importance.get_param_importances(self.study)
                    print("\nParameter Importance:")
                    for name, imp in sorted(importance.items(), key=lambda x: -x[1])[:10]:
                        print(f"  {name}: {imp:.4f}")
                except Exception:
                    pass  # Importance calculation may fail for some samplers
        
        def get_study(self):
            """Get the Optuna study object for further analysis."""
            return self.study
        
        def plot_optimization_history(self):
            """Plot optimization history (requires matplotlib)."""
            if self.study is None:
                raise ValueError("No study available. Run optimize() first.")
            
            try:
                return optuna.visualization.plot_optimization_history(self.study)
            except ImportError:
                self.logger.warning("Visualization requires plotly: pip install plotly")
                return None
        
        def plot_param_importances(self):
            """Plot parameter importances (requires matplotlib)."""
            if self.study is None:
                raise ValueError("No study available. Run optimize() first.")
            
            try:
                return optuna.visualization.plot_param_importances(self.study)
            except ImportError:
                self.logger.warning("Visualization requires plotly: pip install plotly")
                return None
        
        def plot_parallel_coordinate(self):
            """Plot parallel coordinate (requires matplotlib)."""
            if self.study is None:
                raise ValueError("No study available. Run optimize() first.")
            
            try:
                return optuna.visualization.plot_parallel_coordinate(self.study)
            except ImportError:
                self.logger.warning("Visualization requires plotly: pip install plotly")
                return None


    class MultiObjectiveOptunaOptimizer(BaseOptimizer):
        """
        Multi-objective Optuna Optimizer.
        
        Optimizes multiple objectives simultaneously using NSGA-II.
        Returns a Pareto front of non-dominated solutions.
        
        Requires: pip install optuna
        """
        
        def __init__(
            self,
            parameter_space: ParameterSpace,
            objectives: list,  # List of ObjectiveFunctions
            eval_function: Callable[[Dict[str, Any]], OptimizationResult] = None,
            config: OptimizationConfig = None,
            study_name: str = None
        ):
            super().__init__(parameter_space, objectives[0] if objectives else None, 
                            eval_function, config)
            self.objectives = objectives
            self.study_name = study_name or f"multi_opt_{datetime.now().strftime('%Y%m%d_%H%M%S')}"
            self.study = None
        
        def _objective_wrapper(self, trial) -> tuple:
            """Wrapper for multi-objective optimization."""
            params = {}
            for param in self.parameter_space.parameters:
                if param.param_type == ParameterType.CONTINUOUS:
                    params[param.name] = trial.suggest_float(
                        param.name, param.min_value, param.max_value
                    )
                elif param.param_type == ParameterType.DISCRETE:
                    params[param.name] = trial.suggest_int(
                        param.name, int(param.min_value), int(param.max_value)
                    )
                elif param.param_type in (ParameterType.CATEGORICAL, ParameterType.BOOLEAN):
                    params[param.name] = trial.suggest_categorical(param.name, param.choices)
            
            try:
                result = self.eval_function(params)
                
                # Calculate all objectives
                values = []
                for obj in self.objectives:
                    value = obj.calculate(result)
                    # Convert to minimization (Optuna multi-objective minimizes)
                    if obj.direction == "maximize":
                        value = -value
                    values.append(value)
                
                return tuple(values)
                
            except Exception as e:
                self.logger.warning(f"Trial failed: {e}")
                raise optuna.TrialPruned()
        
        def optimize(self) -> OptimizationSummary:
            """Run multi-objective optimization."""
            self.reset()
            self.start_time = datetime.now()
            
            # All objectives are minimized in Optuna multi-objective
            directions = ["minimize"] * len(self.objectives)
            
            self.study = optuna.create_study(
                study_name=self.study_name,
                directions=directions,
                sampler=optuna.samplers.NSGAIISampler(seed=self.config.seed)
            )
            
            n_trials = self.config.n_trials or 100
            
            self.logger.info(f"Starting Multi-objective optimization ({n_trials} trials)...")
            
            self.study.optimize(
                self._objective_wrapper,
                n_trials=n_trials,
                timeout=self.config.timeout,
                n_jobs=self.config.n_jobs
            )
            
            # Get Pareto front
            best_trials = self.study.best_trials
            if best_trials:
                # Use first Pareto-optimal solution as "best"
                self.best_params = best_trials[0].params
                self.best_value = best_trials[0].values[0]
            
            summary = self._create_summary()
            
            if self.config.verbose:
                print(f"\nFound {len(best_trials)} Pareto-optimal solutions")
                summary.print_summary()
            
            return summary
        
        def get_pareto_front(self) -> list:
            """Get all Pareto-optimal solutions."""
            if self.study is None:
                return []
            return self.study.best_trials

else:
    # Optuna not available - use placeholder classes
    OptunaOptimizer = _OptunaNotAvailable
    MultiObjectiveOptunaOptimizer = _OptunaNotAvailable
