"""
Pydantic models for the backend API.
Extracted from server.py for modularity.
"""

from typing import Any, Dict, List, Optional
from pydantic import BaseModel


class BacktestParams(BaseModel):
    # === Data Selection ===
    symbol: str = "BTCUSDT"
    data_source: str = "backtesting_sets"

    # === Mode: If true, use all params from config file (like backtest_all_detailed.py) ===
    use_config_defaults: bool = True

    # === Capital ===
    initial_capital: float = 10000.0

    # === Volume Analyzer ===
    lookback_periods: int = 200
    volume_surge_threshold: float = 2.0
    imbalance_threshold: float = 0.3
    institutional_threshold: float = 5.0
    large_trade_threshold: float = 0.1

    # === Signal Generation - 4-component weights ===
    ob_weight: float = 0.25
    volume_signal_weight: float = 0.25
    volume_confirmation_weight: float = 0.25
    velocity_weight: float = 0.25
    base_threshold: float = 0.3
    min_volume_confidence: float = 0.2
    volume_veto_threshold: float = -0.7
    volume_breakout_multiplier: float = 1.5
    confidence_threshold: float = 0.2

    # === Dynamic Threshold ===
    use_dynamic_orderbook_threshold: bool = True
    use_dynamic_volume_threshold: bool = True
    target_volatility: float = 0.15
    min_vol_adjustment: float = 0.5
    max_vol_adjustment: float = 2.0
    volatility_lookback: int = 50

    # === TP/SL ===
    use_dynamic_tp_sl: bool = True
    use_dynamic_rr_ratio: bool = True
    target_rr_ratio: float = 1.5
    enable_trailing_stop: bool = False
    trailing_stop_ratio: float = 0.5
    min_edge_pct: float = 0.0005
    static_stop_loss_pct: float = 0.002
    static_take_profit_pct: float = 0.005
    static_trailing_stop_pct: float = 0.0025
    min_stop_loss_pct: float = 0.0005
    max_stop_loss_pct: float = 0.01
    min_take_profit_pct: float = 0.001
    max_take_profit_pct: float = 0.02

    # === Orderbook Dynamics ===
    ob_lookback_seconds: float = 300.0
    ob_num_levels: int = 20
    ob_min_observations: int = 10
    ob_time_window: float = 60.0
    ob_confidence_factor: float = 0.8
    trending_rr_ratio: float = 1.5
    normal_rr_ratio: float = 1.5
    ranging_rr_ratio: float = 1.5

    # === Risk Management ===
    circuit_breaker_loss_pct: float = 0.08
    circuit_breaker_duration: int = 300
    max_position_size_pct: float = 0.15
    max_total_exposure_pct: float = 0.60
    max_daily_loss_pct: float = 0.05
    max_drawdown_pct: float = 0.10
    min_volatility: float = 0.05
    max_volatility: float = 0.50
    max_hold_periods: int = 100

    # === Fees ===
    maker_fee_rate: float = 0.0
    taker_fee_rate: float = 0.001
    max_spread_pct: float = 0.001

    # === Latency Simulation ===
    latency_enabled: bool = True
    execution_latency_ms: int = 100
    latency_jitter_ms: int = 50

    # === Warmup ===
    min_1m_bars: int = 10
    min_5m_bars: int = 3
    min_trades_for_signal: int = 50
    min_volume_multiplier: float = 0.3

    # === Expected Value ===
    ev_base_probability: float = 0.48
    ev_strength_multiplier: float = 0.15
    ev_confidence_multiplier: float = 0.10
    ev_confirmation_multiplier: float = 0.05
    min_expected_value: float = 0.002

    # === Legacy fields for backward compatibility ===
    threshold_mode: str = "dynamic"
    orderbook_imbalance_threshold: float = 0.3
    volume_imbalance_threshold: float = 0.3
    take_profit_pct: float = 0.003
    stop_loss_pct: float = 0.0015
    trailing_stop: bool = False
    trailing_stop_pct: float = 0.001
    risk_reward_ratio: float = 1.5
    position_size: float = 0.5
    max_positions: int = 1
    max_position_value: float = 1000.0
    max_leverage: float = 1.0
    min_hold_time: int = 60
    cooldown_period: int = 30
    min_signal_strength: float = 0.1
    signal_confirmation: int = 1
    min_ob_observations: int = 50
    volume_lookback_periods: int = 200
    max_daily_loss: float = 100.0
    fee_rate: float = 0.001
    volatility_window: int = 20
    allowed_regimes: List[str] = ["trending", "ranging", "normal"]
    min_confidence_level: str = "medium"


class OptimizationParams(BaseModel):
    # === Method Settings ===
    method: str = "optuna"
    n_trials: int = 100
    timeout: int = 3600
    objective: str = "composite"
    weights: Optional[Dict[str, float]] = None

    # === Parameters to Optimize ===
    parameters: List[str] = []
    param_ranges: Optional[Dict[str, Dict[str, float]]] = None

    # === Walk-Forward Validation ===
    walk_forward: bool = False
    wf_windows: int = 5
    wf_train_ratio: float = 0.7

    # === Backtest Settings (inherited) ===
    symbol: str = "BTCUSDT"
    data_source: str = "backtesting_sets"
    initial_capital: float = 10000.0
    data_file: Optional[str] = None


