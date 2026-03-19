"""
CompositeStrategyConfig — consolidated strategy parameters as a frozen dataclass.

Used by CompositeSignalEngine and shared between backtest and live execution.
"""

from dataclasses import dataclass, field
from typing import Dict, Optional


@dataclass(frozen=True)
class CompositeStrategyConfig:
    # Signal weights (4-component)
    ob_weight: float = 0.25
    volume_signal_weight: float = 0.25
    volume_confirmation_weight: float = 0.25
    velocity_weight: float = 0.25

    # Thresholds
    base_threshold: float = 0.3
    min_volume_confidence: float = 0.2
    volume_veto_threshold: float = 0.7

    # Dynamic threshold
    use_dynamic_orderbook_threshold: bool = True
    target_volatility: float = 0.15
    volatility_lookback: int = 50
    min_vol_adjustment: float = 0.5
    max_vol_adjustment: float = 2.0

    # Fees
    maker_fee_rate: float = 0.0
    taker_fee_rate: float = 0.001

    # TP/SL
    use_dynamic_tp_sl: bool = True
    use_dynamic_rr_ratio: bool = True
    enable_trailing_stop: bool = False
    target_rr_ratio: float = 1.5
    trailing_stop_ratio: float = 0.5
    min_edge_pct: float = 0.0005
    static_stop_loss_pct: float = 0.002
    static_take_profit_pct: float = 0.005
    static_trailing_stop_pct: float = 0.0025
    min_stop_loss_pct: float = 0.0005
    max_stop_loss_pct: float = 0.01
    min_take_profit_pct: float = 0.001
    max_take_profit_pct: float = 0.02

    # Expected value
    ev_base_probability: float = 0.48
    ev_strength_multiplier: float = 0.15
    ev_confidence_multiplier: float = 0.10
    ev_confirmation_multiplier: float = 0.05
    min_expected_value: float = 0.002

    # Volume
    volume_breakout_multiplier: float = 1.5
    signal_combination_method: str = 'weighted_average'
    min_volume_confirmation_threshold: float = 0.3

    # Circuit breaker / risk
    circuit_breaker_loss_pct: float = 0.08
    max_daily_loss_pct: float = 0.05
    max_drawdown_pct: float = 0.10

    # Signal type weights
    signal_type_weights: Optional[Dict] = None

    # OrderBook dynamics confidence factor
    ob_dynamics_confidence_factor: float = 0.8

    # Normalised weights (computed in __post_init__)
    _ob_weight: float = field(init=False, repr=False, default=0.0)
    _volume_signal_weight: float = field(init=False, repr=False, default=0.0)
    _volume_confirmation_weight: float = field(init=False, repr=False, default=0.0)
    _velocity_weight: float = field(init=False, repr=False, default=0.0)

    def __post_init__(self):
        total = self.ob_weight + self.volume_signal_weight + self.volume_confirmation_weight + self.velocity_weight
        if abs(total - 1.0) > 0.001 and total > 0:
            object.__setattr__(self, '_ob_weight', self.ob_weight / total)
            object.__setattr__(self, '_volume_signal_weight', self.volume_signal_weight / total)
            object.__setattr__(self, '_volume_confirmation_weight', self.volume_confirmation_weight / total)
            object.__setattr__(self, '_velocity_weight', self.velocity_weight / total)
        else:
            object.__setattr__(self, '_ob_weight', self.ob_weight)
            object.__setattr__(self, '_volume_signal_weight', self.volume_signal_weight)
            object.__setattr__(self, '_volume_confirmation_weight', self.volume_confirmation_weight)
            object.__setattr__(self, '_velocity_weight', self.velocity_weight)

    @classmethod
    def from_dict(cls, d: dict) -> 'CompositeStrategyConfig':
        """Create config from a flat dictionary, ignoring unknown keys."""
        import inspect
        valid_keys = {p.name for p in inspect.signature(cls).parameters.values() if not p.name.startswith('_')}
        filtered = {k: v for k, v in d.items() if k in valid_keys}
        return cls(**filtered)
