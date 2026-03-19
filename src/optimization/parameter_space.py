"""
Parameter Space Definition for Optimization

Defines the search space for all configurable parameters in the trading system.
Supports continuous, discrete, and categorical parameters.
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional, Tuple, Union
from enum import Enum
import json


class ParameterType(Enum):
    """Types of parameters for optimization."""
    CONTINUOUS = "continuous"  # Float with min/max
    DISCRETE = "discrete"      # Integer with min/max
    CATEGORICAL = "categorical"  # List of choices
    BOOLEAN = "boolean"        # True/False


@dataclass
class Parameter:
    """Definition of a single parameter to optimize."""
    name: str
    param_type: ParameterType
    min_value: Optional[float] = None
    max_value: Optional[float] = None
    step: Optional[float] = None  # For discrete/grid search
    choices: Optional[List[Any]] = None  # For categorical
    default: Any = None
    description: str = ""
    log_scale: bool = False  # Use log scale for sampling
    
    def __post_init__(self):
        """Validate parameter definition."""
        if self.param_type == ParameterType.CONTINUOUS:
            if self.min_value is None or self.max_value is None:
                raise ValueError(f"Continuous parameter {self.name} requires min_value and max_value")
        elif self.param_type == ParameterType.DISCRETE:
            if self.min_value is None or self.max_value is None:
                raise ValueError(f"Discrete parameter {self.name} requires min_value and max_value")
        elif self.param_type == ParameterType.CATEGORICAL:
            if not self.choices:
                raise ValueError(f"Categorical parameter {self.name} requires choices list")
        elif self.param_type == ParameterType.BOOLEAN:
            self.choices = [True, False]
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            'name': self.name,
            'param_type': self.param_type.value,
            'min_value': self.min_value,
            'max_value': self.max_value,
            'step': self.step,
            'choices': self.choices,
            'default': self.default,
            'description': self.description,
            'log_scale': self.log_scale
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'Parameter':
        """Create from dictionary."""
        data['param_type'] = ParameterType(data['param_type'])
        return cls(**data)


@dataclass
class ParameterSpace:
    """Complete parameter space for optimization."""
    parameters: List[Parameter] = field(default_factory=list)
    
    def add_parameter(self, param: Parameter) -> 'ParameterSpace':
        """Add a parameter to the space."""
        self.parameters.append(param)
        return self
    
    def add_continuous(self, name: str, min_val: float, max_val: float, 
                       default: float = None, step: float = None,
                       log_scale: bool = False, description: str = "") -> 'ParameterSpace':
        """Add a continuous parameter."""
        self.parameters.append(Parameter(
            name=name,
            param_type=ParameterType.CONTINUOUS,
            min_value=min_val,
            max_value=max_val,
            step=step,
            default=default or (min_val + max_val) / 2,
            log_scale=log_scale,
            description=description
        ))
        return self
    
    def add_discrete(self, name: str, min_val: int, max_val: int,
                     default: int = None, step: int = 1,
                     description: str = "") -> 'ParameterSpace':
        """Add a discrete (integer) parameter."""
        self.parameters.append(Parameter(
            name=name,
            param_type=ParameterType.DISCRETE,
            min_value=min_val,
            max_value=max_val,
            step=step,
            default=default or (min_val + max_val) // 2,
            description=description
        ))
        return self
    
    def add_categorical(self, name: str, choices: List[Any],
                        default: Any = None, description: str = "") -> 'ParameterSpace':
        """Add a categorical parameter."""
        self.parameters.append(Parameter(
            name=name,
            param_type=ParameterType.CATEGORICAL,
            choices=choices,
            default=default or choices[0],
            description=description
        ))
        return self
    
    def add_boolean(self, name: str, default: bool = True,
                    description: str = "") -> 'ParameterSpace':
        """Add a boolean parameter."""
        self.parameters.append(Parameter(
            name=name,
            param_type=ParameterType.BOOLEAN,
            choices=[True, False],
            default=default,
            description=description
        ))
        return self
    
    def get_parameter(self, name: str) -> Optional[Parameter]:
        """Get parameter by name."""
        for param in self.parameters:
            if param.name == name:
                return param
        return None
    
    def get_defaults(self) -> Dict[str, Any]:
        """Get default values for all parameters."""
        return {p.name: p.default for p in self.parameters}
    
    def get_names(self) -> List[str]:
        """Get all parameter names."""
        return [p.name for p in self.parameters]
    
    def __len__(self) -> int:
        return len(self.parameters)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for serialization."""
        return {
            'parameters': [p.to_dict() for p in self.parameters]
        }
    
    @classmethod
    def from_dict(cls, data: Dict[str, Any]) -> 'ParameterSpace':
        """Create from dictionary."""
        space = cls()
        for p_data in data.get('parameters', []):
            space.add_parameter(Parameter.from_dict(p_data))
        return space
    
    def save(self, filepath: str) -> None:
        """Save parameter space to JSON file."""
        with open(filepath, 'w') as f:
            json.dump(self.to_dict(), f, indent=2)
    
    @classmethod
    def load(cls, filepath: str) -> 'ParameterSpace':
        """Load parameter space from JSON file."""
        with open(filepath, 'r') as f:
            data = json.load(f)
        return cls.from_dict(data)