class ConfigSaveRequest(BaseModel):
    config: Dict[str, Any]


class LiveStrategyParams(BaseModel):
    """Strategy parameters that can be adjusted from the UI."""
    # Volume Analyzer
    lookback_periods: int = 200
    volume_surge_threshold: float = 2.0
    imbalance_threshold: float = 0.3
    institutional_threshold: float = 5.0

    # Signal Generation - 4-Component Weights
    ob_weight: float = 0.25
    volume_signal_weight: float = 0.25
    volume_confirmation_weight: float = 0.25
    velocity_weight: float = 0.25
    base_threshold: float = 0.3
    confidence_threshold: float = 0.2
    min_volume_confirmation: float = 0.2
    volume_veto_threshold: float = -0.7

    # Dynamic Threshold
    use_dynamic_orderbook_threshold: bool = True
    use_dynamic_volume_threshold: bool = True
    target_volatility: float = 0.15
    volatility_lookback: int = 50
    min_vol_adjustment: float = 0.5
    max_vol_adjustment: float = 2.0

    # TP/SL Settings
    use_dynamic_tp_sl: bool = True
    use_dynamic_rr_ratio: bool = True
    target_rr_ratio: float = 1.5
    enable_trailing_stop: bool = False
    trailing_stop_ratio: float = 0.5
    min_edge_pct: float = 0.0005
    static_stop_loss_pct: float = 0.002
    static_take_profit_pct: float = 0.005
    static_trailing_stop_pct: float = 0.0025

    # Orderbook Dynamics
    ob_lookback_seconds: int = 300
    ob_num_levels: int = 20
    ob_min_observations: int = 10
    ob_confidence_factor: float = 0.8
    trending_rr_ratio: float = 1.5
    normal_rr_ratio: float = 1.5
    ranging_rr_ratio: float = 1.5

    # Risk Management
    circuit_breaker_loss_pct: float = 0.08
    circuit_breaker_duration: int = 300
    max_position_size_pct: float = 0.15
    max_total_exposure_pct: float = 0.60
    max_daily_loss_pct: float = 0.05
    max_drawdown_pct: float = 0.10
    min_volatility: float = 0.05
    max_volatility: float = 0.50
    max_hold_periods: int = 100

    # Fees
    maker_fee_rate: float = 0
    taker_fee_rate: float = 0.001
    max_spread_pct: float = 0.001

    # Latency Simulation
    latency_enabled: bool = True
    execution_latency_ms: int = 100
    latency_jitter_ms: int = 50

    # Warmup
    min_1m_bars: int = 10
    min_5m_bars: int = 3
    min_trades_for_signal: int = 50
    min_volume_multiplier: float = 0.3

    # Expected Value
    ev_base_probability: float = 0.48
    min_expected_value: float = 0.002
    ev_strength_multiplier: float = 0.15
    ev_confidence_multiplier: float = 0.10
    ev_confirmation_multiplier: float = 0.05


class LiveSignalRequest(BaseModel):
    """Request model for live signal generation."""
    symbol: str = "BTCUSDT"
    timestamp: float
    price: float
    bid: float
    ask: float
    trades: List[Dict[str, Any]] = []
    bids: List[List[float]] = []
    asks: List[List[float]] = []
    reset: bool = False
    params: Optional[LiveStrategyParams] = None


class LiveSignalResponse(BaseModel):
    """Response model for live signal."""
    signal: str
    strength: float
    confidence: float
    orderbook_signal: float
    volume_signal: float
    volume_confirmation: float
    velocity_direction: float
    combined_score: float
    volume_signals_count: int
    vetoed: bool
    reason: str

    # Volume indicators
    volume_surge: float = 0.0
    volume_imbalance: float = 0.0
    institutional_activity: float = 0.0
    large_trade_ratio: float = 0.0
    avg_trade_size: float = 0.0
    volume_volatility: float = 0.0

    # Orderbook indicators
    book_imbalance: float = 0.0
    bid_depth: float = 0.0
    ask_depth: float = 0.0
    spread_pct: float = 0.0
    levels_per_minute: float = 0.0
    price_change_per_level: float = 0.0

    # Velocity/momentum indicators
    velocity_magnitude: float = 0.0
    ask_consumed: int = 0
    bid_consumed: int = 0

    # Risk metrics
    volatility: float = 0.0
    dynamic_threshold: float = 0.0
    market_regime: str = "normal"
    rr_ratio: float = 0.0
    upward_move_prob: float = 0.5
    avg_price_move_pct: float = 0.0

    # Active volume signals
    active_volume_signals: List[str] = []


class UpdateParamsRequest(BaseModel):
    """Request to update strategy parameters."""
    symbol: str = "BTCUSDT"
    params: LiveStrategyParams


class ProxySettings(BaseModel):
    enabled: bool = False
    http_proxy: str = ""
    https_proxy: str = ""
    socks_proxy: str = ""
