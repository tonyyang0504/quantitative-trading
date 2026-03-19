"""
Objective Functions for Parameter Optimization

Defines various objective functions to optimize:
- Sharpe Ratio
- Sortino Ratio
- Total PnL
- Risk-adjusted returns
- Custom composite objectives
"""

from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Callable, Dict, List, Optional, Tuple
import numpy as np


@dataclass
class OptimizationResult:
    """Result of running a backtest with specific parameters."""
    parameters: Dict[str, Any]
    metrics: Dict[str, float]
    trades: List[Dict] = None
    detailed_trades: List[Dict] = None
    
    def get_metric(self, name: str, default: float = 0.0) -> float:
        """Get a specific metric value."""
        return self.metrics.get(name, default)


class ObjectiveFunction(ABC):
    """Base class for objective functions."""
    
    def __init__(self, name: str, direction: str = "maximize"):
        """
        Initialize objective function.
        
        Args:
            name: Name of the objective
            direction: "maximize" or "minimize"
        """
        self.name = name
        self.direction = direction
    
    @abstractmethod
    def calculate(self, result: OptimizationResult) -> float:
        """
        Calculate the objective value from optimization result.
        
        Args:
            result: OptimizationResult containing metrics
            
        Returns:
            Objective value (higher is better for maximize, lower for minimize)
        """
        pass
    
    def __call__(self, result: OptimizationResult) -> float:
        """Make the objective callable."""
        return self.calculate(result)
    
    def is_better(self, value1: float, value2: float) -> bool:
        """Check if value1 is better than value2."""
        if self.direction == "maximize":
            return value1 > value2
        return value1 < value2
    
    def worst_value(self) -> float:
        """Return the worst possible value."""
        if self.direction == "maximize":
            return float('-inf')
        return float('inf')


