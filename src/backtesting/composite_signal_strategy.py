"""
Composite Signal Strategy for Backtesting

Key components:
- Signal combination (weighted_average method)
- Volume signals (INSTITUTIONAL, VOLUME_SURGE, etc.)
- Veto logic (institutional opposing, volume exhaustion)
- Dynamic TP/SL based on order book dynamics
"""

import numpy as np
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from collections import deque

from ..signals.orderbook_dynamics import OrderBookDynamics
from ..signals.volume_analyzer import (
    VolumeAnalyzer, VolumeSignalType, VolumeSignal, TradeRecord, VolumeBar
)
from ..strategy.config import CompositeStrategyConfig
from ..strategy.composite_signal_engine import CompositeSignalEngine

logger = logging.getLogger(__name__)

@dataclass 
class SignalRecord:
    """Record of a generated signal for calibration analysis"""
    timestamp: float
    signal_type: str  # 'buy', 'sell', 'hold'
    signal_strength: float
    signal_confidence: float
    order_book_signal: float
    volume_signal: float
    volume_confirmation: float
    entry_price: float
    volume_signals_count: int
    metadata: Dict = field(default_factory=dict)

@dataclass
class TradeResult:
    """Result of a completed trade for calibration"""
    signal_record: SignalRecord
    exit_price: float
    exit_timestamp: float
    outcome: str  # 'win', 'loss', 'timeout'
    pnl_pct: float
    hold_duration: float

# VolumeBar, VolumeAnalyzerBacktest, VolumeSignalType, VolumeSignal, TradeRecord
# are now imported from src.signals.volume_analyzer