def get_default_parameter_space() -> ParameterSpace:
    """
    Get the default parameter space for the trading system.
    This includes all tunable parameters from the strategy.
    """
    space = ParameterSpace()
    
    # ===== Dynamic Threshold Parameters =====
    space.add_boolean(
        name="use_dynamic_orderbook_threshold",
        default=True,
        description="Use volatility-adjusted threshold for orderbook signals"
    )
    space.add_boolean(
        name="use_dynamic_volume_threshold",
        default=True,
        description="Use volatility-adjusted threshold for volume imbalance signals"
    )
    space.add_continuous(
        name="base_threshold",
        min_val=0.1,
        max_val=0.5,
        default=0.3,
        step=0.05,
        description="Base threshold for imbalance detection"
    )
    space.add_continuous(
        name="target_volatility",
        min_val=0.05,
        max_val=0.30,
        default=0.15,
        step=0.025,
        description="Target volatility for dynamic threshold calculation"
    )
    space.add_continuous(
        name="min_vol_adjustment",
        min_val=0.3,
        max_val=0.8,
        default=0.5,
        step=0.1,
        description="Minimum volatility adjustment factor"
    )
    space.add_continuous(
        name="max_vol_adjustment",
        min_val=1.5,
        max_val=3.0,
        default=2.0,
        step=0.25,
        description="Maximum volatility adjustment factor"
    )
    space.add_discrete(
        name="volatility_lookback",
        min_val=20,
        max_val=100,
        default=50,
        step=10,
        description="Lookback period for volatility calculation"
    )
    
    # ===== TP/SL Parameters =====
    space.add_continuous(
        name="static_take_profit_pct",
        min_val=0.0012,
        max_val=0.0024,
        default=0.0018,
        step=0.0002,
        description="Static take profit percentage"
    )
    space.add_continuous(
        name="static_stop_loss_pct",
        min_val=0.0008,
        max_val=0.0016,
        default=0.0012,
        step=0.0002,
        description="Static stop loss percentage"
    )
    space.add_continuous(
        name="static_trailing_stop_pct",
        min_val=0.0005,
        max_val=0.004,
        default=0.0025,
        step=0.0005,
        description="Static trailing stop percentage"
    )
    space.add_continuous(
        name="target_rr_ratio",
        min_val=1.0,
        max_val=3.0,
        default=1.5,
        step=0.25,
        description="Risk-reward ratio for TP/SL calculation"
    )

    # ===== Signal Generation Parameters =====
    space.add_continuous(
        name="confidence_threshold",
        min_val=0.2,
        max_val=0.5,
        default=0.3,
        step=0.05,
        description="Confidence threshold for trade signals (backtest kwarg)"
    )
    space.add_continuous(
        name="min_volume_confirmation_threshold",
        min_val=0.1,
        max_val=0.5,
        default=0.3,
        step=0.05,
        description="Minimum volume confirmation threshold"
    )
    space.add_continuous(
        name="volume_breakout_multiplier",
        min_val=1.0,
        max_val=3.0,
        default=1.5,
        step=0.25,
        description="Multiplier for volume breakout detection"
    )
    space.add_continuous(
        name="ob_confidence_factor",
        min_val=0.3,
        max_val=1.0,
        default=0.7,
        step=0.1,
        description="Orderbook dynamics confidence factor"
    )

    # ===== Position Management Parameters =====
    space.add_continuous(
        name="max_position_size_pct",
        min_val=0.05,
        max_val=0.20,
        default=0.15,
        step=0.025,
        description="Maximum position size as fraction of capital"
    )

    # ===== Volume Analysis Parameters =====
    space.add_continuous(
        name="volume_surge_threshold",
        min_val=1.5,
        max_val=4.0,
        default=2.0,
        step=0.25,
        description="Multiplier for volume surge detection"
    )
    space.add_continuous(
        name="institutional_threshold",
        min_val=0.2,
        max_val=0.5,
        default=0.3,
        step=0.05,
        description="Threshold for institutional volume detection"
    )
    
    return space