class SharpeRatioObjective(ObjectiveFunction):
    """Maximize Sharpe Ratio."""
    
    def __init__(self, min_trades: int = 10):
        super().__init__("sharpe_ratio", "maximize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return -100.0  # Penalize too few trades
        
        sharpe = result.get_metric('sharpe_ratio', 0.0)
        return sharpe


class SortinoRatioObjective(ObjectiveFunction):
    """Maximize Sortino Ratio."""
    
    def __init__(self, min_trades: int = 10):
        super().__init__("sortino_ratio", "maximize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return -100.0
        
        sortino = result.get_metric('sortino_ratio', 0.0)
        return sortino


class TotalPnLObjective(ObjectiveFunction):
    """Maximize Total PnL."""
    
    def __init__(self, min_trades: int = 10):
        super().__init__("total_pnl", "maximize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return -1.0  # Penalize too few trades
        
        pnl = result.get_metric('total_pnl_pct', 0.0)
        return pnl


class WinRateObjective(ObjectiveFunction):
    """Maximize Win Rate."""
    
    def __init__(self, min_trades: int = 20):
        super().__init__("win_rate", "maximize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return 0.0
        
        win_rate = result.get_metric('win_rate', 0.0)
        return win_rate


class ProfitFactorObjective(ObjectiveFunction):
    """Maximize Profit Factor."""
    
    def __init__(self, min_trades: int = 10):
        super().__init__("profit_factor", "maximize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return 0.0
        
        pf = result.get_metric('profit_factor', 0.0)
        return pf


class MaxDrawdownObjective(ObjectiveFunction):
    """Minimize Maximum Drawdown."""
    
    def __init__(self, min_trades: int = 10):
        super().__init__("max_drawdown", "minimize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return 1.0  # 100% drawdown penalty
        
        drawdown = result.get_metric('max_drawdown_pct', 0.0)
        return drawdown


class AlphaObjective(ObjectiveFunction):
    """Maximize Alpha (strategy vs baseline)."""
    
    def __init__(self, min_trades: int = 10):
        super().__init__("alpha", "maximize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return -1.0
        
        alpha = result.get_metric('strategy_vs_baseline', 0.0)
        return alpha


class CalmarRatioObjective(ObjectiveFunction):
    """Maximize Calmar Ratio (PnL / Max Drawdown)."""
    
    def __init__(self, min_trades: int = 10):
        super().__init__("calmar_ratio", "maximize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return -100.0
        
        pnl = result.get_metric('total_pnl_pct', 0.0)
        drawdown = result.get_metric('max_drawdown_pct', 0.001)  # Avoid division by zero
        
        if drawdown <= 0:
            return pnl * 100 if pnl > 0 else -100.0
        
        calmar = pnl / drawdown
        return calmar


class CompositeObjective(ObjectiveFunction):
    """
    Composite objective combining multiple objectives with weights.
    
    Example:
        composite = CompositeObjective([
            (SharpeRatioObjective(), 0.4),
            (TotalPnLObjective(), 0.3),
            (MaxDrawdownObjective(), 0.3)
        ])
    """
    
    def __init__(self, objectives: List[Tuple[ObjectiveFunction, float]], 
                 name: str = "composite"):
        super().__init__(name, "maximize")
        self.objectives = objectives
        
        # Normalize weights
        total_weight = sum(w for _, w in objectives)
        self.objectives = [(obj, w/total_weight) for obj, w in objectives]
    
    def calculate(self, result: OptimizationResult) -> float:
        total_score = 0.0
        
        for objective, weight in self.objectives:
            value = objective.calculate(result)
            
            # Normalize the value based on direction
            if objective.direction == "minimize":
                # Convert to maximization (lower is better -> higher score)
                value = -value
            
            total_score += value * weight
        
        return total_score


class RiskAdjustedReturnObjective(ObjectiveFunction):
    """
    Risk-adjusted return objective.
    
    Score = PnL - (risk_penalty * max_drawdown) + (trade_bonus if enough trades)
    """
    
    def __init__(self, risk_penalty: float = 2.0, min_trades: int = 10,
                 trade_bonus: float = 0.001):
        super().__init__("risk_adjusted_return", "maximize")
        self.risk_penalty = risk_penalty
        self.min_trades = min_trades
        self.trade_bonus = trade_bonus
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        
        if total_trades < self.min_trades:
            return -1.0
        
        pnl = result.get_metric('total_pnl_pct', 0.0)
        drawdown = result.get_metric('max_drawdown_pct', 0.0)
        
        # Calculate risk-adjusted score
        score = pnl - (self.risk_penalty * drawdown)
        
        # Add small bonus for having more trades (up to a point)
        trade_multiplier = min(total_trades / 100, 1.0)
        score += self.trade_bonus * trade_multiplier
        
        return score


class ConsistencyObjective(ObjectiveFunction):
    """
    Objective that rewards consistency across time periods.
    
    Calculates the coefficient of variation of returns.
    Lower CV means more consistent returns.
    """
    
    def __init__(self, min_trades: int = 20):
        super().__init__("consistency", "maximize")
        self.min_trades = min_trades
    
    def calculate(self, result: OptimizationResult) -> float:
        total_trades = result.get_metric('total_trades', 0)
        if total_trades < self.min_trades:
            return -1.0
        
        # Get PnL values from detailed trades if available
        if result.detailed_trades:
            pnl_values = [t.get('pnl_pct', 0) for t in result.detailed_trades 
                          if t.get('pnl_pct') is not None]
            
            if len(pnl_values) < 5:
                return -1.0
            
            mean_pnl = np.mean(pnl_values)
            std_pnl = np.std(pnl_values)
            
            if std_pnl == 0:
                return 10.0 if mean_pnl > 0 else -10.0
            
            # Coefficient of variation (inverse, so higher is better)
            # Positive mean with low std = high score
            if mean_pnl > 0:
                cv_inverse = mean_pnl / std_pnl
                return cv_inverse
            else:
                return mean_pnl / std_pnl  # Negative score for negative returns
        
        # Fallback to using available metrics
        avg_pnl = result.get_metric('avg_pnl_pct', 0.0)
        avg_win = result.get_metric('avg_win_pct', 0.0)
        avg_loss = abs(result.get_metric('avg_loss_pct', 0.0))
        
        if avg_win + avg_loss == 0:
            return 0.0
        
        # Reward similar win/loss sizes with positive expectancy
        win_rate = result.get_metric('win_rate', 0.0)
        expectancy = (win_rate * avg_win) - ((1 - win_rate) * avg_loss)
        
        return expectancy * 100


class CustomObjective(ObjectiveFunction):
    """
    Custom objective function using a user-defined callable.
    
    Example:
        def my_objective(result):
            sharpe = result.get_metric('sharpe_ratio', 0)
            pnl = result.get_metric('total_pnl_pct', 0)
            return sharpe * 0.5 + pnl * 100
        
        obj = CustomObjective("my_custom", my_objective)
    """
    
    
    def __init__(self, name: str, func: Callable[[OptimizationResult], float],
                 direction: str = "maximize"):
        super().__init__(name, direction)
        self.func = func
    
    def calculate(self, result: OptimizationResult) -> float:
        return self.func(result)


# ===== Objective Factory =====

def get_objective(name: str, **kwargs) -> ObjectiveFunction:
    """
    Factory function to get objective by name.
    
    Args:
        name: Name of the objective function
        **kwargs: Additional arguments for the objective
        
    Returns:
        ObjectiveFunction instance
    """
    objectives = {
        'sharpe': SharpeRatioObjective,
        'sharpe_ratio': SharpeRatioObjective,
        'sortino': SortinoRatioObjective,
        'sortino_ratio': SortinoRatioObjective,
        'pnl': TotalPnLObjective,
        'total_pnl': TotalPnLObjective,
        'win_rate': WinRateObjective,
        'profit_factor': ProfitFactorObjective,
        'drawdown': MaxDrawdownObjective,
        'max_drawdown': MaxDrawdownObjective,
        'alpha': AlphaObjective,
        'calmar': CalmarRatioObjective,
        'calmar_ratio': CalmarRatioObjective,
        'risk_adjusted': RiskAdjustedReturnObjective,
        'consistency': ConsistencyObjective,
    }
    
    name_lower = name.lower()
    
    # Handle composite objective specially
    if name_lower == 'composite':
        return get_default_objective()
    
    if name_lower not in objectives:
        raise ValueError(f"Unknown objective: {name}. Available: {list(objectives.keys()) + ['composite']}")
    
    return objectives[name_lower](**kwargs)


def get_default_objective() -> ObjectiveFunction:
    """Get the default objective function (composite of Sharpe + PnL + low drawdown)."""
    return CompositeObjective([
        (SharpeRatioObjective(), 0.4),
        (TotalPnLObjective(), 0.35),
        (MaxDrawdownObjective(), 0.15),
        (ProfitFactorObjective(), 0.1)
    ], name="default_composite")


# List of available objective names
AVAILABLE_OBJECTIVES = [
    'sharpe', 'sharpe_ratio',
    'sortino', 'sortino_ratio',
    'pnl', 'total_pnl',
    'win_rate',
    'profit_factor',
    'drawdown', 'max_drawdown',
    'alpha',
    'calmar', 'calmar_ratio',
    'risk_adjusted',
    'consistency',
    'composite'
]