class CompositeSignalStrategy:
    """
    Composite Signal Strategy for Backtesting
    
    Records all signal data for parameter calibration.
    """
    
    def __init__(
        self,
        # Signal combination weights (4-component weighted average)
        # All weights must sum to 1.0 - normalized automatically if not
        ob_weight: float = 0.25,  # Order book signal weight
        volume_signal_weight: float = 0.25,  # Volume signal weight
        volume_confirmation_weight: float = 0.25,  # Volume confirmation weight
        velocity_weight: float = 0.25,  # Velocity direction weight
        
        # Thresholds TRADING
        base_threshold: float = 0.3,  # Base threshold
        min_volume_confidence: float = 0.2,
        volume_veto_threshold: float = -0.7,  # Strong opposing volume signal
        
       
        target_volatility: float = 0.15,  # Reference volatility for threshold adjustment
        min_vol_adjustment: float = 0.5,  # Minimum threshold multiplier
        max_vol_adjustment: float = 2.0,  # Maximum threshold multiplier
        volatility_lookback: int = 50,  # Periods for volatility calculation
        
        # Dynamic threshold flags - choose static or dynamic
        use_dynamic_orderbook_threshold: bool = True,  # Dynamic threshold for orderbook imbalance
        use_dynamic_volume_threshold: bool = True,  # Dynamic threshold for volume imbalance
        
        # Dynamic TP/SL - Calculated based on spread, fees, and market conditions
        use_dynamic_tp_sl: bool = True,  # Enable dynamic TP/SL calculation
        use_dynamic_rr_ratio: bool = True,  # Enable dynamic R:R ratio based on market regime
        enable_trailing_stop: bool = False,  # Enable trailing stop exit (disabled by default)
        
        # Fee structure (FDUSD pairs: 0% maker, 0.1% taker)
        # All orders use limit orders (maker fee) - entry, TP exit, and SL exit
        maker_fee_rate: float = 0.0,     # 0% for limit orders (maker)
        taker_fee_rate: float = 0.001,   # 0.1% for market orders (taker) - kept for reference
        
        # Dynamic TP/SL parameters
        min_edge_pct: float = 0.0005,    # 0.05% minimum profit edge above costs
        target_rr_ratio: float = 1.5,    # Target Risk:Reward ratio (TP = RR * SL)
        trailing_stop_ratio: float = 0.5,  # Trailing stop = 50% of TP distance
        
        # Fallback static values (used when dynamic calc fails or disabled)
        static_stop_loss_pct: float = 0.002,   # 0.20% fallback stop loss
        static_take_profit_pct: float = 0.005, # 0.50% fallback take profit
        static_trailing_stop_pct: float = 0.0025, # 0.25% fallback trailing stop
        
        # TP/SL bounds (safety limits)
        min_stop_loss_pct: float = 0.0005,  # 0.05% minimum SL
        max_stop_loss_pct: float = 0.01,    # 1.0% maximum SL
        min_take_profit_pct: float = 0.001, # 0.10% minimum TP
        max_take_profit_pct: float = 0.02,  # 2.0% maximum TP
        
        max_hold_periods: int = 100,  # Maximum bars to hold (shorter for HFT)
        
        # Minimum hold time
        # Live uses min_hold_seconds (default 1.0), backtest uses bar-based (1 bar ≈ 1 second)
        min_hold_periods: int = 1,  # Minimum bars to hold before checking exit
        
        # Entry cooldown
        # Live uses time-based cooldown (~1 second), backtest uses bar-based (1 bar ≈ 1 second)
        entry_cooldown_bars: int = 1,  # Minimum bars between entries
        
        # Circuit breaker settings
        circuit_breaker_loss_pct: float = 0.08,  # 8% total loss triggers halt
        circuit_breaker_duration: int = 300,  # 5 minutes cooldown (in bars)
        
        # Position size limits
        max_position_size_pct: float = 0.15,  # Max 15% of capital per position
        max_total_exposure_pct: float = 0.60,  # Max 60% total exposure
        max_daily_loss_pct: float = 0.05,  # Max 5% daily loss
        max_drawdown_pct: float = 0.10,  # Max 10% drawdown
        
        # Volatility limits
        min_volatility: float = 0.05,  # Minimum volatility for sizing
        max_volatility: float = 0.50,  # Maximum volatility threshold (reject trades above)
        
        # Initial capital for position sizing
        initial_capital: float = 10000.0,
        
        # Volume analyzer parameters
        lookback_periods: int = 200,
        volume_surge_threshold: float = 2.0,
        imbalance_threshold: float = 0.3,
        institutional_threshold: float = 5.0,
        
        # Volume analyzer detection parameters (configurable magic numbers)
        volume_surge_max_confidence_ratio: float = 5.0,
        institutional_large_trade_ratio: float = 0.5,
        institutional_buy_sell_ratio: float = 1.5,
        institutional_max_confidence_trades: int = 10,
        institutional_recent_trades_lookback: int = 20,
        accumulation_min_bars: int = 10,
        accumulation_imbalance_threshold: float = 0.2,
        accumulation_consistency_threshold: float = 0.7,
        accumulation_strength_multiplier: float = 5.0,
        breakout_min_bars: int = 20,
        breakout_recent_bars_exclude: int = 5,
        breakout_volume_ratio: float = 1.5,
        breakout_price_threshold: float = 0.002,
        exhaustion_lookback_bars: int = 30,
        exhaustion_recent_bars: int = 10,
        exhaustion_volume_trend_threshold: float = 0.1,
        exhaustion_price_move_threshold: float = 0.01,
        
        # Spread check
        max_spread_pct: float = 0.001,
        
        # Minimum volume requirements
        min_trades_for_signal: int = 50,
        min_volume_multiplier: float = 0.3,
        
        # Volume Confirmation Filter (skip trades with weak volume confirmation)
        min_volume_confirmation_threshold: float = 0.3,  # Minimum volume confirmation required
        
        # Expected Value parameters
        ev_base_probability: float = 0.48,
        ev_strength_multiplier: float = 0.15,
        ev_confidence_multiplier: float = 0.10,
        ev_confirmation_multiplier: float = 0.05,
        min_expected_value: float = 0.002,
        
        # Volume breakout multiplier
        volume_breakout_multiplier: float = 1.5,
        
        # Signal combination method
        signal_combination_method: str = 'weighted_average',
        
        # Order Book Dynamics parameters (for historical TP/SL calculation)
        ob_dynamics_lookback_seconds: float = 300.0,  # 5 min lookback for stats
        ob_dynamics_num_levels: int = 20,  # Number of levels to track
        ob_dynamics_min_observations: int = 10,  # Min samples for reliable stats
        ob_dynamics_time_window: float = 60.0,  # Time window for per-minute stats
        ob_dynamics_confidence_factor: float = 0.8,  # Use 80% of historical movement
        
        # Signal type weights (configurable, defaults match live bot)
        signal_type_weights: dict = None
    ):
        # Signal combination weights (4-component: OB, Vol, Conf, Velocity)
        # Normalize weights to sum to 1.0
        total_weight = ob_weight + volume_signal_weight + volume_confirmation_weight + velocity_weight
        if abs(total_weight - 1.0) > 0.001:
            ob_weight /= total_weight
            volume_signal_weight /= total_weight
            volume_confirmation_weight /= total_weight
            velocity_weight /= total_weight
        
        self.ob_weight = ob_weight
        self.volume_signal_weight = volume_signal_weight
        self.volume_confirmation_weight = volume_confirmation_weight
        self.velocity_weight = velocity_weight
        # Legacy - kept for backward compatibility with old 3-component code
        self.order_book_weight = ob_weight
        
        # Thresholds TRADING
        self.base_threshold = base_threshold  # Base threshold before volatility adjustment
        self.min_volume_confidence = min_volume_confidence
        self.volume_veto_threshold = volume_veto_threshold
        
       
        self.target_volatility = target_volatility
        self.min_vol_adjustment = min_vol_adjustment
        self.max_vol_adjustment = max_vol_adjustment
        self.volatility_lookback = volatility_lookback
        
        # Dynamic threshold flags
        self.use_dynamic_orderbook_threshold = use_dynamic_orderbook_threshold
        self.use_dynamic_volume_threshold = use_dynamic_volume_threshold
        
        # Entry cooldown tracking
        self.entry_cooldown_bars = entry_cooldown_bars
        self.last_entry_bar_index = -999  # Initialize to allow first entry
        
        # Dynamic TP/SL settings
        self.use_dynamic_tp_sl = use_dynamic_tp_sl
        self.use_dynamic_rr_ratio = use_dynamic_rr_ratio
        self.enable_trailing_stop = enable_trailing_stop
        
        # Fee structure (maker = limit order, taker = market order)
        # All orders use limit orders: entry, take profit exit, and stop loss exit
        self.maker_fee_rate = maker_fee_rate  # Fee for all orders (limit order)
        self.taker_fee_rate = taker_fee_rate  # Kept for reference (not used in current strategy)
        # For backward compatibility
        self.fee_rate = taker_fee_rate
        
        # Dynamic TP/SL parameters
        self.min_edge_pct = min_edge_pct
        self.target_rr_ratio = target_rr_ratio
        self.trailing_stop_ratio = trailing_stop_ratio
        
        # Static fallback values
        self.static_stop_loss_pct = static_stop_loss_pct
        self.static_take_profit_pct = static_take_profit_pct
        self.static_trailing_stop_pct = static_trailing_stop_pct
        
        # Current dynamic values (updated per trade)
        self.stop_loss_pct = static_stop_loss_pct
        self.take_profit_pct = static_take_profit_pct
        self.trailing_stop_pct = static_trailing_stop_pct
        
        # TP/SL bounds
        self.min_stop_loss_pct = min_stop_loss_pct
        self.max_stop_loss_pct = max_stop_loss_pct
        self.min_take_profit_pct = min_take_profit_pct
        self.max_take_profit_pct = max_take_profit_pct
        
        self.max_hold_periods = max_hold_periods
        
        # Minimum hold time tracking
        self.min_hold_periods = min_hold_periods
        
        # Circuit breaker settings
        self.circuit_breaker_loss_pct = circuit_breaker_loss_pct
        self.circuit_breaker_duration = circuit_breaker_duration
        self.circuit_breaker_active = False
        self.circuit_breaker_start_bar = 0
        
        # Position size limits
        self.max_position_size_pct = max_position_size_pct
        self.max_total_exposure_pct = max_total_exposure_pct
        self.max_daily_loss_pct = max_daily_loss_pct
        self.max_drawdown_pct = max_drawdown_pct
        
        # Volatility limits
        self.min_volatility = min_volatility
        self.max_volatility = max_volatility
        
        # Portfolio tracking for risk management
        self.initial_capital = initial_capital
        self.current_capital = initial_capital
        self.peak_capital = initial_capital
        self.daily_start_capital = initial_capital
        self.current_bar = 0
        self.daily_bar_count = 0  # Track bars per day (assume 1440 bars = 1 day)
        
        # Trailing stop tracking
        self.trailing_stop_price: float = 0.0
        self.highest_price_since_entry: float = 0.0
        self.lowest_price_since_entry: float = float('inf')
        
        # Risk level tracking (LOW/MEDIUM/HIGH/CRITICAL)
        self.risk_level = 'LOW'
        
        # Spread and volume checks
        self.max_spread_pct = max_spread_pct
        self.min_trades_for_signal = min_trades_for_signal
        self.min_volume_multiplier = min_volume_multiplier
        
        # Volume Confirmation Filter threshold
        self.min_volume_confirmation_threshold = min_volume_confirmation_threshold
        
        # Expected Value parameters
        self.ev_base_probability = ev_base_probability
        self.ev_strength_multiplier = ev_strength_multiplier
        self.ev_confidence_multiplier = ev_confidence_multiplier
        self.ev_confirmation_multiplier = ev_confirmation_multiplier
        self.min_expected_value = min_expected_value
        
        # Volume breakout multiplier
        self.volume_breakout_multiplier = volume_breakout_multiplier
        
        # Signal combination method
        self.signal_combination_method = signal_combination_method
        
        # Order Book Dynamics analyzer for historical TP/SL calculation
        self.ob_dynamics_confidence_factor = ob_dynamics_confidence_factor
        self.orderbook_dynamics = OrderBookDynamics(
            lookback_seconds=ob_dynamics_lookback_seconds,
            num_levels=ob_dynamics_num_levels,
            min_observations=ob_dynamics_min_observations,
            time_window_seconds=ob_dynamics_time_window
        )
        
        self.volume_analyzer = VolumeAnalyzer(
                lookback_periods=lookback_periods,
                volume_surge_threshold=volume_surge_threshold,
                imbalance_threshold=imbalance_threshold,
                institutional_threshold=institutional_threshold,
                volume_surge_max_confidence_ratio=volume_surge_max_confidence_ratio,
                institutional_large_trade_ratio=institutional_large_trade_ratio,
                institutional_buy_sell_ratio=institutional_buy_sell_ratio,
                institutional_max_confidence_trades=institutional_max_confidence_trades,
                institutional_recent_trades_lookback=institutional_recent_trades_lookback,
                accumulation_min_bars=accumulation_min_bars,
                accumulation_imbalance_threshold=accumulation_imbalance_threshold,
                accumulation_consistency_threshold=accumulation_consistency_threshold,
            accumulation_strength_multiplier=accumulation_strength_multiplier,
            breakout_min_bars=breakout_min_bars,
            breakout_recent_bars_exclude=breakout_recent_bars_exclude,
            breakout_volume_ratio=breakout_volume_ratio,
            breakout_price_threshold=breakout_price_threshold,
            exhaustion_lookback_bars=exhaustion_lookback_bars,
            exhaustion_recent_bars=exhaustion_recent_bars,
            exhaustion_volume_trend_threshold=exhaustion_volume_trend_threshold,
            exhaustion_price_move_threshold=exhaustion_price_move_threshold
        )
        
        # Signal type weights (configurable or use defaults)
        if signal_type_weights is not None:
            # Map string keys to VolumeSignalType enums
            self.signal_weights = {
                VolumeSignalType.BULLISH_VOLUME_SURGE: signal_type_weights.get('bullish_volume_surge', 0.8),
                VolumeSignalType.BEARISH_VOLUME_SURGE: signal_type_weights.get('bearish_volume_surge', -0.8),
                VolumeSignalType.VOLUME_IMBALANCE_BUY: signal_type_weights.get('volume_imbalance_buy', 0.6),
                VolumeSignalType.VOLUME_IMBALANCE_SELL: signal_type_weights.get('volume_imbalance_sell', -0.6),
                VolumeSignalType.INSTITUTIONAL_BUYING: signal_type_weights.get('institutional_buying', 0.9),
                VolumeSignalType.INSTITUTIONAL_SELLING: signal_type_weights.get('institutional_selling', -0.9),
                VolumeSignalType.ACCUMULATION_PATTERN: signal_type_weights.get('accumulation_pattern', 0.7),
                VolumeSignalType.DISTRIBUTION_PATTERN: signal_type_weights.get('distribution_pattern', -0.7),
                VolumeSignalType.VOLUME_BREAKOUT: signal_type_weights.get('volume_breakout', 0.5),
                VolumeSignalType.VOLUME_EXHAUSTION: signal_type_weights.get('volume_exhaustion', 0.3)
            }
        else:
            # Default signal type weights
            self.signal_weights = {
                VolumeSignalType.BULLISH_VOLUME_SURGE: 0.8,
                VolumeSignalType.BEARISH_VOLUME_SURGE: -0.8,
                VolumeSignalType.VOLUME_IMBALANCE_BUY: 0.6,
                VolumeSignalType.VOLUME_IMBALANCE_SELL: -0.6,
                VolumeSignalType.INSTITUTIONAL_BUYING: 0.9,
                VolumeSignalType.INSTITUTIONAL_SELLING: -0.9,
                VolumeSignalType.ACCUMULATION_PATTERN: 0.7,
                VolumeSignalType.DISTRIBUTION_PATTERN: -0.7,
                VolumeSignalType.VOLUME_BREAKOUT: 0.5,
                VolumeSignalType.VOLUME_EXHAUSTION: 0.3
            }
        
        # Initialize shared strategy engine
        engine_config = CompositeStrategyConfig(
            ob_weight=self.ob_weight,
            volume_signal_weight=self.volume_signal_weight,
            volume_confirmation_weight=self.volume_confirmation_weight,
            velocity_weight=self.velocity_weight,
            base_threshold=self.base_threshold,
            min_volume_confidence=self.min_volume_confidence,
            volume_veto_threshold=self.volume_veto_threshold,
            use_dynamic_orderbook_threshold=self.use_dynamic_orderbook_threshold,
            target_volatility=self.target_volatility,
            volatility_lookback=self.volatility_lookback,
            min_vol_adjustment=self.min_vol_adjustment,
            max_vol_adjustment=self.max_vol_adjustment,
            maker_fee_rate=self.maker_fee_rate,
            taker_fee_rate=self.taker_fee_rate,
            use_dynamic_tp_sl=self.use_dynamic_tp_sl,
            use_dynamic_rr_ratio=self.use_dynamic_rr_ratio,
            enable_trailing_stop=self.enable_trailing_stop,
            target_rr_ratio=self.target_rr_ratio,
            trailing_stop_ratio=self.trailing_stop_ratio,
            min_edge_pct=self.min_edge_pct,
            static_stop_loss_pct=self.static_stop_loss_pct,
            static_take_profit_pct=self.static_take_profit_pct,
            static_trailing_stop_pct=self.static_trailing_stop_pct,
            min_stop_loss_pct=self.min_stop_loss_pct,
            max_stop_loss_pct=self.max_stop_loss_pct,
            min_take_profit_pct=self.min_take_profit_pct,
            max_take_profit_pct=self.max_take_profit_pct,
            ev_base_probability=self.ev_base_probability,
            ev_strength_multiplier=self.ev_strength_multiplier,
            ev_confidence_multiplier=self.ev_confidence_multiplier,
            ev_confirmation_multiplier=self.ev_confirmation_multiplier,
            min_expected_value=self.min_expected_value,
            volume_breakout_multiplier=self.volume_breakout_multiplier,
            signal_combination_method=self.signal_combination_method,
            min_volume_confirmation_threshold=self.min_volume_confirmation_threshold,
            circuit_breaker_loss_pct=self.circuit_breaker_loss_pct,
            max_daily_loss_pct=self.max_daily_loss_pct,
            max_drawdown_pct=self.max_drawdown_pct,
            ob_dynamics_confidence_factor=self.ob_dynamics_confidence_factor,
        )
        self.engine = CompositeSignalEngine(
            config=engine_config,
            volume_analyzer=self.volume_analyzer,
            orderbook_dynamics=self.orderbook_dynamics,
            signal_weights=self.signal_weights,
        )

        # State tracking
        self.current_position: Optional[str] = None  # 'long', 'short', None
        self.entry_price: float = 0.0
        self.entry_time: float = 0.0
        self.hold_periods: int = 0
        self.current_signal_record: Optional[SignalRecord] = None

        # Results tracking for calibration
        self.signal_records: List[SignalRecord] = []
        self.trade_results: List[TradeResult] = []

        # Price history for order book signal simulation
        self.price_history: deque = deque(maxlen=100)
        self.bid_history: deque = deque(maxlen=20)
        self.ask_history: deque = deque(maxlen=20)

        # Order book depth history for real depth imbalance calculation
        # Stores tuples of (timestamp, bid_depths, ask_depths) where depths are lists of [price, qty]
        self.orderbook_history: deque = deque(maxlen=100)
    
    @classmethod
    def from_config(cls, config) -> 'CompositeSignalStrategy':
        """
        Create a CompositeSignalStrategy from a BacktestConfig dataclass.

        Args:
            config: BacktestConfig instance from config.backtest_config_manager

        Returns:
            Fully configured CompositeSignalStrategy instance
        """
        strategy = cls(
            # 4-component signal weights
            ob_weight=config.signal_generation.ob_weight,
            volume_signal_weight=config.signal_generation.volume_signal_weight,
            volume_confirmation_weight=config.signal_generation.volume_confirmation_weight,
            velocity_weight=config.signal_generation.velocity_weight,

            # Thresholds
            base_threshold=config.signal_generation.base_threshold,
            min_volume_confidence=config.signal_generation.min_volume_confidence,
            volume_veto_threshold=config.signal_generation.volume_veto_threshold,

            # Dynamic threshold
            use_dynamic_orderbook_threshold=config.dynamic_threshold.use_dynamic_orderbook_threshold,
            use_dynamic_volume_threshold=config.dynamic_threshold.use_dynamic_volume_threshold,
            target_volatility=config.dynamic_threshold.target_volatility,
            min_vol_adjustment=config.dynamic_threshold.min_vol_adjustment,
            max_vol_adjustment=config.dynamic_threshold.max_vol_adjustment,
            volatility_lookback=config.dynamic_threshold.volatility_lookback,

            # TP/SL
            use_dynamic_tp_sl=config.tp_sl.use_dynamic_tp_sl,
            use_dynamic_rr_ratio=config.tp_sl.use_dynamic_rr_ratio,
            enable_trailing_stop=config.tp_sl.enable_trailing_stop,
            target_rr_ratio=config.tp_sl.target_rr_ratio,
            trailing_stop_ratio=config.tp_sl.trailing_stop_ratio,
            min_edge_pct=config.tp_sl.min_edge_pct,
            static_stop_loss_pct=config.tp_sl.static_stop_loss_pct,
            static_take_profit_pct=config.tp_sl.static_take_profit_pct,
            static_trailing_stop_pct=config.tp_sl.static_trailing_stop_pct,
            min_stop_loss_pct=config.tp_sl.min_stop_loss_pct,
            max_stop_loss_pct=config.tp_sl.max_stop_loss_pct,
            min_take_profit_pct=config.tp_sl.min_take_profit_pct,
            max_take_profit_pct=config.tp_sl.max_take_profit_pct,

            # Fees
            maker_fee_rate=config.fees.maker_fee_rate,
            taker_fee_rate=config.fees.taker_fee_rate,
            max_spread_pct=config.fees.max_spread_pct,

            # Risk management
            circuit_breaker_loss_pct=config.risk_management.circuit_breaker_loss_pct,
            circuit_breaker_duration=config.risk_management.circuit_breaker_duration,
            max_position_size_pct=config.risk_management.max_position_size_pct,
            max_total_exposure_pct=config.risk_management.max_total_exposure_pct,
            max_daily_loss_pct=config.risk_management.max_daily_loss_pct,
            max_drawdown_pct=config.risk_management.max_drawdown_pct,
            min_volatility=config.risk_management.min_volatility,
            max_volatility=config.risk_management.max_volatility,
            max_hold_periods=config.risk_management.max_hold_periods,

            # Volume analyzer
            lookback_periods=config.volume_analyzer.lookback_periods,
            volume_surge_threshold=config.volume_analyzer.volume_surge_threshold,
            imbalance_threshold=config.volume_analyzer.imbalance_threshold,
            institutional_threshold=config.volume_analyzer.institutional_threshold,
            min_trades_for_signal=config.warmup.min_trades_for_signal,
            min_volume_multiplier=config.warmup.min_volume_multiplier,
            min_volume_confirmation_threshold=config.signal_generation.min_volume_confirmation_threshold,
            volume_breakout_multiplier=config.signal_generation.volume_breakout_multiplier,
            signal_combination_method=config.signal_generation.signal_combination_method,

            # Volume analyzer detection parameters
            volume_surge_max_confidence_ratio=config.volume_analyzer.volume_surge_max_confidence_ratio,
            institutional_large_trade_ratio=config.volume_analyzer.institutional_large_trade_ratio,
            institutional_buy_sell_ratio=config.volume_analyzer.institutional_buy_sell_ratio,
            institutional_max_confidence_trades=config.volume_analyzer.institutional_max_confidence_trades,
            institutional_recent_trades_lookback=config.volume_analyzer.institutional_recent_trades_lookback,
            accumulation_min_bars=config.volume_analyzer.accumulation_min_bars,
            accumulation_imbalance_threshold=config.volume_analyzer.accumulation_imbalance_threshold,
            accumulation_consistency_threshold=config.volume_analyzer.accumulation_consistency_threshold,
            accumulation_strength_multiplier=config.volume_analyzer.accumulation_strength_multiplier,
            breakout_min_bars=config.volume_analyzer.breakout_min_bars,
            breakout_recent_bars_exclude=config.volume_analyzer.breakout_recent_bars_exclude,
            breakout_volume_ratio=config.volume_analyzer.breakout_volume_ratio,
            breakout_price_threshold=config.volume_analyzer.breakout_price_threshold,
            exhaustion_lookback_bars=config.volume_analyzer.exhaustion_lookback_bars,
            exhaustion_recent_bars=config.volume_analyzer.exhaustion_recent_bars,
            exhaustion_volume_trend_threshold=config.volume_analyzer.exhaustion_volume_trend_threshold,
            exhaustion_price_move_threshold=config.volume_analyzer.exhaustion_price_move_threshold,

            # Signal type weights
            signal_type_weights=config.signal_type_weights.to_dict(),

            # Orderbook dynamics
            ob_dynamics_lookback_seconds=config.orderbook_dynamics.lookback_seconds,
            ob_dynamics_num_levels=config.orderbook_dynamics.num_levels,
            ob_dynamics_min_observations=config.orderbook_dynamics.min_observations,
            ob_dynamics_time_window=config.orderbook_dynamics.time_window_seconds,
            ob_dynamics_confidence_factor=config.orderbook_dynamics.confidence_factor,

            # Expected value
            ev_base_probability=config.expected_value.ev_base_probability,
            ev_strength_multiplier=config.expected_value.ev_strength_multiplier,
            ev_confidence_multiplier=config.expected_value.ev_confidence_multiplier,
            ev_confirmation_multiplier=config.expected_value.ev_confirmation_multiplier,
            min_expected_value=config.expected_value.min_expected_value,

            # Capital
            initial_capital=config.capital.initial_capital,
        )

        # Set orderbook dynamics market regime parameters
        strategy.orderbook_dynamics.trending_rr_ratio = config.orderbook_dynamics.trending_rr_ratio
        strategy.orderbook_dynamics.normal_rr_ratio = config.orderbook_dynamics.normal_rr_ratio
        strategy.orderbook_dynamics.ranging_rr_ratio = config.orderbook_dynamics.ranging_rr_ratio
        strategy.orderbook_dynamics.trending_velocity_threshold = config.orderbook_dynamics.trending_velocity_threshold
        strategy.orderbook_dynamics.ranging_velocity_threshold = config.orderbook_dynamics.ranging_velocity_threshold

        return strategy

    def reset(self):
        """Reset strategy state for new backtest"""
        self.current_position = None
        self.entry_price = 0.0
        self.entry_time = 0.0
        self.hold_periods = 0
        self.current_signal_record = None
        self.signal_records = []
        self.trade_results = []
        self.price_history.clear()
        self.bid_history.clear()
        self.ask_history.clear()
        self.orderbook_history.clear()
        self.volume_analyzer = VolumeAnalyzer(
            lookback_periods=self.volume_analyzer.lookback_periods,
            volume_surge_threshold=self.volume_analyzer.volume_surge_threshold,
            imbalance_threshold=self.volume_analyzer.imbalance_threshold,
            institutional_threshold=self.volume_analyzer.institutional_threshold,
            volume_surge_max_confidence_ratio=self.volume_analyzer.volume_surge_max_confidence_ratio,
            institutional_large_trade_ratio=self.volume_analyzer.institutional_large_trade_ratio,
            institutional_buy_sell_ratio=self.volume_analyzer.institutional_buy_sell_ratio,
            institutional_max_confidence_trades=self.volume_analyzer.institutional_max_confidence_trades,
            institutional_recent_trades_lookback=self.volume_analyzer.institutional_recent_trades_lookback,
            accumulation_min_bars=self.volume_analyzer.accumulation_min_bars,
            accumulation_imbalance_threshold=self.volume_analyzer.accumulation_imbalance_threshold,
            accumulation_consistency_threshold=self.volume_analyzer.accumulation_consistency_threshold,
            accumulation_strength_multiplier=self.volume_analyzer.accumulation_strength_multiplier,
            breakout_min_bars=self.volume_analyzer.breakout_min_bars,
            breakout_recent_bars_exclude=self.volume_analyzer.breakout_recent_bars_exclude,
            breakout_volume_ratio=self.volume_analyzer.breakout_volume_ratio,
            breakout_price_threshold=self.volume_analyzer.breakout_price_threshold,
            exhaustion_lookback_bars=self.volume_analyzer.exhaustion_lookback_bars,
            exhaustion_recent_bars=self.volume_analyzer.exhaustion_recent_bars,
            exhaustion_volume_trend_threshold=self.volume_analyzer.exhaustion_volume_trend_threshold,
            exhaustion_price_move_threshold=self.volume_analyzer.exhaustion_price_move_threshold
        )
        
        # Reset OrderBookDynamics for new backtest
        self.orderbook_dynamics.reset()
        
        # Reset TP/SL to static defaults
        self.stop_loss_pct = self.static_stop_loss_pct
        self.take_profit_pct = self.static_take_profit_pct
        self.trailing_stop_pct = self.static_trailing_stop_pct

        # Reset risk management state
        self.circuit_breaker_active = False
        self.circuit_breaker_start_bar = 0
        self.current_capital = self.initial_capital
        self.peak_capital = self.initial_capital
        self.daily_start_capital = self.initial_capital
        self.current_bar = 0
        self.daily_bar_count = 0
        self.trailing_stop_price = 0.0
        self.highest_price_since_entry = 0.0
        self.lowest_price_since_entry = float('inf')
        self.risk_level = 'LOW'

        # Reset engine state
        self.engine.volume_analyzer = self.volume_analyzer
        self.engine.price_history.clear()
        self.engine.reset_tp_sl_to_static()
        self.engine.reset_trailing_stop()
        self.engine._vol_cache_len = 0
        self.engine._vol_cache_val = self.target_volatility
    
    def calculate_volatility(self, prices: List[float] = None) -> float:
        """Delegate to engine. Uses engine.price_history when prices is None."""
        return self.engine.calculate_volatility(prices)

    def calculate_dynamic_threshold(self) -> float:
        """Delegate to engine."""
        return self.engine.calculate_dynamic_threshold()
    
    # ==================== RISK MANAGEMENT METHODS ====================
    
    def update_risk_level(self) -> str:
        """
        Update risk level based on current metrics - 
        
        Risk levels:
        - LOW: Normal trading
        - MEDIUM: Reduced position sizes (0.7x)
        - HIGH: Further reduced sizes (0.4x)
        - CRITICAL: Minimal trading (0.1x)
        """
        # Calculate current drawdown
        current_drawdown = (self.peak_capital - self.current_capital) / self.peak_capital if self.peak_capital > 0 else 0
        
        # Calculate total loss from initial capital
        total_loss = (self.initial_capital - self.current_capital) / self.initial_capital if self.initial_capital > 0 else 0
        
        # Calculate daily loss
        daily_loss = (self.daily_start_capital - self.current_capital) / self.daily_start_capital if self.daily_start_capital > 0 else 0
        
        # Determine risk level
        if total_loss >= self.circuit_breaker_loss_pct or current_drawdown >= self.max_drawdown_pct:
            self.risk_level = 'CRITICAL'
        elif total_loss >= self.max_daily_loss_pct or current_drawdown >= 0.07:
            self.risk_level = 'HIGH'
        elif total_loss >= 0.03 or current_drawdown >= 0.05:
            self.risk_level = 'MEDIUM'
        else:
            self.risk_level = 'LOW'
        
        return self.risk_level
    
    def get_risk_multiplier(self) -> float:
        """
        Get position size multiplier based on risk level
        """
        multipliers = {
            'LOW': 1.0,
            'MEDIUM': 0.7,
            'HIGH': 0.4,
            'CRITICAL': 0.1
        }
        return multipliers.get(self.risk_level, 0.5)
    
    def check_circuit_breaker(self) -> bool:
        """Check if circuit breaker should be active. Returns True if trading should be halted."""
        # Backtest-specific: bar-based cooldown
        if self.circuit_breaker_active:
            bars_since_trigger = self.current_bar - self.circuit_breaker_start_bar
            if bars_since_trigger >= self.circuit_breaker_duration:
                self.circuit_breaker_active = False
                logger.info("Circuit breaker cooldown completed - resuming trading")
                return False
            else:
                return True  # Still in cooldown

        # Delegate trigger check to engine
        should_halt, reason = self.engine.check_circuit_breaker(
            self.current_capital, self.initial_capital, self.peak_capital, self.daily_start_capital
        )
        if should_halt:
            self.circuit_breaker_active = True
            self.circuit_breaker_start_bar = self.current_bar
            logger.warning(f"CIRCUIT BREAKER TRIGGERED: {reason}")
            return True

        return False
    
    def calculate_position_size(self, price: float, signal_strength: float = 1.0) -> float:
        """
        Calculate optimal position size using volatility-based sizing
        
        Args:
            price: Current price
            signal_strength: Signal strength (0-1)
        
        Returns:
            Position size in units
        """
        try:
            # Get volatility
            volatility = self.calculate_volatility()
            
            # Clamp volatility to valid range
            volatility = max(self.min_volatility, min(self.max_volatility, volatility))
            
            # Base position size using volatility targeting
            vol_adjusted_size = (self.target_volatility / volatility) * signal_strength
            
            # Apply position limits
            max_position_value = self.current_capital * self.max_position_size_pct
            max_size_by_value = max_position_value / price if price > 0 else 0
            
            # Apply risk level adjustments
            risk_multiplier = self.get_risk_multiplier()
            vol_adjusted_size *= risk_multiplier
            
            # Final position size
            position_size = min(vol_adjusted_size, max_size_by_value)
            
            return max(0, position_size)
            
        except Exception as e:
            logger.error(f"Error calculating position size: {e}")
            return 0.0
    
    def validate_trade(self, side: str, quantity: float, price: float) -> Tuple[bool, str]:
        """
        Comprehensive trade validation.
        
        Checks:
        - Circuit breaker
        - Position size limits
        - Total exposure limits
        - Volatility limits
        - Risk level
        """
        try:
            # Circuit breaker check
            if self.check_circuit_breaker():
                return False, "Trading halted by circuit breaker"
            
            # Position size validation
            trade_value = quantity * price
            max_position_value = self.current_capital * self.max_position_size_pct
            
            if trade_value > max_position_value:
                return False, f"Position size too large: {trade_value:.2f} > {max_position_value:.2f}"
            
            # Total exposure validation (if we already have a position)
            if self.current_position is not None:
                current_exposure = abs(self.entry_price) if self.entry_price > 0 else 0
                max_total_exposure = self.current_capital * self.max_total_exposure_pct
                
                if current_exposure + trade_value > max_total_exposure:
                    return False, f"Total exposure too high"
            
            # Volatility check
            volatility = self.calculate_volatility()
            if volatility > self.max_volatility:
                return False, f"Volatility too high: {volatility:.2%} > {self.max_volatility:.2%}"
            
            # Risk level check
            if self.risk_level == 'CRITICAL':
                return False, "Critical risk level - trading restricted"
            
            return True, "Trade validated"
            
        except Exception as e:
            logger.error(f"Error in trade validation: {e}")
            return False, f"Validation error: {e}"
    
    def calculate_dynamic_tp_sl(self, bid: float, ask: float) -> Dict[str, float]:
        """Spread-based TP/SL fallback — delegates to engine."""
        result = self.engine._set_tp_sl_from_spread(bid, ask)
        self._sync_tp_sl_from_engine()
        return result

    def set_trade_tp_sl(self, bid: float, ask: float, timestamp: float = None):
        """Set TP/SL for a new trade — delegates to engine."""
        result = self.engine.set_trade_tp_sl(bid, ask, timestamp)
        self._sync_tp_sl_from_engine()
        return result
    
    def get_exit_fee(self, exit_type: str) -> float:
        """
        Get the appropriate fee based on exit type.
        
        All exit types use limit orders (maker fee):
        - Take Profit: Limit order (maker fee)
        - Stop Loss: Limit order (maker fee)
        - Trailing Stop: Limit order (maker fee)
        - Timeout: Limit order (maker fee)
        """
        # All exits use limit orders (maker fee)
        return self.maker_fee_rate
    
    def update_trailing_stop(self, current_price: float, side: str):
        """Delegate to engine, sync trailing stop state back."""
        self.engine.update_trailing_stop(current_price, side, self.entry_price)
        self._sync_trailing_from_engine()

    def check_exit_conditions(self, current_price: float, side: str) -> Tuple[Optional[str], str, float]:
        """Delegate to engine with bar-based min-hold check."""
        min_hold_elapsed = self.hold_periods >= self.min_hold_periods
        result = self.engine.check_exit_conditions(
            current_price, side, self.entry_price, min_hold_elapsed
        )
        self._sync_trailing_from_engine()
        return result
    
    def update_portfolio(self, pnl_pct: float):
        """
        Update portfolio capital after a trade
        """
        # Update capital
        self.current_capital *= (1 + pnl_pct)
        
        # Update peak capital
        self.peak_capital = max(self.peak_capital, self.current_capital)
        
        # Update risk level
        self.update_risk_level()
    
    def reset_daily_tracking(self):
        """
        Reset daily tracking (call at start of each day).
        Assumes 1440 bars per day (1-minute bars).
        """
        self.daily_start_capital = self.current_capital
        self.daily_bar_count = 0
    
    # ==================== ENGINE SYNC HELPERS ====================

    def _sync_tp_sl_from_engine(self):
        """Copy TP/SL values from engine to self for backward compatibility."""
        self.take_profit_pct = self.engine.take_profit_pct
        self.stop_loss_pct = self.engine.stop_loss_pct
        self.trailing_stop_pct = self.engine.trailing_stop_pct

    def _sync_trailing_from_engine(self):
        """Copy trailing stop state from engine to self."""
        self.trailing_stop_price = self.engine.trailing_stop_price
        self.highest_price_since_entry = self.engine.highest_price_since_entry
        self.lowest_price_since_entry = self.engine.lowest_price_since_entry

    # ==================== END RISK MANAGEMENT METHODS ====================

    def _calculate_order_book_signal(
        self, 
        bid: float, 
        ask: float, 
        price: float,
        bid_depths: List[List[float]] = None,
        ask_depths: List[List[float]] = None,
        timestamp: float = None
    ) -> float:
        """
        Calculate order book imbalance signal using DYNAMIC number of levels.
        
        Uses avg_levels_filled_per_minute from OrderBookDynamics to determine
        how many levels to include in the imbalance calculation.
        
        signal = (bid_depth - ask_depth) / (bid_depth + ask_depth)
        
        Falls back to price momentum proxy if no depth data.
        
        Args:
            bid: Best bid price
            ask: Best ask price  
            price: Current trade price
            bid_depths: List of [price, quantity] for bid levels
            ask_depths: List of [price, quantity] for ask levels
            timestamp: Current timestamp for getting dynamic stats
        
        Returns:
            Signal in range [-1, 1]
        """
        self.bid_history.append(bid)
        self.ask_history.append(ask)
        self.price_history.append(price)
        self.engine.price_history.append(price)

        # Use real order book depth if available
        if bid_depths is not None and ask_depths is not None:
            try:
                # Get dynamic number of levels from OrderBookDynamics
                # This adapts to market velocity - fast markets look at more levels
                stats = self.orderbook_dynamics.get_stats(timestamp)
                avg_levels = stats.avg_levels_filled_per_minute
                
                # Use avg_levels_filled_per_minute with minimum of 5
                # No maximum - use as many levels as the market is consuming
                if avg_levels > 0:
                    num_levels = max(5, round(avg_levels))
                else:
                    num_levels = 5  # Default fallback
                
                # Sum volume at top N levels - N is now dynamic
                bid_depth = sum([float(level[1]) for level in bid_depths[:num_levels]])
                ask_depth = sum([float(level[1]) for level in ask_depths[:num_levels]])
                
                if bid_depth + ask_depth == 0:
                    return 0.0
                
                # Same formula as live: (bid - ask) / (bid + ask)
                return (bid_depth - ask_depth) / (bid_depth + ask_depth)
                
            except (IndexError, TypeError, ValueError) as e:
                logger.debug(f"Error calculating depth imbalance: {e}, falling back to proxy")
        
        # Fallback: Price momentum proxy (only when no orderbook data)
        if len(self.price_history) < 10:
            return 0.0
        
        prices = list(self.price_history)
        short_ma = np.mean(prices[-5:])
        long_ma = np.mean(prices[-20:]) if len(prices) >= 20 else np.mean(prices)
        
        if long_ma == 0:
            return 0.0
        
        momentum = (short_ma - long_ma) / long_ma
        return np.clip(momentum * 100, -1.0, 1.0)
    
    def _calculate_volume_signal_strength(self, volume_signals: List[VolumeSignal]) -> float:
        """Delegate to engine."""
        return self.engine.calculate_volume_signal_strength(volume_signals)

    def _calculate_volume_confirmation(
        self, order_book_signal: float, volume_signals: List[VolumeSignal],
        current_price: float, timestamp: float = None
    ) -> float:
        """Delegate to engine."""
        return self.engine.calculate_volume_confirmation(order_book_signal, volume_signals, current_price, timestamp)

    def _weighted_average_combination_with_velocity(
        self, order_book_signal: float, volume_signal: float,
        volume_confirmation: float, velocity_direction: float
    ) -> float:
        """Delegate to engine."""
        return self.engine.weighted_average_combination_with_velocity(
            order_book_signal, volume_signal, volume_confirmation, velocity_direction
        )

    def _multiplicative_combination(
        self, order_book_signal: float, volume_signal: float, volume_confirmation: float
    ) -> float:
        """Delegate to engine."""
        return self.engine.multiplicative_combination(order_book_signal, volume_signal, volume_confirmation)

    def _calculate_overall_confidence(
        self, order_book_signal: float, volume_signal: float,
        volume_confirmation: float, volume_signals: List[VolumeSignal]
    ) -> float:
        """Delegate to engine."""
        return self.engine.calculate_overall_confidence(
            order_book_signal, volume_signal, volume_confirmation, volume_signals
        )

    def _should_volume_veto(self, volume_signals: List[VolumeSignal], order_book_signal: float) -> bool:
        """Delegate to engine."""
        return self.engine.should_volume_veto(volume_signals, order_book_signal)

    def _calculate_expected_value(self, strength: float, confidence: float, volume_confirmation: float) -> tuple:
        """Delegate to engine."""
        return self.engine.calculate_expected_value(strength, confidence, volume_confirmation)
    
    def _check_minimum_volume(self, timestamp: float = None) -> float:
        """Check minimum volume requirements, return penalty factor"""
        penalty = 1.0
        
        # Check trade count like live bot
        trade_count = len(self.volume_analyzer.trade_history)
        if trade_count < self.min_trades_for_signal:
            penalty *= 0.5
        
        # Check volume relative to average - use 5 minute lookback like live bot
        volume_profile = self.volume_analyzer.get_volume_profile(
            lookback_minutes=5, 
            current_time=timestamp
        )
        if volume_profile:
            current_volume = volume_profile.get('total_volume', 0)
            # Use avg_volume key like live, fallback to avg_volume_1m
            avg_volume = self.volume_analyzer.volume_stats.get('avg_volume', 
                         self.volume_analyzer.volume_stats.get('avg_volume_1m', current_volume))
            if avg_volume and avg_volume > 0 and current_volume < avg_volume * self.min_volume_multiplier:
                penalty *= 0.7
        
        return penalty
    
    def generate_signal(
        self,
        timestamp: float,
        price: float,
        bid: float,
        ask: float,
        trade_side: str,
        trade_quantity: float,
        bid_depths: List[List[float]] = None,
        ask_depths: List[List[float]] = None
    ) -> Optional[Dict]:
        """
        Generate trading signal based on current market state.
        
        Args:
            timestamp: Trade timestamp
            price: Current trade price
            bid: Best bid price
            ask: Best ask price
            trade_side: 'buy' or 'sell'
            trade_quantity: Trade quantity
            bid_depths: Optional list of [price, qty] for bid levels (for real depth signal)
            ask_depths: Optional list of [price, qty] for ask levels (for real depth signal)
        
        Returns:
            Dict with signal info or None
        """
        # Add trade to volume analyzer
        self.volume_analyzer.add_trade(timestamp, trade_side, price, trade_quantity)
        
        # Calculate dynamic threshold once (used for both orderbook and volume if enabled)
        dynamic_threshold = self.calculate_dynamic_threshold()
        
        # Set volume analyzer's threshold mode before generating signals
        if self.use_dynamic_volume_threshold:
            self.volume_analyzer.set_dynamic_threshold(dynamic_threshold, use_dynamic=True)
        else:
            self.volume_analyzer.set_dynamic_threshold(self.base_threshold, use_dynamic=False)
        
        # Check spread
        if bid > 0 and ask > 0:
            spread_pct = (ask - bid) / bid
            if spread_pct > self.max_spread_pct:
                return None
        
        # Generate volume signals (uses dynamic or static threshold based on config)
        volume_signals = self.volume_analyzer.generate_signals(timestamp)
        
        # Calculate order book signal - uses DYNAMIC number of levels based on avg_levels_filled_per_minute
        raw_order_book_signal = self._calculate_order_book_signal(
            bid, ask, price, bid_depths, ask_depths, timestamp
        )
        
        # Apply threshold to order book signal (static or dynamic based on config)
        # Base threshold is 0.3, dynamic adjusts by volatility (0.5x to 2.0x)
        if self.use_dynamic_orderbook_threshold:
            orderbook_threshold = dynamic_threshold
        else:
            orderbook_threshold = self.base_threshold
        
        if abs(raw_order_book_signal) < orderbook_threshold:
            order_book_signal = 0.0  # Signal too weak, treat as no signal
        else:
            order_book_signal = raw_order_book_signal
        
        # Get velocity direction from OrderBookDynamics
        # This measures which side of the order book is being consumed (flow direction)
        velocity_data = self.orderbook_dynamics.get_velocity_direction(
            current_timestamp=timestamp,
            lookback_seconds=60.0  # 1 minute lookback
        )
        velocity_direction = velocity_data['direction']  # [-1, +1]
        
        # Calculate volume signal strength
        volume_signal_strength = self._calculate_volume_signal_strength(volume_signals)
        
        # Calculate volume confirmation
        volume_confirmation = self._calculate_volume_confirmation(
            order_book_signal, volume_signals, price, timestamp
        )
        
        # Combine signals - support both methods like live bot
        # Now includes velocity_direction as a 4th component
        if self.signal_combination_method == 'weighted_average':
            combined_strength = self._weighted_average_combination_with_velocity(
                order_book_signal, volume_signal_strength, volume_confirmation, velocity_direction
            )
        elif self.signal_combination_method == 'multiplicative':
            combined_strength = self._multiplicative_combination(
                order_book_signal, volume_signal_strength, volume_confirmation
            )
        else:
            combined_strength = order_book_signal  # Fallback
        
        # Determine signal type VolumeEnhancedBot
        # Live uses static 0.1 threshold for signal LABELING (Stage 1)
        # The actual trade filter is strength > 0.3 in on_bar() (Stage 2)
        signal_type = 'hold'
        if combined_strength > 0.1:
            signal_type = 'buy'
        elif combined_strength < -0.1:
            signal_type = 'sell'
        
        # Calculate confidence
        confidence = self._calculate_overall_confidence(
            order_book_signal, volume_signal_strength, volume_confirmation, volume_signals
        )
        
        # Apply volume penalty
        volume_penalty = self._check_minimum_volume(timestamp)
        confidence *= volume_penalty
        
        # Apply volume veto
        # Note: Live bot only reduces strength, does NOT change signal_type here
        vetoed = False
        if self._should_volume_veto(volume_signals, order_book_signal):
            vetoed = True
            signal_type = 'hold'
            combined_strength *= 0.0
        
        # Create signal record for calibration
        signal_record = SignalRecord(
            timestamp=timestamp,
            signal_type=signal_type,
            signal_strength=abs(combined_strength),
            signal_confidence=confidence,
            order_book_signal=order_book_signal,
            volume_signal=volume_signal_strength,
            volume_confirmation=volume_confirmation,
            entry_price=price,
            volume_signals_count=len(volume_signals),
            metadata={
                'volume_penalty': volume_penalty,
                'spread_pct': (ask - bid) / bid if bid > 0 else 0,
                'vetoed': vetoed
            }
        )
        
        # Record all signals for analysis
        self.signal_records.append(signal_record)
        
        if signal_type == 'hold':
            return None
        
        # Volume Confirmation Filter: Require stronger volume backing for trade entry
        # Skip trades where volume doesn't strongly confirm the signal
        if volume_confirmation < self.min_volume_confirmation_threshold:
            return None  # Skip weak volume confirmation trades
        
        return {
            'signal_type': signal_type,
            'strength': abs(combined_strength),
            'confidence': confidence,
            'signal_record': signal_record
        }
    
    def on_bar(
        self,
        timestamp: float,
        open_price: float,
        high: float,
        low: float,
        close: float,
        volume: float,
        buy_volume: float,
        sell_volume: float,
        trade_count: int,
        bid_depths: List[List[float]] = None,
        ask_depths: List[List[float]] = None
    ) -> Optional[Dict]:
        """
        Process a single bar of data and return trading action.
        
        Includes FULL RISK MANAGEMENT matching live trading:
        - Circuit breaker checks
        - Trailing stops
        - Position size limits
        - Trade validation
        - Risk level adjustments
        
        Args:
            timestamp: Bar timestamp
            open_price: Bar open price
            high: Bar high price
            low: Bar low price  
            close: Bar close price
            volume: Total bar volume
            buy_volume: Buy volume
            sell_volume: Sell volume
            trade_count: Number of trades in bar
            bid_depths: Optional list of [price, qty] for bid levels (for real depth signal)
            ask_depths: Optional list of [price, qty] for ask levels (for real depth signal)
        
        Returns:
            Dict with action ('open', 'close') and details, or None
        """
        # Update bar counter
        self.current_bar += 1
        self.daily_bar_count += 1
        
        # Reset daily tracking (assume 1440 bars = 1 day for 1-minute bars)
        if self.daily_bar_count >= 1440:
            self.reset_daily_tracking()
        
        # Check circuit breaker FIRST
        if self.check_circuit_breaker():
            return None  # Trading halted
        
        # Simulate bid/ask from OHLC if not provided via depths
        bid_prices_list = []
        bid_volumes_list = []
        ask_prices_list = []
        ask_volumes_list = []
        
        if bid_depths and len(bid_depths) > 0:
            bid = float(bid_depths[0][0])
            # Extract full depth data for OrderBookDynamics
            for level in bid_depths:
                bid_prices_list.append(float(level[0]))
                bid_volumes_list.append(float(level[1]) if len(level) > 1 else 0.0)
        else:
            spread = (high - low) * 0.01  # Approximate spread
            bid = close - spread / 2
            
        if ask_depths and len(ask_depths) > 0:
            ask = float(ask_depths[0][0])
            # Extract full depth data for OrderBookDynamics
            for level in ask_depths:
                ask_prices_list.append(float(level[0]))
                ask_volumes_list.append(float(level[1]) if len(level) > 1 else 0.0)
        else:
            spread = (high - low) * 0.01
            ask = close + spread / 2
        
        # Feed data to OrderBookDynamics for historical TP/SL calculation
        if bid_prices_list and ask_prices_list:
            self.orderbook_dynamics.add_orderbook_snapshot(
                timestamp=timestamp,
                bid_prices=bid_prices_list,
                bid_volumes=bid_volumes_list,
                ask_prices=ask_prices_list,
                ask_volumes=ask_volumes_list
            )
        
        # Add simulated trades to volume analyzer AND OrderBookDynamics
        if trade_count > 0:
            avg_trade_size = volume / trade_count
            # Simulate buy trades
            buy_trades = int(trade_count * (buy_volume / (buy_volume + sell_volume + 0.001)))
            for i in range(min(buy_trades, 10)):  # Limit for performance
                self.volume_analyzer.add_trade(timestamp, 'buy', close, avg_trade_size)
                # Feed to OrderBookDynamics (less frequently to save CPU)
                if i == 0:
                    self.orderbook_dynamics.add_trade(timestamp, close, avg_trade_size * buy_trades, 'buy')
            
            # Simulate sell trades
            sell_trades = trade_count - buy_trades
            for i in range(min(sell_trades, 10)):
                self.volume_analyzer.add_trade(timestamp, 'sell', close, avg_trade_size)
                if i == 0:
                    self.orderbook_dynamics.add_trade(timestamp, close, avg_trade_size * sell_trades, 'sell')
        
        # Check existing position first
        if self.current_position is not None:
            self.hold_periods += 1
            
            # Check ALL exit conditions including TRAILING STOP
            # Returns (exit_reason, outcome, net_pnl_pct) with correct fees per exit type
            exit_reason, outcome, pnl_pct = self.check_exit_conditions(close, self.current_position)
            
            if exit_reason:
                # Update portfolio with realized P&L (fees already deducted in check_exit_conditions)
                self.update_portfolio(pnl_pct)
                
                # Record trade result
                if self.current_signal_record:
                    trade_result = TradeResult(
                        signal_record=self.current_signal_record,
                        exit_price=close,
                        exit_timestamp=timestamp,
                        outcome=outcome,
                        pnl_pct=pnl_pct,
                        hold_duration=timestamp - self.entry_time
                    )
                    self.trade_results.append(trade_result)
                
                # Reset position and trailing stop tracking
                side = self.current_position
                self.current_position = None
                self.entry_price = 0.0
                self.entry_time = 0.0
                self.hold_periods = 0
                self.current_signal_record = None
                self.trailing_stop_price = 0.0
                self.highest_price_since_entry = 0.0
                self.lowest_price_since_entry = float('inf')
                self.engine.reset_trailing_stop()

                return {
                    'action': 'close',
                    'side': side,
                    'price': close,
                    'reason': exit_reason,
                    'pnl_pct': pnl_pct,
                    'risk_level': self.risk_level
                }
        
        # Generate new signal if no position
        if self.current_position is None:
            # ENTRY COOLDOWN CHECK
            # Live uses time-based cooldown, backtest uses bar-based (equivalent)
            bars_since_last_entry = self.current_bar - self.last_entry_bar_index
            if bars_since_last_entry < self.entry_cooldown_bars:
                return None  # Cooldown not elapsed yet
            
            signal = self.generate_signal(
                timestamp=timestamp,
                price=close,
                bid=bid,
                ask=ask,
                trade_side='buy' if buy_volume > sell_volume else 'sell',
                trade_quantity=volume / max(trade_count, 1),
                bid_depths=bid_depths,
                ask_depths=ask_depths
            )
            
            if signal and signal['strength'] > self.calculate_dynamic_threshold() and signal['confidence'] > self.min_volume_confidence:
                # Calculate Expected Value BEFORE trading
                ev, should_trade = self._calculate_expected_value(
                    signal['strength'],
                    signal['confidence'],
                    signal['signal_record'].volume_confirmation
                )
                
                if not should_trade:
                    # Skip trade due to negative/low expected value
                    return None
                
                # Calculate position size using volatility-based sizing
                position_size = self.calculate_position_size(close, signal['strength'])
                
                # Apply confidence adjustment to position size
                position_size = position_size * signal['confidence']
                
                # Validate trade
                side = 'long' if signal['signal_type'] == 'buy' else 'short'
                can_trade, msg = self.validate_trade(side, position_size, close)
                
                if can_trade and position_size > 0:
                    # Set dynamic TP/SL based on historical order book dynamics + spread/fees
                    dynamic_levels = self.set_trade_tp_sl(bid, ask, timestamp)
                    
                    self.current_position = side
                    self.entry_price = close
                    self.entry_time = timestamp
                    self.hold_periods = 0
                    self.current_signal_record = signal['signal_record']
                    
                    # Update entry cooldown tracking
                    self.last_entry_bar_index = self.current_bar
                    
                    # Initialize trailing stop tracking (both self and engine)
                    self.highest_price_since_entry = close
                    self.lowest_price_since_entry = close
                    self.trailing_stop_price = 0.0
                    self.engine.reset_trailing_stop(close)
                    
                    return {
                        'action': 'open',
                        'side': self.current_position,
                        'price': close,
                        'strength': signal['strength'],
                        'confidence': signal['confidence'],
                        'position_size': position_size,
                        'risk_level': self.risk_level,
                        'take_profit_pct': self.take_profit_pct,
                        'stop_loss_pct': self.stop_loss_pct,
                        'trailing_stop_pct': self.trailing_stop_pct,
                        'tp_sl_source': dynamic_levels.get('source', 'static'),
                        'tp_sl_confidence': dynamic_levels.get('confidence', 'low'),
                        'is_dynamic_tp_sl': dynamic_levels.get('is_dynamic', False)
                    }
        
        return None
    
    def get_calibration_data(self) -> Dict:
        """Get data for parameter calibration"""
        return {
            'signal_records': self.signal_records,
            'trade_results': self.trade_results,
            'total_signals': len(self.signal_records),
            'total_trades': len(self.trade_results),
            'parameters': {
                'volume_signal_weight': self.volume_signal_weight,
                'volume_confirmation_weight': self.volume_confirmation_weight,
                'order_book_weight': self.order_book_weight,
                'base_threshold': self.base_threshold,  # Base threshold (dynamic threshold calculated from this)
                'target_volatility': self.target_volatility,
                'min_volume_confidence': self.min_volume_confidence,
                # Dynamic threshold flags
                'use_dynamic_orderbook_threshold': self.use_dynamic_orderbook_threshold,
                'use_dynamic_volume_threshold': self.use_dynamic_volume_threshold,
                # Dynamic TP/SL parameters
                'use_dynamic_tp_sl': self.use_dynamic_tp_sl,
                'static_stop_loss_pct': self.static_stop_loss_pct,
                'static_take_profit_pct': self.static_take_profit_pct,
                'static_trailing_stop_pct': self.static_trailing_stop_pct,
                'current_stop_loss_pct': self.stop_loss_pct,
                'current_take_profit_pct': self.take_profit_pct,
                'current_trailing_stop_pct': self.trailing_stop_pct,
                'target_rr_ratio': self.target_rr_ratio,
                'min_edge_pct': self.min_edge_pct,
                # Fee structure
                'maker_fee_rate': self.maker_fee_rate,
                'taker_fee_rate': self.taker_fee_rate,
                # Risk management parameters
                'circuit_breaker_loss_pct': self.circuit_breaker_loss_pct,
                'max_position_size_pct': self.max_position_size_pct,
                'max_total_exposure_pct': self.max_total_exposure_pct,
                'max_daily_loss_pct': self.max_daily_loss_pct,
                'max_drawdown_pct': self.max_drawdown_pct,
                'max_volatility': self.max_volatility
            },
            # Portfolio state
            'portfolio': {
                'initial_capital': self.initial_capital,
                'current_capital': self.current_capital,
                'peak_capital': self.peak_capital,
                'current_drawdown': (self.peak_capital - self.current_capital) / self.peak_capital if self.peak_capital > 0 else 0,
                'risk_level': self.risk_level,
                'circuit_breaker_active': self.circuit_breaker_active
            }
        }