def get_quick_parameter_space() -> ParameterSpace:
    """
    Get a smaller parameter space for quick optimization.
    Focuses on the most impactful parameters only.
    
    Parameter names match PARAM_TO_CONFIG in backtest_adapter.py.
    """
    space = ParameterSpace()
    
    # Most impactful parameters only
    space.add_continuous(
        name="base_threshold",
        min_val=0.15,
        max_val=0.45,
        default=0.3,
        step=0.05,
        description="Base threshold for imbalance detection"
    )
    space.add_continuous(
        name="static_take_profit_pct",  # Matches PARAM_TO_CONFIG
        min_val=0.0012,
        max_val=0.0024,
        default=0.0018,
        step=0.0002,
        description="Static take profit percentage"
    )
    space.add_continuous(
        name="static_stop_loss_pct",  # Matches PARAM_TO_CONFIG
        min_val=0.0008,
        max_val=0.0016,
        default=0.0012,
        step=0.0002,
        description="Static stop loss percentage"
    )
    space.add_continuous(
        name="min_volume_confirmation_threshold",  # Matches PARAM_TO_CONFIG
        min_val=0.1,
        max_val=0.5,
        default=0.3,
        step=0.05,
        description="Minimum volume confirmation threshold"
    )
    space.add_continuous(
        name="confidence_threshold",  # Matches PARAM_TO_CONFIG
        min_val=0.2,
        max_val=0.5,
        default=0.3,
        step=0.05,
        description="Confidence threshold for trade signals"
    )
    
    return space


def get_asset_specific_space(asset: str) -> ParameterSpace:
    """
    Get parameter space with asset-specific defaults and ranges.
    """
    # Start with default space
    space = get_default_parameter_space()
    
    # Adjust defaults based on asset characteristics
    asset_adjustments = {
        'btc': {
            'base_threshold': 0.25,
            'volatility_lookback': 60,
        },
        'eth': {
            'base_threshold': 0.30,
            'volatility_lookback': 50,
        },
        'sol': {
            'base_threshold': 0.35,
            'target_volatility': 0.20,
        },
        'doge': {
            'base_threshold': 0.40,
            'target_volatility': 0.25,
        },
        'xrp': {
            'base_threshold': 0.40,
            'target_volatility': 0.20,
        },
        'bnb': {
            'base_threshold': 0.25,
            'volatility_lookback': 50,
        }
    }
    
    asset_lower = asset.lower().replace('fdusd', '').replace('usdt', '')
    if asset_lower in asset_adjustments:
        adjustments = asset_adjustments[asset_lower]
        for param_name, new_default in adjustments.items():
            param = space.get_parameter(param_name)
            if param:
                param.default = new_default
    
    return space