class BookDepthStrategy(CompositeSignalStrategy):
    """
    Composite Signal Strategy with Real Book Depth Data
    
    Extends CompositeSignalStrategy to use actual historical book depth data
    instead of price-momentum proxy for order book signals.
    
    This provides more realistic backtesting by using real order book
    imbalance data from Binance Vision.
    """
    
    def __init__(
        self,
        # Import BookDepthAnalyzer at runtime to avoid circular imports
        book_depth_analyzer=None,
        # BookDepth signal weights
        depth_signal_weight: float = 0.4,  # Weight for book depth signal
        depth_confidence_weight: float = 0.3,  # Additional weight for depth confidence
        
        # All other params from parent
        **kwargs
    ):
        """
        Initialize strategy with book depth support.
        
        Args:
            book_depth_analyzer: BookDepthAnalyzer instance with loaded data
            depth_signal_weight: Weight for book depth signal in combined calculation
            depth_confidence_weight: Additional confidence from depth alignment
            **kwargs: All parameters from CompositeSignalStrategy
        """
        # Initialize parent
        super().__init__(**kwargs)
        
        # Book depth components
        self.book_depth_analyzer = book_depth_analyzer
        self.depth_signal_weight = depth_signal_weight
        self.depth_confidence_weight = depth_confidence_weight
        
        # Recalculate weights for 4-signal combination (depth replaces OB)
        # Default: depth=0.4, volume_signal=0.25, volume_confirmation=0.35, velocity=0.25
        total_signal_weight = (
            self.depth_signal_weight +
            self.volume_signal_weight +
            self.volume_confirmation_weight +
            self.velocity_weight
        )

        # Normalize all 4 weights to sum to 1.0
        if total_signal_weight != 1.0 and total_signal_weight > 0:
            self.depth_signal_weight /= total_signal_weight
            self.volume_signal_weight /= total_signal_weight
            self.volume_confirmation_weight /= total_signal_weight
            self.velocity_weight /= total_signal_weight

        # Remove order_book_weight from parent since we use depth_signal_weight
        self.order_book_weight = 0.0
        
        # Book depth metrics cache (for current timestamp)
        self._current_depth_metrics = None
        self._current_depth_timestamp = None
        
        # Track if we're using real depth data
        self.using_real_depth = book_depth_analyzer is not None
        
        logger.info(f"BookDepthStrategy initialized")
        logger.info(f"  Using real depth data: {self.using_real_depth}")
        logger.info(f"  Signal weights: depth={self.depth_signal_weight:.2f}, "
                   f"volume={self.volume_signal_weight:.2f}, "
                   f"confirmation={self.volume_confirmation_weight:.2f}")
    
    def set_book_depth_analyzer(self, analyzer):
        """
        Set or update the book depth analyzer.
        
        Args:
            analyzer: BookDepthAnalyzer instance
        """
        self.book_depth_analyzer = analyzer
        self.using_real_depth = analyzer is not None
    
    def _get_depth_metrics_for_timestamp(self, timestamp: float):
        """
        Get book depth metrics for a specific timestamp.
        
        Uses cached metrics if timestamp matches, otherwise looks up
        the nearest available snapshot.
        """
        if self.book_depth_analyzer is None:
            return None
        
        # Check cache
        if (self._current_depth_timestamp is not None and 
            abs(self._current_depth_timestamp - timestamp) < 1.0):
            return self._current_depth_metrics
        
        # Look up in analyzer's history
        # Find the most recent snapshot at or before this timestamp
        metrics_history = self.book_depth_analyzer.metrics_history
        
        if not metrics_history:
            return None
        
        # Binary search would be faster, but linear is fine for now
        best_metrics = None
        for metrics in metrics_history:
            if metrics.timestamp <= timestamp:
                best_metrics = metrics
            else:
                break
        
        # Cache result
        if best_metrics:
            self._current_depth_metrics = best_metrics
            self._current_depth_timestamp = timestamp
        
        return best_metrics
    
    def _calculate_order_book_signal(self, bid: float, ask: float, price: float,
                                     bid_depths=None, ask_depths=None,
                                     timestamp: float = None) -> float:
        """
        Override parent method to use real book depth data when available.

        Falls back to price-momentum proxy if no depth data.
        """
        # Try to get real depth signal first
        if self.book_depth_analyzer is not None:
            signal, confidence = self.book_depth_analyzer.get_current_signal()
            if confidence > 0.1:  # Valid signal
                return signal

        # Fall back to parent's price-momentum proxy
        return super()._calculate_order_book_signal(bid, ask, price, bid_depths, ask_depths, timestamp)
    
    def _calculate_depth_signal(self, timestamp: float) -> Tuple[float, float]:
        """
        Calculate order book depth signal from real data.
        
        Returns:
            Tuple of (signal, confidence) where signal is [-1, 1]
        """
        if self.book_depth_analyzer is None:
            return 0.0, 0.0
        
        return self.book_depth_analyzer.get_current_signal()
    
    def _weighted_average_combination_with_velocity(
        self, 
        order_book_signal: float,
        volume_signal: float, 
        volume_confirmation: float,
        velocity_direction: float
    ) -> float:
        """
        Override to use depth_signal_weight instead of ob_weight.
        
        When using real depth data, order_book_signal already contains
        the depth-based signal. Uses configurable weights.
        """
        combined = (
            self.depth_signal_weight * order_book_signal +
            self.volume_signal_weight * volume_signal +
            self.volume_confirmation_weight * volume_confirmation +
            self.velocity_weight * velocity_direction
        )
        return np.clip(combined, -1.0, 1.0)
    
    def _calculate_overall_confidence(
        self,
        order_book_signal: float,
        volume_signal: float,
        volume_confirmation: float,
        volume_signals: List[VolumeSignal]
    ) -> float:
        """
        Override to incorporate book depth confidence.
        """
        # Get base confidence from parent
        base_confidence = super()._calculate_overall_confidence(
            order_book_signal, volume_signal, volume_confirmation, volume_signals
        )
        
        # Add depth-specific confidence if using real data
        if self.book_depth_analyzer is not None:
            _, depth_confidence = self.book_depth_analyzer.get_current_signal()
            
            # Combine confidences
            combined_confidence = (
                (1 - self.depth_confidence_weight) * base_confidence +
                self.depth_confidence_weight * depth_confidence
            )
            
            # Bonus for signal alignment between depth and volume
            depth_signal, _ = self._calculate_depth_signal(0)  # timestamp not used here
            if (depth_signal > 0 and volume_signal > 0) or (depth_signal < 0 and volume_signal < 0):
                combined_confidence *= 1.15
            
            return min(combined_confidence, 1.0)
        
        return base_confidence
    
    def _check_depth_liquidity(self, trade_size: float, side: str) -> Dict:
        """
        Check if there's sufficient liquidity for the trade.
        
        Args:
            trade_size: Size of trade in base currency
            side: 'buy' or 'sell'
            
        Returns:
            Dict with liquidity analysis
        """
        if self.book_depth_analyzer is None:
            return {'sufficient': True, 'slippage_estimate': 0.0}
        
        liquidity = self.book_depth_analyzer.get_liquidity_for_size(trade_size, side)
        
        return {
            'sufficient': liquidity.get('sufficient_liquidity', True),
            'slippage_estimate': liquidity.get('estimated_slippage_pct', 0.0),
            'depth_at_1pct': liquidity.get('depth_at_1pct', 0.0)
        }
    
    def generate_signal(
        self,
        timestamp: float,
        price: float,
        bid: float,
        ask: float,
        trade_side: str,
        trade_quantity: float,
        bid_depths: List[List[float]] = None,
        ask_depths: List[List[float]] = None
    ) -> Optional[Dict]:
        """
        Generate trading signal with book depth integration.

        Extends parent to include depth-based metrics in signal.
        """
        # Call parent's generate_signal
        signal = super().generate_signal(
            timestamp, price, bid, ask, trade_side, trade_quantity,
            bid_depths=bid_depths, ask_depths=ask_depths
        )
        
        # Add depth-specific info to signal
        if signal and self.book_depth_analyzer is not None:
            depth_signal, depth_confidence = self._calculate_depth_signal(timestamp)
            
            # Get depth metrics
            metrics = self._get_depth_metrics_for_timestamp(timestamp)
            
            if metrics:
                signal['depth_signal'] = depth_signal
                signal['depth_confidence'] = depth_confidence
                signal['depth_imbalance_1pct'] = metrics.imbalance_1pct
                signal['depth_imbalance_5pct'] = metrics.imbalance_5pct
                signal['liquidity_score'] = metrics.overall_liquidity_score
                signal['using_real_depth'] = True
            
            # Update signal record metadata
            if signal.get('signal_record'):
                signal['signal_record'].metadata.update({
                    'depth_signal': depth_signal,
                    'depth_confidence': depth_confidence,
                    'using_real_depth': True
                })
        
        return signal
    
    def process_book_depth_snapshot(
        self,
        timestamp: float,
        bid_depths: Dict[int, float],
        ask_depths: Dict[int, float],
        bid_notionals: Dict[int, float] = None,
        ask_notionals: Dict[int, float] = None
    ):
        """
        Process a book depth snapshot during backtesting.
        
        Call this method to feed book depth data into the analyzer
        when running backtests with real depth data.
        
        Args:
            timestamp: Unix timestamp
            bid_depths: {percentage: depth} for bid side (negative keys)
            ask_depths: {percentage: depth} for ask side (positive keys)
            bid_notionals: Optional notional values for bids
            ask_notionals: Optional notional values for asks
        """
        if self.book_depth_analyzer is None:
            from ..signals.book_depth_analyzer import BookDepthAnalyzer, BookDepthSnapshot
            self.book_depth_analyzer = BookDepthAnalyzer()
            self.using_real_depth = True

        from ..signals.book_depth_analyzer import BookDepthSnapshot
        
        snapshot = BookDepthSnapshot(
            timestamp=timestamp,
            bid_depth=bid_depths,
            ask_depth=ask_depths,
            bid_notional=bid_notionals or {},
            ask_notional=ask_notionals or {}
        )
        
        self.book_depth_analyzer.add_snapshot(snapshot)
    
    def reset(self):
        """Reset strategy state including depth analyzer"""
        super().reset()
        
        if self.book_depth_analyzer:
            self.book_depth_analyzer.reset()
        
        self._current_depth_metrics = None
        self._current_depth_timestamp = None
    
    def get_calibration_data(self) -> Dict:
        """Get calibration data including depth metrics"""
        data = super().get_calibration_data()
        
        # Add depth-specific parameters
        data['parameters'].update({
            'depth_signal_weight': self.depth_signal_weight,
            'depth_confidence_weight': self.depth_confidence_weight,
            'using_real_depth': self.using_real_depth
        })
        
        # Add depth statistics if available
        if self.book_depth_analyzer:
            data['depth_stats'] = {
                'total_snapshots': len(self.book_depth_analyzer.snapshot_history),
                'depth_mean': self.book_depth_analyzer.depth_stats.get('total_mean', 0),
                'depth_std': self.book_depth_analyzer.depth_stats.get('total_std', 0)
            }
        
        return data
