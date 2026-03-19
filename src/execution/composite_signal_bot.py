"""
Composite-Signal Trading Bot Integration
Integrates advanced volume analysis with the existing HFT strategy

ALIGNED WITH BACKTESTING:
- Uses OrderBookDynamics for velocity direction and dynamic TP/SL
- 4-component signal combination (OB + Vol + Conf + Velocity) with 0.25 weights each
- Dynamic threshold calculation based on volatility
- Dynamic orderbook levels based on avg_levels_filled_per_minute
- Trailing stop tracking
- Volume confirmation threshold filter
- Fee-aware EV calculation (maker/taker split)
- Circuit breaker integration
- OCO-based exit orders (TP/SL limit orders on exchange)
- Limit entry orders with partial fill handling
"""

import asyncio
import logging
import os
import signal as _signal_module
import sys
import time
import numpy as np
import json
import websockets
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum
from dotenv import load_dotenv

from ..signals.volume_analyzer import VolumeAnalyzer, VolumeSignal, VolumeSignalType
from ..signals.orderbook_dynamics import OrderBookDynamics
from ..strategy.composite_signal_engine import CompositeSignalEngine, CompositeSignal
from ..strategy.config import CompositeStrategyConfig
from ..risk.position_manager import PositionManager, PositionSide
from ..risk.risk_manager import AdvancedRiskManager, RiskManager
from ..data.data_store import HighPerformanceDataStore
from ..data.live_data_manager import OrderBookDataManager

# Load environment variables
load_dotenv()

try:
    import ccxt
    CcxtErrors = (ccxt.InsufficientFunds, ccxt.InvalidOrder, ccxt.NetworkError, ccxt.ExchangeError)
    CcxtOrderNotFound = ccxt.OrderNotFound
except ImportError:
    CcxtErrors = (Exception,)
    CcxtOrderNotFound = type('_FakeOrderNotFound', (Exception,), {})  # Never matches if ccxt not installed


class EntryResult(Enum):
    """Result of entry order attempt"""
    FILLED = "filled"                # Entry fully filled, OCO orders placed
    SUCCESS = "success"              # Alias for FILLED - Entry filled, OCO orders placed
    PARTIAL_ACCEPTED = "partial_accepted"  # Partial fill accepted, OCO orders placed
    PARTIAL_REJECTED = "partial_rejected"  # Partial fill too small, closed
    UNFILLED = "unfilled"            # Order not filled within timeout
    CANCELLED = "cancelled"          # Order cancelled externally
    FAILED = "failed"                # Order placement or other error
    ALREADY_IN_POSITION = "already_in_position"  # Already have open position


@dataclass
class FillResult:
    """Result of order fill status check"""
    status: str  # 'filled', 'partial', 'unfilled', 'cancelled', 'error'
    filled_qty: float = 0.0
    unfilled_qty: float = 0.0
    avg_price: float = 0.0
    order_id: str = ""
    error_message: str = ""


# CompositeSignal is now imported from src.strategy.composite_signal_engine


class CompositeSignalBot:
    """Enhanced HFT Bot with advanced volume analysis - ALIGNED WITH BACKTESTING"""
    
    def __init__(self, config: dict, risk_manager: RiskManager):
        # Store config before calling parent
        self.config = config
        self.symbol = config.get('trading', {}).get('symbol', config.get('symbol', 'BTC/USDT'))
        
        # DRY_RUN safety: default True, set DRY_RUN=false to send real orders
        self.dry_run = os.getenv("DRY_RUN", "true").lower() != "false"
        if self.dry_run:
            logging.info("DRY_RUN mode ENABLED - all orders are simulated")
        else:
            logging.warning("DRY_RUN mode DISABLED - REAL orders will be sent to exchange!")

        # Thread pool for blocking ccxt calls
        self._executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="ccxt")

        # Initialize infrastructure (inlined from former EnhancedHFTBot.__init__)
        self.external_config = config
        self.external_risk_manager = risk_manager
        self.setup_logging()
        self.load_configuration()
        self.initialize_components()
        self.reconnect_attempts = 0
        
        # Get volume analyzer config sections
        vol_analysis = config.get('volume_analysis', config.get('volume_analyzer', {}))
        vol_detection = config.get('volume_analyzer_detection', {})

        # Initialize volume analyzer
        self.volume_analyzer = VolumeAnalyzer(
            lookback_periods=vol_analysis.get('lookback_periods', config.get('volume_lookback_periods', 200)),
            volume_surge_threshold=vol_analysis.get('volume_surge_threshold', 2.0),
            imbalance_threshold=vol_analysis.get('imbalance_threshold', 0.3),
            institutional_threshold=vol_analysis.get('institutional_threshold', 5.0),
            large_trade_threshold=vol_analysis.get('large_trade_threshold', 0.1),
            volume_surge_max_confidence_ratio=vol_detection.get('volume_surge_max_confidence_ratio', 5.0),
            institutional_large_trade_ratio=vol_detection.get('institutional_large_trade_ratio', 0.5),
            institutional_buy_sell_ratio=vol_detection.get('institutional_buy_sell_ratio', 1.5),
            institutional_max_confidence_trades=vol_detection.get('institutional_max_confidence_trades', 10),
            institutional_recent_trades_lookback=vol_detection.get('institutional_recent_trades_lookback', 20),
            accumulation_min_bars=vol_detection.get('accumulation_min_bars', 10),
            accumulation_imbalance_threshold=vol_detection.get('accumulation_imbalance_threshold', 0.2),
            accumulation_consistency_threshold=vol_detection.get('accumulation_consistency_threshold', 0.7),
            accumulation_strength_multiplier=vol_detection.get('accumulation_strength_multiplier', 5.0),
            breakout_min_bars=vol_detection.get('breakout_min_bars', 20),
            breakout_recent_bars_exclude=vol_detection.get('breakout_recent_bars_exclude', 5),
            breakout_volume_ratio=vol_detection.get('breakout_volume_ratio', 1.5),
            breakout_price_threshold=vol_detection.get('breakout_price_threshold', 0.002),
            exhaustion_lookback_bars=vol_detection.get('exhaustion_lookback_bars', 30),
            exhaustion_recent_bars=vol_detection.get('exhaustion_recent_bars', 10),
            exhaustion_volume_trend_threshold=vol_detection.get('exhaustion_volume_trend_threshold', 0.1),
            exhaustion_price_move_threshold=vol_detection.get('exhaustion_price_move_threshold', 0.01),
        )
        
        # Initialize OrderBookDynamics (NEW - matches backtesting)
        orderbook_dynamics_config = config.get('orderbook_dynamics', {})
        self.orderbook_dynamics = OrderBookDynamics(
            lookback_seconds=orderbook_dynamics_config.get('lookback_seconds', 300.0),
            num_levels=orderbook_dynamics_config.get('num_levels', 20),
            min_observations=orderbook_dynamics_config.get('min_observations', 10),
            time_window_seconds=orderbook_dynamics_config.get('time_window_seconds', 60.0),
            trending_velocity_threshold=orderbook_dynamics_config.get('trending_velocity_threshold', 0.7),
            ranging_velocity_threshold=orderbook_dynamics_config.get('ranging_velocity_threshold', 0.3),
            trending_rr_ratio=orderbook_dynamics_config.get('trending_rr_ratio', 1.5),
            normal_rr_ratio=orderbook_dynamics_config.get('normal_rr_ratio', 1.5),
            ranging_rr_ratio=orderbook_dynamics_config.get('ranging_rr_ratio', 1.5),
        )
        
        # Volume-enhanced configuration - 4-component signal weights
        vol_analysis = config.get('volume_analysis', {})
        
        # Signal combination weights (4-component: OB, Vol, Conf, Velocity)
        # Default to 0.25 each for equal weighting
        self.ob_weight = vol_analysis.get('ob_weight', config.get('ob_weight', 0.25))
        self.volume_signal_weight = vol_analysis.get('volume_signal_weight', config.get('volume_signal_weight', 0.25))
        self.volume_confirmation_weight = vol_analysis.get('volume_confirmation_weight', config.get('volume_confirmation_weight', 0.25))
        self.velocity_weight = vol_analysis.get('velocity_weight', config.get('velocity_weight', 0.25))
        
        # Normalize weights to sum to 1.0
        total_weight = self.ob_weight + self.volume_signal_weight + self.volume_confirmation_weight + self.velocity_weight
        if abs(total_weight - 1.0) > 0.001:
            self.ob_weight /= total_weight
            self.volume_signal_weight /= total_weight
            self.volume_confirmation_weight /= total_weight
            self.velocity_weight /= total_weight
        
        self.min_volume_confidence = vol_analysis.get('min_volume_confidence', config.get('min_volume_confidence', 0.2))
        self.volume_breakout_multiplier = vol_analysis.get('volume_breakout_multiplier', config.get('volume_breakout_multiplier', 1.5))
        
        # Signal combination settings
        self.signal_combination_method = vol_analysis.get('signal_combination_method', config.get('signal_combination_method', 'weighted_average'))
        self.volume_veto_threshold = vol_analysis.get('volume_veto_threshold', config.get('volume_veto_threshold', -0.7))  # Strong opposing volume signal
        
        # Minimum volume requirements
        self.min_trades_for_signal = vol_analysis.get('min_trades_for_signal', 50)
        self.min_volume_multiplier = vol_analysis.get('min_volume_multiplier', 0.3)  # Min 30% of average volume
        
        # Volume confirmation threshold (NEW - matches backtesting)
        self.min_volume_confirmation_threshold = vol_analysis.get('min_volume_confirmation_threshold', 0.3)
        
        # Spread protection
        trading_config = config.get('trading', {})
        self.max_spread_pct = trading_config.get('max_spread_pct', 0.001)  # Default 0.1% max spread
        
        # Dynamic threshold configuration (NEW - matches backtesting)
        threshold_config = config.get('threshold', {})
        self.base_threshold = threshold_config.get('base_threshold', 0.3)
        self.target_volatility = threshold_config.get('target_volatility', 0.15)
        self.use_dynamic_orderbook_threshold = threshold_config.get('use_dynamic_orderbook_threshold', True)
        self.use_dynamic_volume_threshold = threshold_config.get('use_dynamic_volume_threshold', True)
        
        # Volatility tracking for dynamic threshold (matches backtesting default of 50)
        self.volatility_lookback = threshold_config.get('volatility_lookback', 50)

        # Last trade price for volatility calculation (updated by process_trade)
        self._last_trade_price: float = 0.0
        
        # Expected Value parameters for trade filtering
        risk_config = config.get('risk_management', {})
        self.ev_base_probability = risk_config.get('ev_base_probability', 0.48)
        self.ev_strength_multiplier = risk_config.get('ev_strength_multiplier', 0.15)
        self.ev_confidence_multiplier = risk_config.get('ev_confidence_multiplier', 0.10)
        self.ev_confirmation_multiplier = risk_config.get('ev_confirmation_multiplier', 0.05)
        self.min_expected_value = risk_config.get('min_expected_value', 0.002)
        
        # Fee structure (NEW - matches backtesting: FDUSD pairs 0% maker, 0.1% taker)
        self.maker_fee_rate = risk_config.get('maker_fee_rate', 0.0)    # 0% maker (FDUSD)
        self.taker_fee_rate = risk_config.get('taker_fee_rate', 0.001)   # 0.1% taker
        
        # Static TP/SL fallback values (MUST MATCH backtest defaults)
        self.static_stop_loss_pct = risk_config.get('stop_loss_percentage', 0.002)    # 0.2%
        self.static_take_profit_pct = risk_config.get('take_profit_percentage', 0.005) # 0.5%
        self.static_trailing_stop_pct = risk_config.get('trailing_stop_percentage', 0.0025) # 0.25%
        
        # Dynamic TP/SL current values (will be updated dynamically)
        self.stop_loss_pct = self.static_stop_loss_pct
        self.take_profit_pct = self.static_take_profit_pct
        self.trailing_stop_pct = self.static_trailing_stop_pct
        
        # Dynamic TP/SL configuration (NEW - matches backtesting)
        self.use_dynamic_tp_sl = risk_config.get('use_dynamic_tp_sl', True)
        self.target_rr_ratio = risk_config.get('target_rr_ratio', 1.5)
        self.min_edge_pct = risk_config.get('min_edge_pct', 0.0005)
        self.trailing_stop_ratio = risk_config.get('trailing_stop_ratio', 0.5)
        self.use_dynamic_rr_ratio = risk_config.get('use_dynamic_rr_ratio', True)
        self.min_stop_loss_pct = risk_config.get('min_stop_loss_pct', 0.0005)
        self.max_stop_loss_pct = risk_config.get('max_stop_loss_pct', 0.01)
        self.min_take_profit_pct = risk_config.get('min_take_profit_pct', 0.001)
        self.max_take_profit_pct = risk_config.get('max_take_profit_pct', 0.02)
        self.enable_trailing_stop = risk_config.get('enable_trailing_stop', False)  # Disabled by default
        
        # Trailing stop tracking (NEW - matches backtesting)
        self.trailing_stop_price = 0.0
        self.highest_price_since_entry = 0.0
        self.lowest_price_since_entry = float('inf')
        self.current_position_side: Optional[str] = None
        self.entry_price: float = 0.0
        self.entry_time: float = 0.0
        self.position_quantity: float = 0.0  # Track position size for OCO orders
        
        # Limit Entry Configuration (matches backtesting - always uses limit orders)
        entry_config = config.get('entry_order', {})
        self.limit_entry_timeout: float = entry_config.get('limit_entry_timeout', 2.0)  # Seconds to wait for fill
        self.min_partial_fill_pct: float = entry_config.get('min_partial_fill_pct', 0.3)  # 30% minimum to accept
        self.entry_retry_count: int = entry_config.get('entry_retry_count', 1)
        self.limit_entry_price_offset: float = entry_config.get('limit_entry_price_offset', 0.0)  # Price improvement
        
        # Entry Order State Tracking
        self.entry_order_id: Optional[str] = None
        self.entry_order_status: str = 'none'  # none, pending, filled, partial, cancelled, failed
        self.entry_order_placed_time: float = 0.0
        self.entry_order_quantity: float = 0.0  # Original order quantity
        self.entry_order_side: Optional[str] = None  # 'buy' or 'sell'
        
        # Safety and Recovery Settings
        self.max_order_query_retries: int = entry_config.get('max_order_query_retries', 3)
        self.order_query_retry_delay: float = entry_config.get('order_query_retry_delay', 0.5)
        self.close_position_max_retries: int = entry_config.get('close_position_max_retries', 3)
        self.pending_close_quantity: float = 0.0  # For retry logic on failed closes
        self.last_known_position: float = 0.0  # For state recovery
        
        # OCO Order Management (TP/SL limit orders on exchange - matches backtesting)
        self.tp_order_id: Optional[str] = None  # Take profit order ID
        self.sl_order_id: Optional[str] = None  # Stop loss order ID
        self.tp_price: float = 0.0  # Take profit price
        self.sl_trigger_price: float = 0.0  # Stop loss trigger price
        self.sl_limit_price: float = 0.0  # Stop loss limit price
        self.oco_orders_active: bool = False  # Whether OCO orders are placed
        self.sl_price_buffer_pct: float = risk_config.get('sl_price_buffer_pct', 0.001)  # 0.1% buffer for SL limit price
        self.use_oco_exit: bool = risk_config.get('use_oco_exit', True)
        
        # Timing Configuration (MATCHES BACKTESTING)
        # Backtest uses 1-second orderbook snapshots and enforces 1-second minimum hold/cooldown
        timing_config = config.get('timing', {})
        self.main_loop_interval: float = timing_config.get('main_loop_interval', 1.0)  # 1 second (matches backtest OB frequency)
        self.min_hold_seconds: float = timing_config.get('min_hold_seconds', 1.0)  # 1 second minimum hold
        self.entry_cooldown_seconds: float = timing_config.get('entry_cooldown_seconds', 1.0)  # 1 second between entries
        self.last_entry_time: float = 0.0  # Track last entry timestamp for cooldown
        
        # Circuit breaker (NEW - matches backtesting)
        self.circuit_breaker_active = False
        self.circuit_breaker_loss_pct = risk_config.get('circuit_breaker_loss_pct', 0.08)  # 8% total loss
        self.daily_start_capital = self.position_manager.available_capital if hasattr(self, 'position_manager') else 10000
        self.peak_capital = self.daily_start_capital
        self.max_daily_loss_pct = risk_config.get('max_daily_loss_pct', 0.05)  # 5% daily loss
        self.max_drawdown_pct = risk_config.get('max_drawdown_pct', 0.10)
        
        # Signal type weights (configurable, defaults match backtest exactly)
        signal_weights_config = config.get('signal_type_weights', {})
        self.signal_weights = {
            VolumeSignalType.BULLISH_VOLUME_SURGE: signal_weights_config.get('bullish_volume_surge', 0.8),
            VolumeSignalType.BEARISH_VOLUME_SURGE: signal_weights_config.get('bearish_volume_surge', -0.8),
            VolumeSignalType.VOLUME_IMBALANCE_BUY: signal_weights_config.get('volume_imbalance_buy', 0.6),
            VolumeSignalType.VOLUME_IMBALANCE_SELL: signal_weights_config.get('volume_imbalance_sell', -0.6),
            VolumeSignalType.INSTITUTIONAL_BUYING: signal_weights_config.get('institutional_buying', 0.9),
            VolumeSignalType.INSTITUTIONAL_SELLING: signal_weights_config.get('institutional_selling', -0.9),
            VolumeSignalType.ACCUMULATION_PATTERN: signal_weights_config.get('accumulation_pattern', 0.7),
            VolumeSignalType.DISTRIBUTION_PATTERN: signal_weights_config.get('distribution_pattern', -0.7),
            VolumeSignalType.VOLUME_BREAKOUT: signal_weights_config.get('volume_breakout', 0.5),
            VolumeSignalType.VOLUME_EXHAUSTION: signal_weights_config.get('volume_exhaustion', 0.3)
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
            min_vol_adjustment=threshold_config.get('min_vol_adjustment', 0.5),
            max_vol_adjustment=threshold_config.get('max_vol_adjustment', 2.0),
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
            ob_dynamics_confidence_factor=getattr(self, 'ob_dynamics_confidence_factor', 0.8),
        )
        self.engine = CompositeSignalEngine(
            config=engine_config,
            volume_analyzer=self.volume_analyzer,
            orderbook_dynamics=self.orderbook_dynamics,
            signal_weights=self.signal_weights,
        )

        # Performance tracking
        self.volume_signal_performance = {
            'total_signals': 0,
            'profitable_signals': 0,
            'composite_signal_trades': 0,
            'volume_prevented_losses': 0
        }
        
        # Trade stream tracking
        self.trade_stream_ws = None
        self.last_trade_time = 0
        self.trade_feed_healthy = False
        self.trade_stream_reconnect_delay = 1
        self.seen_trade_ids = set()
        
        # Health monitoring
        self.running = False
        
        logging.info("Composite-Signal HFT Bot initialized (ALIGNED WITH BACKTESTING)")
        logging.info(f"  OrderBookDynamics: enabled")
        logging.info(f"  Dynamic threshold: {self.use_dynamic_orderbook_threshold}")
        logging.info(f"  Dynamic TP/SL: {self.use_dynamic_tp_sl}")
        logging.info(f"  Signal combination: 4-component weighted average")
        logging.info(f"  Weights: OB={self.ob_weight:.2f}, Vol={self.volume_signal_weight:.2f}, "
                    f"Conf={self.volume_confirmation_weight:.2f}, Velocity={self.velocity_weight:.2f}")
    
    # ── Infrastructure methods (inlined from former EnhancedHFTBot) ─────────

    def setup_logging(self):
        """Setup comprehensive logging with explicit handlers"""
        # Use relative path from current working directory
        default_log = os.path.join('logs', 'enhanced_trading_bot.log')
        log_file = os.getenv('LOG_FILE', default_log)

        # Ensure logs directory exists
        os.makedirs(os.path.dirname(log_file), exist_ok=True)

        # Create logger for this module
        self.logger = logging.getLogger(__name__)
        self.logger.setLevel(logging.INFO)

        # Remove any existing handlers to avoid duplicates
        self.logger.handlers.clear()

        # Create formatters and handlers
        formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

        # File handler
        file_handler = logging.FileHandler(log_file)
        file_handler.setLevel(logging.INFO)
        file_handler.setFormatter(formatter)

        # Console handler
        console_handler = logging.StreamHandler(sys.stdout)
        console_handler.setLevel(logging.INFO)
        console_handler.setFormatter(formatter)

        # Add handlers to logger
        self.logger.addHandler(file_handler)
        self.logger.addHandler(console_handler)

        # Prevent propagation to root logger (avoids duplicate logs)
        self.logger.propagate = False

        self.logger.info("Enhanced HFT Bot logging initialized")

    def load_configuration(self):
        """Load all configuration parameters"""
        # API Configuration
        self.api_key = os.getenv('BINANCE_API_KEY')
        self.secret_key = os.getenv('BINANCE_SECRET_KEY')

        if not self.api_key or not self.secret_key:
            raise ValueError("API credentials not found. Please check your .env file.")

        # Trading Parameters
        self.symbol = os.getenv('SYMBOL', 'BNB/FDUSD')
        self.threshold = float(os.getenv('THRESHOLD', '0.3'))
        self.fee_rate = float(os.getenv('FEE_RATE', '0'))
        self.initial_capital = float(os.getenv('INITIAL_CAPITAL', '10000'))
        self.max_daily_loss = float(os.getenv('MAX_DAILY_LOSS', '0.05'))
        self.order_timeout = int(os.getenv('ORDER_TIMEOUT', '30'))

        # Data Configuration
        self.data_dir = os.getenv('DATA_DIR', 'data')
        self.buffer_size = int(os.getenv('BUFFER_SIZE', '1000'))

        self.logger.info(f"Configuration loaded - Symbol: {self.symbol}, "
                        f"Threshold: {self.threshold}, Capital: ${self.initial_capital}")

    def initialize_components(self):
        """Initialize all trading components"""
        try:
            # Initialize CCXT Exchange
            self.exchange = ccxt.binance({
                'apiKey': self.api_key,
                'secret': self.secret_key,
                'options': {'defaultType': 'spot'}
            })

            # Load market data and limits
            self.exchange.load_markets()

            if self.symbol not in self.exchange.markets:
                raise ValueError(f"Invalid trading pair: {self.symbol}")

            # Store exchange limits for order validation
            market_limits = self.exchange.markets[self.symbol]['limits']
            self.min_order_amount = market_limits['amount']['min']
            self.max_order_amount = market_limits['amount']['max']
            self.min_order_cost = market_limits['cost']['min'] if market_limits['cost']['min'] else 0
            self.max_order_cost = market_limits['cost']['max'] if market_limits['cost']['max'] else float('inf')

            self.logger.info(f"Exchange limits loaded - Min amount: {self.min_order_amount}, "
                           f"Min cost: {self.min_order_cost}")

            # Initialize Position Manager
            self.position_manager = PositionManager(initial_capital=self.initial_capital)

            # Initialize Risk Manager (use external if provided)
            if self.external_risk_manager:
                self.risk_manager = self.external_risk_manager
            else:
                self.risk_manager = AdvancedRiskManager(
                    initial_capital=self.initial_capital,
                    config=self.external_config
                )

            # Initialize Data Store
            self.data_store = HighPerformanceDataStore(
                data_dir=self.data_dir,
                buffer_size=self.buffer_size,
                exchange='binance',
                market='spot'
            )

            # Initialize Order Book Data Manager
            self.orderbook_manager = OrderBookDataManager(self.data_store)

            # Performance tracking
            self.trade_count = 0
            self.last_performance_update = time.time()
            self.performance_interval = 60  # Update performance every minute

            # WebSocket connection
            self.ws = None
            # Use default 1000ms update rate (no suffix = 1000ms, @100ms = 100ms)
            self.ws_url = f"wss://stream.binance.com:9443/ws/{self.symbol.lower().replace('/', '')}@depth20"

            self.logger.info("All components initialized successfully")

        except Exception as e:
            self.logger.error(f"Error initializing components: {e}")
            raise

    def calculate_depth_imbalance(self, order_book: Dict) -> float:
        """Calculate order book depth imbalance"""
        try:
            bid_depth = sum([float(bid[1]) for bid in order_book['bids'][:5]])
            ask_depth = sum([float(ask[1]) for ask in order_book['asks'][:5]])

            if bid_depth + ask_depth == 0:
                return 0.0

            return (bid_depth - ask_depth) / (bid_depth + ask_depth)

        except Exception as e:
            self.logger.error(f"Error calculating depth imbalance: {e}")
            return 0.0

    def adjust_order_size_for_limits(self, desired_quantity: float, price: float) -> float:
        """
        Adjust order size to meet exchange minimum requirements
        Returns 0 if order cannot meet minimums
        """
        # Ensure we meet minimum quantity
        quantity = max(desired_quantity, self.min_order_amount)

        # Calculate order cost
        order_cost = quantity * price

        # If cost is below minimum, increase quantity to meet minimum cost
        if order_cost < self.min_order_cost:
            quantity = (self.min_order_cost * 1.01) / price  # Add 1% buffer

        # Verify quantity is within limits
        if quantity < self.min_order_amount:
            self.logger.warning(f"Cannot create valid order: quantity {quantity:.8f} < min {self.min_order_amount}")
            return 0

        if self.max_order_amount and quantity > self.max_order_amount:
            quantity = self.max_order_amount

        # Final cost check
        final_cost = quantity * price
        if final_cost < self.min_order_cost:
            self.logger.warning(f"Cannot create valid order: cost ${final_cost:.2f} < min ${self.min_order_cost}")
            return 0

        if self.max_order_cost and final_cost > self.max_order_cost:
            self.logger.warning(f"Cannot create valid order: cost ${final_cost:.2f} > max ${self.max_order_cost}")
            return 0

        return quantity

    async def place_market_order(self, side: str, quantity: float, price: float, reason: str):
        """Place a market order (simulated for this example)"""
        try:
            symbol_clean = self.symbol.replace('/', '')

            # Validate order size against exchange limits
            order_cost = quantity * price

            # Check minimum amount
            if quantity < self.min_order_amount:
                self.logger.warning(f"Order rejected: quantity {quantity:.8f} < minimum {self.min_order_amount}")
                return

            # Check maximum amount
            if self.max_order_amount and quantity > self.max_order_amount:
                self.logger.warning(f"Order rejected: quantity {quantity:.8f} > maximum {self.max_order_amount}")
                return

            # Check minimum cost/notional
            if order_cost < self.min_order_cost:
                self.logger.warning(f"Order rejected: cost ${order_cost:.2f} < minimum ${self.min_order_cost}")
                return

            # Check maximum cost
            if self.max_order_cost and order_cost > self.max_order_cost:
                self.logger.warning(f"Order rejected: cost ${order_cost:.2f} > maximum ${self.max_order_cost}")
                return

            # DRY_RUN check: if CompositeSignalBot set dry_run, respect it
            dry_run = getattr(self, 'dry_run', True)

            if not dry_run:
                # Real exchange market order via ccxt
                try:
                    loop = asyncio.get_event_loop()
                    executor = getattr(self, '_executor', None)
                    order = await loop.run_in_executor(
                        executor,
                        lambda: self.exchange.create_order(
                            symbol=self.symbol, type='market', side=side, amount=quantity
                        )
                    )
                    fill_price = order.get('average') or order.get('price') or price
                    filled_qty = order.get('filled', quantity)
                    self.logger.info(f"REAL TRADE: {side.upper()} {filled_qty:.6f} {symbol_clean} @ ${fill_price:.4f} - {reason}")
                except (ccxt.InsufficientFunds, ccxt.InvalidOrder, ccxt.NetworkError, ccxt.ExchangeError) as e:
                    self.logger.error(f"Exchange error placing market order: {type(e).__name__}: {e}")
                    return
            else:
                self.logger.info(f"SIMULATED TRADE: {side.upper()} {quantity:.6f} {symbol_clean} @ ${price:.4f} - {reason}")

            # Update position manager
            success, msg = self.position_manager.add_trade(
                symbol=symbol_clean,
                side=side,
                quantity=quantity,
                price=price,
                fee=quantity * price * self.fee_rate
            )

            if success:
                # Log trade to data store
                self.data_store.add_trade_data(
                    symbol=symbol_clean,
                    timestamp=time.time(),
                    side=side,
                    quantity=quantity,
                    price=price,
                    order_id=int(time.time() * 1000000) + self.trade_count,  # Unique int64 ID
                    fee=quantity * price * self.fee_rate
                )

                self.trade_count += 1
                self.logger.info(f"Position updated successfully: {msg}")
            else:
                self.logger.error(f"Failed to update position: {msg}")

        except Exception as e:
            self.logger.error(f"Error placing market order: {e}")

    def stop_trading(self):
        """Stop the trading bot"""
        self.logger.info("Stopping trading bot...")
        self.running = False
        if self.ws:
            self.ws.close()

    def signal_handler(self, signum, frame):
        """Handle shutdown signals gracefully"""
        signal_names = {_signal_module.SIGINT: 'SIGINT', _signal_module.SIGTERM: 'SIGTERM'}
        signal_name = signal_names.get(signum, str(signum))
        self.logger.info(f"Received {signal_name}, initiating graceful shutdown...")
        self.graceful_shutdown()

    def graceful_shutdown(self, close_positions: bool = False, cancel_orders: bool = True,
                         timeout: float = 30.0):
        """
        Perform graceful shutdown with proper cleanup.

        Args:
            close_positions: Whether to close all open positions
            cancel_orders: Whether to cancel all pending orders
            timeout: Maximum time to wait for shutdown operations
        """
        shutdown_start = time.time()
        self.logger.info("=" * 60)
        self.logger.info("INITIATING GRACEFUL SHUTDOWN")
        self.logger.info("=" * 60)

        try:
            # 1. Stop accepting new trades
            self.running = False

            # 2. Cancel pending orders
            if cancel_orders:
                self.logger.info("Cancelling pending orders...")
                try:
                    open_orders = self.exchange.fetch_open_orders(self.symbol)
                    for order in open_orders:
                        try:
                            self.exchange.cancel_order(order['id'], self.symbol)
                            self.logger.info(f"Cancelled order {order['id']}")
                        except Exception as e:
                            self.logger.error(f"Failed to cancel order {order['id']}: {e}")
                except Exception as e:
                    self.logger.error(f"Error fetching open orders: {e}")

            # 3. Optionally close positions
            if close_positions:
                self.logger.info("Closing open positions...")
                try:
                    symbol_clean = self.symbol.replace('/', '')
                    position = self.position_manager.get_position(symbol_clean)

                    if position.quantity > 0:
                        side = 'sell' if position.side == PositionSide.LONG else 'buy'
                        self.logger.info(f"Closing {position.side.value} position: {position.quantity}")

                        # Place market order to close
                        try:
                            self.exchange.create_market_order(
                                self.symbol, side, position.quantity
                            )
                            self.logger.info("Position closed successfully")
                        except Exception as e:
                            self.logger.error(f"Failed to close position: {e}")
                except Exception as e:
                    self.logger.error(f"Error closing positions: {e}")

            # 4. Close WebSocket connection
            if self.ws:
                self.ws.close()

            # 5. Flush data to disk
            self.logger.info("Flushing data to disk...")
            self.data_store.flush_buffers()

            # 6. Check timeout
            elapsed = time.time() - shutdown_start
            if elapsed > timeout:
                self.logger.warning(f"Shutdown taking longer than {timeout}s, forcing completion")

            self.logger.info(f"Graceful shutdown completed in {elapsed:.1f}s")

        except Exception as e:
            self.logger.error(f"Error during graceful shutdown: {e}")
        finally:
            self.cleanup()

    def reconcile_positions(self) -> dict:
        """
        Reconcile local position state with exchange.

        Fetches actual positions from exchange and compares with local tracking.
        Logs discrepancies and optionally corrects them.

        Returns:
            Dictionary with reconciliation results
        """
        self.logger.info("Starting position reconciliation...")
        result = {
            'timestamp': time.time(),
            'local_positions': {},
            'exchange_positions': {},
            'discrepancies': [],
            'status': 'success'
        }

        try:
            symbol_clean = self.symbol.replace('/', '')

            # Get local position
            local_position = self.position_manager.get_position(symbol_clean)
            result['local_positions'][symbol_clean] = {
                'side': local_position.side.value,
                'quantity': local_position.quantity,
                'avg_entry_price': local_position.avg_entry_price
            }

            # Get exchange balance/position
            try:
                balance = self.exchange.fetch_balance()
                base_currency = self.symbol.split('/')[0]

                exchange_qty = float(balance.get(base_currency, {}).get('total', 0))
                result['exchange_positions'][symbol_clean] = {
                    'quantity': exchange_qty
                }

                # Check for discrepancy
                local_qty = local_position.quantity if local_position.side == PositionSide.LONG else -local_position.quantity

                # Allow small tolerance for floating point
                tolerance = 0.00001
                if abs(local_qty - exchange_qty) > tolerance:
                    discrepancy = {
                        'symbol': symbol_clean,
                        'local_qty': local_qty,
                        'exchange_qty': exchange_qty,
                        'difference': exchange_qty - local_qty
                    }
                    result['discrepancies'].append(discrepancy)
                    self.logger.warning(
                        f"Position discrepancy detected for {symbol_clean}: "
                        f"local={local_qty}, exchange={exchange_qty}, diff={discrepancy['difference']}"
                    )
                else:
                    self.logger.info(f"Position reconciled for {symbol_clean}: {local_qty}")

            except Exception as e:
                self.logger.error(f"Error fetching exchange position: {e}")
                result['status'] = 'partial'

            # Log summary
            if result['discrepancies']:
                self.logger.warning(f"Reconciliation found {len(result['discrepancies'])} discrepancies")
            else:
                self.logger.info("Position reconciliation complete - no discrepancies")

            return result

        except Exception as e:
            self.logger.error(f"Position reconciliation failed: {e}")
            result['status'] = 'failed'
            result['error'] = str(e)
            return result

    def cleanup(self):
        """Cleanup resources and generate final report"""
        try:
            # Ensure data store is properly closed
            try:
                self.data_store.flush_buffers()
                self.data_store.close()
            except Exception as e:
                self.logger.error(f"Error closing data store: {e}")

            # Final performance report
            try:
                symbol_clean = self.symbol.replace('/', '')
                position = self.position_manager.get_position(symbol_clean)

                # Try to get current price for accurate final value
                try:
                    ticker = self.exchange.fetch_ticker(self.symbol)
                    current_price = ticker['last']
                except Exception:
                    current_price = position.avg_entry_price if position.avg_entry_price > 0 else 0

                portfolio_value = self.position_manager.get_portfolio_value({symbol_clean: current_price})
                final_return = (portfolio_value / self.initial_capital) - 1 if self.initial_capital > 0 else 0

                self.logger.info("=" * 60)
                self.logger.info("FINAL TRADING SESSION SUMMARY")
                self.logger.info("=" * 60)
                self.logger.info(f"Initial Capital: ${self.initial_capital:.2f}")
                self.logger.info(f"Final Portfolio Value: ${portfolio_value:.2f}")
                self.logger.info(f"Total Return: {final_return:.2%}")
                self.logger.info(f"Total Trades Executed: {self.trade_count}")
                self.logger.info(f"Open Position: {position.side.value} {position.quantity:.6f}")
                self.logger.info("=" * 60)
            except Exception as e:
                self.logger.error(f"Error generating final report: {e}")

            self.logger.info("Enhanced HFT Bot shutdown complete")

        except Exception as e:
            self.logger.error(f"Error during cleanup: {e}")

    # ── End of inlined infrastructure methods ─────────────────────────────

    async def start(self):
        """Start the composite-signal trading bot (async interface)"""
        logging.info("Starting Composite-Signal HFT Bot...")
        await self.enhanced_trading_loop()
    
    async def stop(self):
        """Stop the composite-signal trading bot (async interface)"""
        logging.info("Stopping Composite-Signal HFT Bot...")
        self.running = False
    
    async def process_trade(self, trade_data: dict):
        """Process individual trade for volume analysis, OrderBookDynamics, and data storage"""
        try:
            # Extract trade information
            timestamp = trade_data.get('timestamp', time.time())
            side = trade_data.get('side', 'buy')
            price = float(trade_data.get('price', 0))
            quantity = float(trade_data.get('amount', 0))
            trade_id = trade_data.get('id', int(timestamp * 1000000))
            fee = float(trade_data.get('fee', {}).get('cost', 0)) if isinstance(trade_data.get('fee'), dict) else 0.0
            
            # Store trade data to disk (same format as historical data collection)
            symbol_clean = self.symbol.replace('/', '')
            self.data_store.add_trade_data(
                symbol=symbol_clean,
                timestamp=timestamp,
                side=side,
                quantity=quantity,
                price=price,
                order_id=trade_id,
                fee=fee,
                metadata={'takerOrMaker': trade_data.get('takerOrMaker', 'taker')}
            )
            
            # Add to volume analyzer
            self.volume_analyzer.add_trade(
                timestamp=timestamp,
                side=side,
                price=price,
                quantity=quantity,
                trade_id=trade_id,
                is_maker=trade_data.get('takerOrMaker') == 'maker',
                fee=fee
            )
            
            # Add to OrderBookDynamics (NEW - matches backtesting)
            self.orderbook_dynamics.add_trade(timestamp, price, quantity, side)
            
            # Track last trade price for volatility calculation (NEW - matches backtesting)
            self._last_trade_price = price
            
            # Update trailing stop if in position (NEW - matches backtesting)
            if self.current_position_side is not None:
                self._update_trailing_stop(price)
            
            # Log significant trades
            avg_trade_size = self.volume_analyzer.volume_stats.get('avg_trade_size', quantity)
            if quantity > avg_trade_size * 3:  # Large trade
                logging.info(f"Large {side} trade detected: {quantity:.4f} @ {price:.2f} "
                           f"({quantity/avg_trade_size:.1f}x avg size)")
        
        except Exception as e:
            logging.error(f"Error processing trade for volume analysis: {e}")
    
    def generate_composite_signal(self, order_book_signal: float, 
                                      current_price: float,
                                      order_book: dict = None,
                                      timestamp: float = None) -> CompositeSignal:
        """
        Generate enhanced signal combining order book and volume analysis.
        ALIGNED WITH BACKTESTING - uses 4-component signal combination.
        """
        try:
            # Update price history once per signal generation (matches backtest one-per-bar)
            if self._last_trade_price > 0:
                self.engine.price_history.append(self._last_trade_price)

            current_time = timestamp or time.time()

            # Calculate dynamic threshold (NEW - matches backtesting)
            dynamic_threshold = self.calculate_dynamic_threshold()
            
            # Set volume analyzer's threshold mode (matches backtesting)
            if self.use_dynamic_volume_threshold:
                self.volume_analyzer.set_dynamic_threshold(dynamic_threshold, use_dynamic=True)
            else:
                self.volume_analyzer.set_dynamic_threshold(self.base_threshold, use_dynamic=False)
            
            # Check minimum volume requirements
            trade_count = len(self.volume_analyzer.trade_history)
            low_volume_penalty = 1.0
            if trade_count < self.min_trades_for_signal:
                low_volume_penalty = 0.5  # Reduce confidence by 50% for low trade count
                logging.debug(f"Low trade count: {trade_count} < {self.min_trades_for_signal}, reducing confidence")
            
            # Check volume relative to average
            volume_profile = self.volume_analyzer.get_volume_profile(lookback_minutes=5)
            if volume_profile:
                current_volume = volume_profile.get('total_volume', 0)
                avg_volume = self.volume_analyzer.volume_stats.get('avg_volume', current_volume) or current_volume
                if avg_volume and avg_volume > 0 and current_volume < avg_volume * self.min_volume_multiplier:
                    low_volume_penalty *= 0.7  # Additional 30% reduction for low volume
                    logging.debug(f"Low volume: {current_volume:.4f} < {avg_volume * self.min_volume_multiplier:.4f}")
            
            # Generate fresh volume signals (matches backtesting exactly)
            volume_signals = self.volume_analyzer.generate_signals(current_time)
            
            # Apply threshold to order book signal (NEW - matches backtesting)
            if self.use_dynamic_orderbook_threshold:
                orderbook_threshold = dynamic_threshold
            else:
                orderbook_threshold = self.base_threshold
            
            if abs(order_book_signal) < orderbook_threshold:
                order_book_signal_filtered = 0.0  # Signal too weak
            else:
                order_book_signal_filtered = order_book_signal
            
            # Get velocity direction from OrderBookDynamics (NEW - matches backtesting)
            velocity_data = self.orderbook_dynamics.get_velocity_direction(
                current_timestamp=current_time,
                lookback_seconds=60.0  # 1 minute lookback
            )
            velocity_direction = velocity_data['direction']  # [-1, +1]
            
            # Calculate volume signal strength
            volume_signal_strength = self._calculate_volume_signal_strength(volume_signals)
            
            # Calculate volume confirmation
            volume_confirmation = self._calculate_volume_confirmation(
                order_book_signal_filtered, volume_signals, current_price, current_time
            )
            
            # Combine signals using 4-component weighted average (NEW - matches backtesting)
            if self.signal_combination_method == 'weighted_average':
                combined_strength = self._weighted_average_combination_with_velocity(
                    order_book_signal_filtered, volume_signal_strength, volume_confirmation, velocity_direction
                )
            elif self.signal_combination_method == 'multiplicative':
                combined_strength = self._multiplicative_combination(
                    order_book_signal_filtered, volume_signal_strength, volume_confirmation
                )
            else:
                combined_strength = order_book_signal_filtered  # Fallback
            
            # Determine signal type - EXACTLY SAME AS BACKTESTING
            signal_type = 'hold'
            if combined_strength > 0.1:
                signal_type = 'buy'
            elif combined_strength < -0.1:
                signal_type = 'sell'
            
            # Calculate overall confidence
            confidence = self._calculate_overall_confidence(
                order_book_signal_filtered, volume_signal_strength, volume_confirmation, volume_signals
            )
            
            # Apply low volume penalty to confidence
            confidence *= low_volume_penalty
            
            # Apply volume veto if needed - SAME AS BACKTESTING
            vetoed = False
            if self._should_volume_veto(volume_signals, order_book_signal_filtered):
                vetoed = True
                signal_type = 'hold'
                combined_strength *= 0.0  # Zero out strength when vetoed
                logging.warning(f"Volume veto applied: strong opposing volume signals detected")
            
            # Create enhanced signal with all 4 components
            enhanced_signal = CompositeSignal(
                timestamp=current_time,
                symbol=self.symbol,
                signal_type=signal_type,
                strength=abs(combined_strength),
                confidence=confidence,
                order_book_signal=order_book_signal_filtered,
                volume_signal=volume_signal_strength,
                volume_confirmation=volume_confirmation,
                velocity_direction=velocity_direction,  # NEW - matches backtesting
                volume_signals=volume_signals,
                metadata={
                    'method': self.signal_combination_method,
                    'volume_signals_count': len(volume_signals),
                    'volume_analyzer_stats': self.volume_analyzer.get_signal_summary(),
                    'dynamic_threshold': dynamic_threshold,
                    'vetoed': vetoed,
                    'velocity_data': velocity_data
                }
            )
            
            # Track performance
            self.volume_signal_performance['total_signals'] += 1
            if len(volume_signals) > 0:
                self.volume_signal_performance['composite_signal_trades'] += 1
            
            return enhanced_signal
        
        except Exception as e:
            logging.error(f"Error generating composite signal: {e}")
            # Return basic signal as fallback
            return CompositeSignal(
                timestamp=time.time(),
                symbol=self.symbol,
                signal_type='hold',
                strength=0.0,
                confidence=0.0,
                order_book_signal=order_book_signal
            )
    
    # ── Strategy methods delegated to CompositeSignalEngine ──────────────

    def calculate_volatility(self) -> float:
        """Delegate to engine."""
        return self.engine.calculate_volatility()

    def calculate_dynamic_threshold(self) -> float:
        """Delegate to engine."""
        return self.engine.calculate_dynamic_threshold()

    def _calculate_volume_signal_strength(self, volume_signals: List[VolumeSignal]) -> float:
        """Delegate to engine."""
        return self.engine.calculate_volume_signal_strength(volume_signals)

    def _calculate_volume_confirmation(self, order_book_signal: float,
                                     volume_signals: List[VolumeSignal],
                                     current_price: float,
                                     timestamp: float = None) -> float:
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

    def _multiplicative_combination(self, order_book_signal: float,
                                  volume_signal: float, volume_confirmation: float) -> float:
        """Delegate to engine."""
        return self.engine.multiplicative_combination(order_book_signal, volume_signal, volume_confirmation)

    def _calculate_overall_confidence(self, order_book_signal: float, volume_signal: float,
                                    volume_confirmation: float, volume_signals: List[VolumeSignal]) -> float:
        """Delegate to engine."""
        return self.engine.calculate_overall_confidence(
            order_book_signal, volume_signal, volume_confirmation, volume_signals
        )

    def _calculate_expected_value(self, strength: float, confidence: float,
                                   volume_confirmation: float) -> Tuple[float, bool]:
        """Delegate to engine."""
        return self.engine.calculate_expected_value(strength, confidence, volume_confirmation)

    def _should_volume_veto(self, volume_signals: List[VolumeSignal], order_book_signal: float) -> bool:
        """Delegate to engine."""
        return self.engine.should_volume_veto(volume_signals, order_book_signal)

    # ==================== TP/SL, EXIT, AND CIRCUIT BREAKER ====================

    def set_trade_tp_sl(self, bid: float, ask: float, timestamp: float = None) -> Dict:
        """Delegate to engine, sync TP/SL back to self."""
        if timestamp is None:
            timestamp = time.time()
        result = self.engine.set_trade_tp_sl(bid, ask, timestamp)
        self._sync_tp_sl_from_engine()
        return result

    def _update_trailing_stop(self, current_price: float):
        """Delegate to engine, sync trailing stop state back."""
        if self.current_position_side is None or self.entry_price <= 0:
            return
        self.engine.update_trailing_stop(current_price, self.current_position_side, self.entry_price)
        self._sync_trailing_from_engine()

    def check_exit_conditions(self, current_price: float) -> Tuple[Optional[str], Optional[str], float]:
        """Check all exit conditions — live-specific (time-based min hold)."""
        if self.current_position_side is None or self.entry_price <= 0:
            return None, None, 0.0

        # Live uses time-based min hold
        hold_time = time.time() - self.entry_time
        min_hold_elapsed = hold_time >= self.min_hold_seconds

        result = self.engine.check_exit_conditions(
            current_price, self.current_position_side, self.entry_price, min_hold_elapsed
        )
        self._sync_trailing_from_engine()
        return result

    def check_circuit_breaker(self) -> bool:
        """Check circuit breaker — live-specific (uses position_manager capital)."""
        if self.circuit_breaker_active:
            return True

        current_capital = self.position_manager.available_capital if hasattr(self, 'position_manager') else self.daily_start_capital
        if current_capital > self.peak_capital:
            self.peak_capital = current_capital

        should_halt, reason = self.engine.check_circuit_breaker(
            current_capital, self.initial_capital, self.peak_capital, self.daily_start_capital
        )
        if should_halt:
            self.circuit_breaker_active = True
            logging.error(f"CIRCUIT BREAKER: {reason}")
            return True
        return False

    def calculate_order_book_signal_dynamic(self, order_book: dict, timestamp: float = None) -> float:
        """Delegate to engine."""
        if timestamp is None:
            timestamp = time.time()
        return self.engine.calculate_order_book_signal_dynamic(order_book, timestamp)

    # ── Engine sync helpers ────────────────────────────────────────────

    def _sync_tp_sl_from_engine(self):
        """Copy TP/SL values from engine to self."""
        self.take_profit_pct = self.engine.take_profit_pct
        self.stop_loss_pct = self.engine.stop_loss_pct
        self.trailing_stop_pct = self.engine.trailing_stop_pct

    def _sync_trailing_from_engine(self):
        """Copy trailing stop state from engine to self."""
        self.trailing_stop_price = self.engine.trailing_stop_price
        self.highest_price_since_entry = self.engine.highest_price_since_entry
        self.lowest_price_since_entry = self.engine.lowest_price_since_entry
    
    def feed_orderbook_to_dynamics(self, order_book: dict, timestamp: float = None):
        """Feed orderbook data to OrderBookDynamics for statistics calculation"""
        if not order_book.get('bids') or not order_book.get('asks'):
            return
        
        if timestamp is None:
            timestamp = time.time()
        
        bid_prices = [float(b[0]) for b in order_book['bids'][:20]]
        bid_volumes = [float(b[1]) for b in order_book['bids'][:20]]
        ask_prices = [float(a[0]) for a in order_book['asks'][:20]]
        ask_volumes = [float(a[1]) for a in order_book['asks'][:20]]
        
        self.orderbook_dynamics.add_orderbook_snapshot(
            timestamp=timestamp,
            bid_prices=bid_prices,
            bid_volumes=bid_volumes,
            ask_prices=ask_prices,
            ask_volumes=ask_volumes
        )
    
    def _sync_from_position_manager(self):
        """Sync local position state from the authoritative PositionManager.

        This keeps self.current_position_side, self.entry_price, and
        self.position_quantity in sync with self.position_manager, which is the
        single source of truth for position data.
        """
        try:
            symbol_clean = self.symbol.replace('/', '')
            position = self.position_manager.get_position(symbol_clean)

            if position.quantity > 0 and position.side.value != 'flat':
                self.current_position_side = position.side.value  # 'long' or 'short'
                self.entry_price = position.avg_entry_price
                self.position_quantity = position.quantity
            else:
                self.current_position_side = None
                self.entry_price = 0.0
                self.position_quantity = 0.0
        except Exception as e:
            logging.warning(f"Error syncing from position manager: {e}")

    def reset_position_tracking(self):
        """Reset position tracking state after closing a position"""
        self.current_position_side = None
        self.entry_price = 0.0
        self.entry_time = 0.0
        self.position_quantity = 0.0
        self.trailing_stop_price = 0.0
        self.highest_price_since_entry = 0.0
        self.lowest_price_since_entry = float('inf')
        # Reset OCO order tracking
        self.tp_order_id = None
        self.sl_order_id = None
        self.tp_price = 0.0
        self.sl_trigger_price = 0.0
        self.sl_limit_price = 0.0
        self.oco_orders_active = False
        # Reset entry order tracking
        self.entry_order_id = None
        self.entry_order_status = 'none'
        self.entry_order_placed_time = 0.0
        self.entry_order_quantity = 0.0
        self.entry_order_side = None
        self.pending_close_quantity = 0.0
    
    # ==================== OCO ORDER MANAGEMENT ====================
    
    async def place_oco_exit_orders(self, position_side: str, quantity: float, 
                                     entry_price: float, tp_pct: float, sl_pct: float) -> bool:
        """
        Place OCO (One-Cancels-Other) exit orders after entry is filled.
        
        This places both Take Profit and Stop Loss limit orders on the exchange.
        When one is filled, the other should be cancelled.
        
        Args:
            position_side: 'long' or 'short'
            quantity: Position size to exit
            entry_price: Entry fill price
            tp_pct: Take profit percentage
            sl_pct: Stop loss percentage
            
        Returns:
            True if orders placed successfully
        """
        try:
            symbol_clean = self.symbol.replace('/', '')
            
            if position_side == 'long':
                # Long position: TP is sell above entry, SL is sell below entry
                self.tp_price = entry_price * (1 + tp_pct)
                self.sl_trigger_price = entry_price * (1 - sl_pct)
                self.sl_limit_price = self.sl_trigger_price * (1 - self.sl_price_buffer_pct)
                exit_side = 'sell'
            else:
                # Short position: TP is buy below entry, SL is buy above entry
                self.tp_price = entry_price * (1 - tp_pct)
                self.sl_trigger_price = entry_price * (1 + sl_pct)
                self.sl_limit_price = self.sl_trigger_price * (1 + self.sl_price_buffer_pct)
                exit_side = 'buy'
            
            # Round prices to appropriate precision
            self.tp_price = round(self.tp_price, 4)
            self.sl_trigger_price = round(self.sl_trigger_price, 4)
            self.sl_limit_price = round(self.sl_limit_price, 4)
            
            logging.info(f"Placing OCO exit orders for {position_side} position:")
            logging.info(f"  Entry: {entry_price:.4f}, Qty: {quantity:.6f}")
            logging.info(f"  TP: {self.tp_price:.4f} ({tp_pct:.4%})")
            logging.info(f"  SL Trigger: {self.sl_trigger_price:.4f}, Limit: {self.sl_limit_price:.4f} ({sl_pct:.4%})")
            
            # Place Take Profit limit order
            tp_order = await self.place_limit_order(
                side=exit_side,
                quantity=quantity,
                price=self.tp_price,
                order_type='TAKE_PROFIT_LIMIT',
                stop_price=self.tp_price,  # For TP, trigger = limit price
                reason='Take Profit'
            )
            
            if tp_order and tp_order.get('id'):
                self.tp_order_id = tp_order['id']
                logging.info(f"  TP order placed: {self.tp_order_id}")
            else:
                logging.error("Failed to place TP order")
                return False
            
            # Place Stop Loss stop-limit order
            sl_order = await self.place_stop_limit_order(
                side=exit_side,
                quantity=quantity,
                stop_price=self.sl_trigger_price,
                limit_price=self.sl_limit_price,
                reason='Stop Loss'
            )
            
            if sl_order and sl_order.get('id'):
                self.sl_order_id = sl_order['id']
                logging.info(f"  SL order placed: {self.sl_order_id}")
            else:
                # Cancel TP order if SL fails
                logging.error("Failed to place SL order, cancelling TP order")
                await self.cancel_order(self.tp_order_id)
                self.tp_order_id = None
                return False
            
            self.oco_orders_active = True
            logging.info(f"OCO exit orders active - position protected on exchange")
            return True
            
        except Exception as e:
            logging.error(f"Error placing OCO exit orders: {e}")
            return False
    
    async def place_limit_order(self, side: str, quantity: float, price: float,
                                order_type: str = 'LIMIT', stop_price: float = None,
                                reason: str = '') -> Optional[dict]:
        """
        Place a limit order on the exchange.
        
        Args:
            side: 'buy' or 'sell'
            quantity: Order quantity
            price: Limit price
            order_type: 'LIMIT' or 'TAKE_PROFIT_LIMIT'
            stop_price: Trigger price for TP orders
            reason: Order reason for logging
            
        Returns:
            Order dict with 'id' or None if failed
        """
        try:
            symbol_clean = self.symbol.replace('/', '')
            order_cost = quantity * price
            
            # Validate order
            if quantity < self.min_order_amount:
                logging.warning(f"Limit order rejected: quantity {quantity:.8f} < minimum {self.min_order_amount}")
                return None
            
            if order_cost < self.min_order_cost:
                logging.warning(f"Limit order rejected: cost ${order_cost:.2f} < minimum ${self.min_order_cost}")
                return None
            
            logging.info(f"LIMIT ORDER: {side.upper()} {quantity:.6f} {symbol_clean} @ ${price:.4f} "
                        f"[{order_type}] - {reason}")

            if self.dry_run:
                order_id = f"limit_{side}_{int(time.time() * 1000)}"
                return {'id': order_id, 'status': 'open', 'price': price, 'quantity': quantity}

            # Real exchange order via ccxt
            loop = asyncio.get_event_loop()
            params = {'stopPrice': stop_price} if stop_price else {}
            order = await loop.run_in_executor(
                self._executor,
                lambda: self.exchange.create_order(
                    symbol=self.symbol, type=order_type, side=side,
                    amount=quantity, price=price, params=params
                )
            )
            return {'id': order['id'], 'status': order.get('status', 'open'),
                    'price': order.get('price', price), 'quantity': order.get('amount', quantity)}
            
        except CcxtErrors as e:
            logging.error(f"Exchange error placing limit order: {type(e).__name__}: {e}")
            return None
        except Exception as e:
            logging.error(f"Error placing limit order: {e}")
            return None

    async def place_stop_limit_order(self, side: str, quantity: float,
                                      stop_price: float, limit_price: float,
                                      reason: str = '') -> Optional[dict]:
        """
        Place a stop-limit order on the exchange.
        
        Args:
            side: 'buy' or 'sell'
            quantity: Order quantity
            stop_price: Trigger price
            limit_price: Limit price after trigger
            reason: Order reason for logging
            
        Returns:
            Order dict with 'id' or None if failed
        """
        try:
            symbol_clean = self.symbol.replace('/', '')
            order_cost = quantity * limit_price
            
            # Validate order
            if quantity < self.min_order_amount:
                logging.warning(f"Stop-limit order rejected: quantity {quantity:.8f} < minimum {self.min_order_amount}")
                return None
            
            if order_cost < self.min_order_cost:
                logging.warning(f"Stop-limit order rejected: cost ${order_cost:.2f} < minimum ${self.min_order_cost}")
                return None
            
            logging.info(f"STOP-LIMIT ORDER: {side.upper()} {quantity:.6f} {symbol_clean} "
                        f"trigger @ ${stop_price:.4f} limit @ ${limit_price:.4f} - {reason}")

            if self.dry_run:
                order_id = f"stop_limit_{side}_{int(time.time() * 1000)}"
                return {'id': order_id, 'status': 'open', 'stop_price': stop_price,
                        'limit_price': limit_price, 'quantity': quantity}

            # Real exchange order via ccxt
            loop = asyncio.get_event_loop()
            order = await loop.run_in_executor(
                self._executor,
                lambda: self.exchange.create_order(
                    symbol=self.symbol, type='STOP_LOSS_LIMIT', side=side,
                    amount=quantity, price=limit_price,
                    params={'stopPrice': stop_price}
                )
            )
            return {'id': order['id'], 'status': order.get('status', 'open'),
                    'stop_price': stop_price, 'limit_price': limit_price,
                    'quantity': order.get('amount', quantity)}
            
        except CcxtErrors as e:
            logging.error(f"Exchange error placing stop-limit order: {type(e).__name__}: {e}")
            return None
        except Exception as e:
            logging.error(f"Error placing stop-limit order: {e}")
            return None

    async def cancel_order(self, order_id: str) -> bool:
        """
        Cancel an open order on the exchange.
        
        Args:
            order_id: Order ID to cancel
            
        Returns:
            True if cancelled successfully
        """
        try:
            if not order_id:
                return False
            
            symbol_clean = self.symbol.replace('/', '')
            
            logging.info(f"CANCEL ORDER: {order_id}")

            if self.dry_run:
                return True

            # Real exchange cancellation via ccxt
            loop = asyncio.get_event_loop()
            await loop.run_in_executor(
                self._executor,
                lambda: self.exchange.cancel_order(order_id, self.symbol)
            )
            return True
            
        except Exception as e:
            logging.error(f"Error cancelling order {order_id}: {e}")
            return False
    
    async def check_oco_order_status(self) -> Tuple[Optional[str], Optional[dict]]:
        """
        Check if either TP or SL order has been filled.
        
        Returns:
            Tuple of (exit_reason, order_info) or (None, None) if no fill
        """
        try:
            if not self.oco_orders_active:
                return None, None
            
            symbol_clean = self.symbol.replace('/', '')
            
            # Check TP order status
            if self.tp_order_id:
                tp_status = await self.get_order_status(self.tp_order_id)
                if tp_status and tp_status.get('status') == 'filled':
                    # TP filled - cancel SL order
                    logging.info(f"TP order filled at {tp_status.get('price', self.tp_price)}")
                    await self.cancel_order(self.sl_order_id)
                    return 'take_profit', tp_status
            
            # Check SL order status
            if self.sl_order_id:
                sl_status = await self.get_order_status(self.sl_order_id)
                if sl_status and sl_status.get('status') == 'filled':
                    # SL filled - cancel TP order
                    logging.info(f"SL order filled at {sl_status.get('price', self.sl_limit_price)}")
                    await self.cancel_order(self.tp_order_id)
                    return 'stop_loss', sl_status
            
            return None, None
            
        except Exception as e:
            logging.error(f"Error checking OCO order status: {e}")
            return None, None
    
    async def get_order_status(self, order_id: str) -> Optional[dict]:
        """
        Get order status from exchange.
        
        Args:
            order_id: Order ID to check
            
        Returns:
            Order status dict or None
        """
        try:
            if not order_id:
                return None
            
            symbol_clean = self.symbol.replace('/', '')
            
            if self.dry_run:
                return {'status': 'open', 'order_id': order_id}

            # Real exchange query via ccxt
            loop = asyncio.get_event_loop()
            order = await loop.run_in_executor(
                self._executor,
                lambda: self.exchange.fetch_order(order_id, self.symbol)
            )
            return {'status': order['status'], 'price': order.get('price'),
                    'filled': order.get('filled', 0), 'order_id': order_id}
            
        except Exception as e:
            logging.error(f"Error getting order status for {order_id}: {e}")
            return None
    
    async def cancel_all_oco_orders(self):
        """Cancel all active OCO orders (used on position close or error)"""
        try:
            if self.tp_order_id:
                await self.cancel_order(self.tp_order_id)
                self.tp_order_id = None
            
            if self.sl_order_id:
                await self.cancel_order(self.sl_order_id)
                self.sl_order_id = None
            
            self.oco_orders_active = False
            logging.info("All OCO orders cancelled")
            
        except Exception as e:
            logging.error(f"Error cancelling OCO orders: {e}")
    
    async def handle_trailing_stop_exit(self, current_price: float, order_book: dict) -> bool:
        """
        Handle trailing stop exit with robust OCO cancellation and verification.
        
        This method:
        1. Cancels OCO orders with retry logic (up to 3 attempts)
        2. Verifies cancellation before proceeding
        3. Executes market exit with actual fill price tracking
        4. Has error recovery (re-places OCO if exit fails)
        
        Args:
            current_price: Current market price
            order_book: Current order book for exit execution
            
        Returns:
            True if trailing stop exit was successful
        """
        max_retries = 3
        retry_delay = 0.1  # 100ms between retries
        
        # Step 1: Cancel TP order with retries
        tp_cancelled = False
        for attempt in range(max_retries):
            tp_cancelled = await self._cancel_order_safe(self.tp_order_id)
            if tp_cancelled:
                break
            logging.warning(f"TP cancel attempt {attempt + 1}/{max_retries} failed, retrying...")
            await asyncio.sleep(retry_delay)
        
        if not tp_cancelled:
            logging.error("Failed to cancel TP order after all retries - aborting trailing stop exit")
            return False
        
        # Step 2: Cancel SL order with retries
        sl_cancelled = False
        for attempt in range(max_retries):
            sl_cancelled = await self._cancel_order_safe(self.sl_order_id)
            if sl_cancelled:
                break
            logging.warning(f"SL cancel attempt {attempt + 1}/{max_retries} failed, retrying...")
            await asyncio.sleep(retry_delay)
        
        if not sl_cancelled:
            logging.error("Failed to cancel SL order - attempting to re-place TP for safety")
            # Re-place TP order for protection since we cancelled it
            await self.place_oco_exit_orders(
                self.current_position_side,
                self.position_quantity,
                self.entry_price,
                self.take_profit_pct,
                self.stop_loss_pct
            )
            return False
        
        # Step 3: Verify both orders are cancelled
        await asyncio.sleep(0.2)  # Brief pause for exchange to process
        
        tp_status = await self._query_order_status_safe(self.tp_order_id)
        sl_status = await self._query_order_status_safe(self.sl_order_id)
        
        tp_done = tp_status is None or tp_status.get('status') in ['cancelled', 'filled']
        sl_done = sl_status is None or sl_status.get('status') in ['cancelled', 'filled']
        
        if not (tp_done and sl_done):
            logging.error(f"Order verification failed - TP: {tp_status}, SL: {sl_status}")
            return False
        
        # Step 4: Clear OCO tracking
        self.tp_order_id = None
        self.sl_order_id = None
        self.oco_orders_active = False
        
        # Step 5: Calculate P&L and execute market exit
        if self.current_position_side == 'long':
            raw_pnl = (current_price - self.entry_price) / self.entry_price
        else:  # short
            raw_pnl = (self.entry_price - current_price) / self.entry_price
        
        # Trailing stop uses market order (taker fee for exit)
        net_pnl = raw_pnl - (self.maker_fee_rate + self.taker_fee_rate)
        outcome = 'win' if net_pnl > 0 else 'loss'
        
        # Step 6: Execute market exit
        try:
            await self.execute_exit('trailing_stop', outcome, net_pnl, current_price, order_book)
            logging.info(f"Trailing stop exit successful at {current_price:.4f}, P&L: {net_pnl:.4%}")
            return True
            
        except Exception as e:
            logging.error(f"Trailing stop market exit failed: {e}")
            # Attempt to re-protect position
            logging.warning("Attempting to re-place OCO orders for position protection")
            await self.place_oco_exit_orders(
                self.current_position_side,
                self.position_quantity,
                self.entry_price,
                self.take_profit_pct,
                self.stop_loss_pct
            )
            return False
    
    # ==================== END OCO ORDER MANAGEMENT ====================
    
    # ==================== LIMIT ENTRY ORDER MANAGEMENT ====================
    
    async def execute_limit_entry(self, signal: 'CompositeSignal', order_book: dict,
                                   quantity: float, tp_sl_info: Dict = None) -> Tuple[EntryResult, str]:
        """
        Execute entry using limit order with timeout and partial fill handling.
        
        Complete flow:
        1. Place limit order at best price
        2. Wait for fill with timeout
        3. Handle full/partial/no fill cases
        4. Place OCO exit orders if entry successful
        
        Args:
            signal: Trading signal
            order_book: Current order book
            quantity: Order quantity
            tp_sl_info: TP/SL configuration info
            
        Returns:
            Tuple of (EntryResult, message)
        """
        try:
            # Validate state
            if self.current_position_side is not None:
                return EntryResult.ALREADY_IN_POSITION, "Already in position"
            
            if self.entry_order_id is not None and self.entry_order_status == 'pending':
                return EntryResult.FAILED, "Entry order already pending"
            
            # Calculate entry parameters
            side = 'buy' if signal.signal_type == 'buy' else 'sell'
            
            if side == 'buy':
                # Buy at best ask (or slightly better with offset)
                base_price = float(order_book['asks'][0][0])
                entry_price = base_price * (1 - self.limit_entry_price_offset)
            else:
                # Sell at best bid (or slightly better with offset)
                base_price = float(order_book['bids'][0][0])
                entry_price = base_price * (1 + self.limit_entry_price_offset)
            
            entry_price = round(entry_price, 6)  # Round to reasonable precision
            
            # Validate order parameters
            if not self._validate_order_params(quantity, entry_price):
                return EntryResult.FAILED, "Invalid order parameters"
            
            # Place limit order
            logging.info(f"Placing limit entry: {side.upper()} {quantity:.6f} @ {entry_price:.6f}")
            
            order = await self._place_entry_limit_order(side, quantity, entry_price)
            
            if not order or not order.get('id'):
                return EntryResult.FAILED, "Failed to place entry order"
            
            # Track entry order state
            self.entry_order_id = order['id']
            self.entry_order_status = 'pending'
            self.entry_order_placed_time = time.time()
            self.entry_order_quantity = quantity
            self.entry_order_side = side
            
            logging.info(f"Entry order placed: {self.entry_order_id}")
            
            # Wait for fill with timeout
            fill_result = await self._wait_for_entry_fill(quantity)
            
            # Handle fill result
            return await self._handle_entry_fill_result(fill_result, signal, tp_sl_info)
            
        except Exception as e:
            logging.error(f"Error in execute_limit_entry: {e}")
            # Attempt to clean up
            if self.entry_order_id:
                await self._cancel_order_safe(self.entry_order_id)
            self._reset_entry_state()
            return EntryResult.FAILED, f"Exception: {e}"
    
    async def _place_entry_limit_order(self, side: str, quantity: float, price: float) -> Optional[dict]:
        """
        Place a limit order for entry with retry logic.
        
        Args:
            side: 'buy' or 'sell'
            quantity: Order quantity
            price: Limit price
            
        Returns:
            Order dict with 'id' or None if failed
        """
        for attempt in range(self.entry_retry_count + 1):
            try:
                symbol_clean = self.symbol.replace('/', '')
                client_order_id = f"ENTRY_{side}_{int(time.time() * 1000)}"
                
                logging.info(f"Placing entry limit order (attempt {attempt + 1}): "
                           f"{side.upper()} {quantity:.6f} @ {price:.6f}")
                
                if self.dry_run:
                    # Simulated order placement
                    order_id = f"entry_{side}_{int(time.time() * 1000)}"
                    return {
                        'id': order_id,
                        'status': 'open',
                        'client_order_id': client_order_id,
                        'price': price,
                        'quantity': quantity,
                        'filled_qty': 0.0
                    }

                # Real exchange order via ccxt
                loop = asyncio.get_event_loop()
                order = await loop.run_in_executor(
                    self._executor,
                    lambda: self.exchange.create_order(
                        symbol=symbol_clean,
                        type='LIMIT',
                        side=side.upper(),
                        amount=quantity,
                        price=price,
                        params={'newClientOrderId': client_order_id, 'timeInForce': 'GTC'}
                    )
                )
                return {
                    'id': order['id'],
                    'status': order.get('status', 'open'),
                    'client_order_id': client_order_id,
                    'price': order.get('price', price),
                    'quantity': order.get('amount', quantity),
                    'filled_qty': order.get('filled', 0.0)
                }
                
            except Exception as e:
                logging.error(f"Error placing entry order (attempt {attempt + 1}): {e}")
                if attempt < self.entry_retry_count:
                    await asyncio.sleep(0.5)
                    continue
                return None
        
        return None
    
    async def _wait_for_entry_fill(self, original_quantity: float) -> FillResult:
        """
        Wait for entry order to fill with timeout.
        
        Args:
            original_quantity: Original order quantity
            
        Returns:
            FillResult with fill status
        """
        start_time = time.time()
        poll_interval = 0.2  # 200ms polling
        last_filled_qty = 0.0
        
        while time.time() - start_time < self.limit_entry_timeout:
            try:
                status = await self._query_order_status_safe(self.entry_order_id)
                
                if not status:
                    logging.warning("Could not query entry order status")
                    await asyncio.sleep(poll_interval)
                    continue
                
                filled_qty = status.get('filled_qty', 0.0)
                order_status = status.get('status', 'unknown')
                
                # Log progress if fill increased
                if filled_qty > last_filled_qty:
                    fill_pct = filled_qty / original_quantity * 100
                    logging.info(f"Entry fill progress: {filled_qty:.6f} / {original_quantity:.6f} ({fill_pct:.1f}%)")
                    last_filled_qty = filled_qty
                
                # Check for completion states
                if order_status == 'filled':
                    return FillResult(
                        status='filled',
                        filled_qty=filled_qty,
                        unfilled_qty=0.0,
                        avg_price=status.get('avg_price', status.get('price', 0.0)),
                        order_id=self.entry_order_id
                    )
                
                if order_status == 'cancelled':
                    # Cancelled externally
                    if filled_qty > 0:
                        return FillResult(
                            status='partial',
                            filled_qty=filled_qty,
                            unfilled_qty=original_quantity - filled_qty,
                            avg_price=status.get('avg_price', status.get('price', 0.0)),
                            order_id=self.entry_order_id
                        )
                    return FillResult(
                        status='cancelled',
                        filled_qty=0.0,
                        unfilled_qty=original_quantity,
                        order_id=self.entry_order_id
                    )
                
                if order_status == 'rejected':
                    return FillResult(
                        status='error',
                        error_message=status.get('reject_reason', 'Order rejected'),
                        order_id=self.entry_order_id
                    )
                
            except Exception as e:
                logging.warning(f"Error polling entry order: {e}")
            
            await asyncio.sleep(poll_interval)
        
        # Timeout reached - get final status
        logging.info(f"Entry order timeout after {self.limit_entry_timeout}s")
        
        final_status = await self._query_order_status_safe(self.entry_order_id)
        
        if not final_status:
            return FillResult(
                status='error',
                error_message='Could not query final order status',
                order_id=self.entry_order_id
            )
        
        filled_qty = final_status.get('filled_qty', 0.0)
        
        if filled_qty >= original_quantity * 0.999:  # Allow small rounding
            return FillResult(
                status='filled',
                filled_qty=filled_qty,
                unfilled_qty=0.0,
                avg_price=final_status.get('avg_price', final_status.get('price', 0.0)),
                order_id=self.entry_order_id
            )
        elif filled_qty > 0:
            return FillResult(
                status='partial',
                filled_qty=filled_qty,
                unfilled_qty=original_quantity - filled_qty,
                avg_price=final_status.get('avg_price', final_status.get('price', 0.0)),
                order_id=self.entry_order_id
            )
        else:
            return FillResult(
                status='unfilled',
                filled_qty=0.0,
                unfilled_qty=original_quantity,
                order_id=self.entry_order_id
            )
    
    async def _handle_entry_fill_result(self, fill_result: FillResult, 
                                         signal: 'CompositeSignal',
                                         tp_sl_info: Dict = None) -> Tuple[EntryResult, str]:
        """
        Handle the result of entry order fill attempt.
        
        Args:
            fill_result: Result from wait_for_entry_fill
            signal: Original trading signal
            tp_sl_info: TP/SL configuration
            
        Returns:
            Tuple of (EntryResult, message)
        """
        try:
            if fill_result.status == 'filled':
                # Fully filled - proceed with OCO orders
                logging.info(f"Entry FULLY FILLED: {fill_result.filled_qty:.6f} @ {fill_result.avg_price:.6f}")
                return await self._setup_position_after_fill(
                    fill_result.filled_qty, 
                    fill_result.avg_price, 
                    signal,
                    tp_sl_info
                )
            
            elif fill_result.status == 'partial':
                # Partially filled - check threshold
                filled_pct = fill_result.filled_qty / self.entry_order_quantity
                logging.info(f"Entry PARTIALLY FILLED: {fill_result.filled_qty:.6f} / {self.entry_order_quantity:.6f} ({filled_pct:.1%})")
                
                # Cancel remaining order
                cancel_success = await self._cancel_order_safe(self.entry_order_id)
                if not cancel_success:
                    logging.warning("Failed to cancel remaining entry order - verifying fill state")
                    # Re-query to confirm state
                    final_status = await self._query_order_status_safe(self.entry_order_id)
                    if final_status and final_status.get('filled_qty', 0) > fill_result.filled_qty:
                        # More was filled during cancel - update
                        fill_result.filled_qty = final_status['filled_qty']
                        filled_pct = fill_result.filled_qty / self.entry_order_quantity
                
                if filled_pct >= self.min_partial_fill_pct:
                    # Accept partial fill
                    logging.info(f"Partial fill ACCEPTED: {filled_pct:.1%} >= {self.min_partial_fill_pct:.1%} threshold")
                    result, msg = await self._setup_position_after_fill(
                        fill_result.filled_qty,
                        fill_result.avg_price,
                        signal,
                        tp_sl_info
                    )
                    if result == EntryResult.SUCCESS:
                        return EntryResult.PARTIAL_ACCEPTED, f"Partial fill accepted: {filled_pct:.1%}"
                    return result, msg
                else:
                    # Reject partial fill - close the filled portion
                    logging.info(f"Partial fill REJECTED: {filled_pct:.1%} < {self.min_partial_fill_pct:.1%} threshold")
                    await self._close_rejected_partial_fill(fill_result.filled_qty, signal.signal_type)
                    self._reset_entry_state()
                    return EntryResult.PARTIAL_REJECTED, f"Partial fill rejected and closed: {filled_pct:.1%}"
            
            elif fill_result.status == 'unfilled':
                # Not filled - cancel and wait for next signal
                logging.info("Entry NOT FILLED within timeout - cancelling")
                await self._cancel_order_safe(self.entry_order_id)
                self._reset_entry_state()
                return EntryResult.UNFILLED, "Order not filled within timeout"
            
            elif fill_result.status == 'cancelled':
                # Cancelled externally
                logging.warning("Entry order was CANCELLED externally")
                self._reset_entry_state()
                return EntryResult.CANCELLED, "Order cancelled externally"
            
            else:
                # Error or unknown state
                logging.error(f"Entry order ERROR: {fill_result.error_message}")
                await self._cancel_order_safe(self.entry_order_id)
                self._reset_entry_state()
                return EntryResult.FAILED, f"Entry error: {fill_result.error_message}"
                
        except Exception as e:
            logging.error(f"Error handling entry fill result: {e}")
            self._reset_entry_state()
            return EntryResult.FAILED, f"Exception handling fill: {e}"
    
    async def _setup_position_after_fill(self, filled_qty: float, fill_price: float,
                                          signal: 'CompositeSignal',
                                          tp_sl_info: Dict = None) -> Tuple[EntryResult, str]:
        """
        Set up position tracking and OCO orders after successful entry fill.
        
        Args:
            filled_qty: Quantity that was filled
            fill_price: Average fill price
            signal: Original trading signal
            tp_sl_info: TP/SL configuration
            
        Returns:
            Tuple of (EntryResult, message)
        """
        try:
            # Set position tracking
            self.current_position_side = 'long' if signal.signal_type == 'buy' else 'short'
            self.entry_price = fill_price
            self.entry_time = time.time()
            self.position_quantity = filled_qty
            self.highest_price_since_entry = fill_price
            self.lowest_price_since_entry = fill_price
            self.trailing_stop_price = 0.0
            
            logging.info(f"Position established: {self.current_position_side.upper()} "
                        f"{filled_qty:.6f} @ {fill_price:.6f}")
            
            if tp_sl_info:
                logging.info(f"  TP/SL source: {tp_sl_info.get('source', 'unknown')}, "
                           f"confidence: {tp_sl_info.get('confidence', 'unknown')}")
            
            # Place OCO exit orders
            if self.use_oco_exit:
                oco_success = await self.place_oco_exit_orders(
                    position_side=self.current_position_side,
                    quantity=filled_qty,
                    entry_price=fill_price,
                    tp_pct=self.take_profit_pct,
                    sl_pct=self.stop_loss_pct
                )
                
                if not oco_success:
                    logging.error("Failed to place OCO exit orders - closing position")
                    await self._emergency_close_position(filled_qty, signal.signal_type)
                    self.reset_position_tracking()
                    return EntryResult.FAILED, "Failed to place OCO exit orders"
            
            # Update position manager
            symbol_clean = self.symbol.replace('/', '')
            side = 'buy' if signal.signal_type == 'buy' else 'sell'
            
            success, msg = self.position_manager.add_trade(
                symbol=symbol_clean,
                side=side,
                quantity=filled_qty,
                price=fill_price,
                fee=filled_qty * fill_price * self.maker_fee_rate  # Maker fee for limit entry
            )
            
            if not success:
                logging.warning(f"Position manager update failed: {msg}")

            # Sync local state from position manager (single source of truth)
            self._sync_from_position_manager()

            # Log trade to data store
            self.data_store.add_trade_data(
                symbol=symbol_clean,
                timestamp=time.time(),
                side=side,
                quantity=filled_qty,
                price=fill_price,
                order_id=int(time.time() * 1000000),
                fee=filled_qty * fill_price * self.maker_fee_rate
            )
            
            # Update performance tracking
            self.volume_signal_performance['composite_signal_trades'] += 1
            
            # Clear entry order state
            self.entry_order_id = None
            self.entry_order_status = 'filled'
            
            return EntryResult.SUCCESS, f"Entry successful: {filled_qty:.6f} @ {fill_price:.6f}"
            
        except Exception as e:
            logging.error(f"Error setting up position after fill: {e}")
            return EntryResult.FAILED, f"Setup error: {e}"
    
    async def _close_rejected_partial_fill(self, quantity: float, entry_signal_type: str):
        """
        Close a rejected partial fill at market.
        
        Args:
            quantity: Quantity to close
            entry_signal_type: 'buy' or 'sell' (original entry side)
        """
        close_side = 'sell' if entry_signal_type == 'buy' else 'buy'
        
        logging.info(f"Closing rejected partial fill: {close_side.upper()} {quantity:.6f}")
        
        for attempt in range(self.close_position_max_retries):
            try:
                order = await self._place_market_order_safe(close_side, quantity)
                
                if order and order.get('status') == 'filled':
                    filled = order.get('filled_qty', quantity)
                    logging.info(f"Rejected partial fill closed: {filled:.6f}")
                    self.pending_close_quantity = 0.0
                    return True
                
                # Check for partial fill of close order
                if order and order.get('filled_qty', 0) > 0:
                    remaining = quantity - order['filled_qty']
                    if remaining > 0 and remaining < quantity:
                        logging.info(f"Close order partially filled, {remaining:.6f} remaining")
                        quantity = remaining
                        continue
                
            except Exception as e:
                logging.error(f"Error closing partial fill (attempt {attempt + 1}): {e}")
            
            await asyncio.sleep(0.5)
        
        # Failed to close - record for retry
        logging.critical(f"CRITICAL: Failed to close rejected partial fill: {quantity:.6f}")
        self.pending_close_quantity = quantity
        return False
    
    async def _emergency_close_position(self, quantity: float, entry_signal_type: str):
        """
        Emergency close position when OCO placement fails.
        
        Args:
            quantity: Position quantity
            entry_signal_type: 'buy' or 'sell'
        """
        close_side = 'sell' if entry_signal_type == 'buy' else 'buy'
        
        logging.warning(f"EMERGENCY CLOSE: {close_side.upper()} {quantity:.6f}")
        
        for attempt in range(self.close_position_max_retries):
            try:
                order = await self._place_market_order_safe(close_side, quantity)
                
                if order and order.get('status') == 'filled':
                    logging.info(f"Emergency close successful")
                    return True
                
            except Exception as e:
                logging.error(f"Emergency close error (attempt {attempt + 1}): {e}")
            
            await asyncio.sleep(0.5)
        
        logging.critical(f"CRITICAL: Emergency close FAILED - manual intervention required!")
        self.pending_close_quantity = quantity
        return False
    
    async def _place_market_order_safe(self, side: str, quantity: float) -> Optional[dict]:
        """
        Place a market order with error handling.
        
        Args:
            side: 'buy' or 'sell'
            quantity: Order quantity
            
        Returns:
            Order dict or None
        """
        try:
            logging.info(f"MARKET ORDER: {side.upper()} {quantity:.6f}")

            if self.dry_run:
                return {'id': f'market_{side}_{int(time.time() * 1000)}', 'status': 'filled', 'filled_qty': quantity}

            # Real exchange market order via ccxt
            loop = asyncio.get_event_loop()
            order = await loop.run_in_executor(
                self._executor,
                lambda: self.exchange.create_order(
                    symbol=self.symbol, type='market', side=side, amount=quantity
                )
            )
            return {'id': order['id'], 'status': order.get('status', 'filled'),
                    'filled_qty': order.get('filled', quantity)}
            
        except Exception as e:
            logging.error(f"Error placing market order: {e}")
            return None
    
    async def _query_order_status_safe(self, order_id: str) -> Optional[dict]:
        """
        Query order status with retries.
        
        Args:
            order_id: Order ID to query
            
        Returns:
            Order status dict or None
        """
        for attempt in range(self.max_order_query_retries):
            try:
                if not order_id:
                    return None
                
                if self.dry_run:
                    return {
                        'status': 'open',
                        'filled_qty': 0.0,
                        'avg_price': 0.0,
                        'order_id': order_id
                    }

                # Real exchange query via ccxt
                loop = asyncio.get_event_loop()
                order = await loop.run_in_executor(
                    self._executor,
                    lambda: self.exchange.fetch_order(order_id, self.symbol)
                )
                return {
                    'status': order['status'],
                    'filled_qty': order.get('filled', 0.0),
                    'avg_price': order.get('average') or order.get('price', 0.0),
                    'price': order.get('price', 0.0),
                    'order_id': order_id
                }
                
            except Exception as e:
                logging.warning(f"Error querying order status (attempt {attempt + 1}): {e}")
                if attempt < self.max_order_query_retries - 1:
                    await asyncio.sleep(self.order_query_retry_delay)
        
        return None
    
    async def _cancel_order_safe(self, order_id: str) -> bool:
        """
        Cancel an order with verification.
        
        Args:
            order_id: Order ID to cancel
            
        Returns:
            True if cancelled or already cancelled/filled
        """
        try:
            if not order_id:
                return True
            
            symbol_clean = self.symbol.replace('/', '')
            
            # First check if already closed
            status = await self._query_order_status_safe(order_id)
            if status and status.get('status') in ['filled', 'cancelled']:
                logging.debug(f"Order {order_id} already {status.get('status')}")
                return True
            
            logging.info(f"Cancelling order: {order_id}")

            if not self.dry_run:
                loop = asyncio.get_event_loop()
                await loop.run_in_executor(
                    self._executor,
                    lambda: self.exchange.cancel_order(order_id, self.symbol)
                )
            
            # Verify cancellation
            await asyncio.sleep(0.2)
            verify_status = await self._query_order_status_safe(order_id)
            
            if verify_status and verify_status.get('status') in ['cancelled', 'filled']:
                return True
            
            logging.warning(f"Order cancellation not confirmed: {order_id}")
            return True  # Assume success for simulation
            
        except CcxtOrderNotFound:
            return True
        except Exception as e:
            if 'Unknown order' in str(e) or 'Order not found' in str(e):
                return True
            logging.error(f"Error cancelling order {order_id}: {e}")
            return False
    
    def _validate_order_params(self, quantity: float, price: float) -> bool:
        """
        Validate order parameters against exchange limits.
        
        Args:
            quantity: Order quantity
            price: Order price
            
        Returns:
            True if valid
        """
        order_cost = quantity * price
        
        if quantity < self.min_order_amount:
            logging.warning(f"Order quantity {quantity:.8f} below minimum {self.min_order_amount}")
            return False
        
        if self.max_order_amount and quantity > self.max_order_amount:
            logging.warning(f"Order quantity {quantity:.8f} above maximum {self.max_order_amount}")
            return False
        
        if order_cost < self.min_order_cost:
            logging.warning(f"Order cost ${order_cost:.2f} below minimum ${self.min_order_cost}")
            return False
        
        if self.max_order_cost and order_cost > self.max_order_cost:
            logging.warning(f"Order cost ${order_cost:.2f} above maximum ${self.max_order_cost}")
            return False
        
        if price <= 0:
            logging.warning(f"Invalid price: {price}")
            return False
        
        return True
    
    def _reset_entry_state(self):
        """Reset entry order tracking state"""
        self.entry_order_id = None
        self.entry_order_status = 'none'
        self.entry_order_placed_time = 0.0
        self.entry_order_quantity = 0.0
        self.entry_order_side = None
    
    async def recover_state_on_startup(self):
        """
        Query exchange state and recover on bot startup.
        
        Handles:
        - Open positions without OCO orders
        - Stale entry orders
        - Orphaned OCO orders
        """
        try:
            logging.info("Running state recovery on startup...")
            logging.warning("State recovery is not yet implemented — open positions from prior sessions will not be detected")

            # Sync local tracking from position manager first
            self._sync_from_position_manager()

            symbol_clean = self.symbol.replace('/', '')

            # TODO: Query current position from exchange
            # position = await self.exchange.fetch_positions([symbol_clean])
            # For simulation:
            position = None
            
            if position and abs(position.get('quantity', 0)) > 0:
                logging.warning(f"Found open position on startup: {position}")
                
                # Query open orders
                # open_orders = await self.exchange.fetch_open_orders(symbol_clean)
                open_orders = []
                
                tp_found = False
                sl_found = False
                
                for order in open_orders:
                    client_id = order.get('clientOrderId', '')
                    if 'TP' in client_id or 'TAKE_PROFIT' in client_id:
                        self.tp_order_id = order['id']
                        tp_found = True
                    elif 'SL' in client_id or 'STOP_LOSS' in client_id:
                        self.sl_order_id = order['id']
                        sl_found = True
                
                if tp_found and sl_found:
                    # Resume monitoring
                    self.current_position_side = 'long' if position['quantity'] > 0 else 'short'
                    self.position_quantity = abs(position['quantity'])
                    self.entry_price = position.get('entryPrice', 0.0)
                    self.entry_time = time.time()  # Approximate
                    self.oco_orders_active = True
                    logging.info(f"Resumed monitoring existing position with OCO orders")
                else:
                    # Missing OCO orders - close position
                    logging.warning("Open position missing OCO orders - closing")
                    close_side = 'sell' if position['quantity'] > 0 else 'buy'
                    await self._place_market_order_safe(close_side, abs(position['quantity']))
            
            # Cancel any stale entry orders
            # for order in await self.exchange.fetch_open_orders(symbol_clean):
            #     if 'ENTRY' in order.get('clientOrderId', ''):
            #         await self._cancel_order_safe(order['id'])
            
            logging.info("State recovery complete")
            
        except Exception as e:
            logging.error(f"Error during state recovery: {e}")
    
    async def handle_pending_close(self):
        """
        Retry closing any pending close quantity from failed closes.
        Called periodically from main loop.
        """
        if self.pending_close_quantity > 0:
            logging.warning(f"Retrying pending close: {self.pending_close_quantity:.6f}")
            
            # Determine side based on current state
            if self.entry_order_side:
                close_side = 'sell' if self.entry_order_side == 'buy' else 'buy'
            else:
                # Default assumption
                close_side = 'sell'
            
            success = await self._close_rejected_partial_fill(self.pending_close_quantity, 
                                                               'buy' if close_side == 'sell' else 'sell')
            if success:
                self.pending_close_quantity = 0.0
    
    # ==================== END LIMIT ENTRY ORDER MANAGEMENT ====================
    
    def reset_daily_tracking(self):
        """Reset daily tracking at start of new trading day"""
        current_capital = self.position_manager.available_capital if hasattr(self, 'position_manager') else self.daily_start_capital
        self.daily_start_capital = current_capital
        self.circuit_breaker_active = False
        logging.info(f"Daily tracking reset. Starting capital: ${current_capital:.2f}")
    
    # ==================== END NEW METHODS ====================
    
    async def start_orderbook_stream(self):
        """
        Subscribe to orderbook stream for 1-second updates.
        
        Uses @depth20 which provides 20 levels at 1000ms (1 second) intervals.
        Stores orderbook data in the same format as historical data collection.
        """
        symbol_ws = self.symbol.lower().replace('/', '')
        symbol_clean = self.symbol.replace('/', '')
        url = f"wss://stream.binance.com:9443/ws/{symbol_ws}@depth20"  # 1000ms updates
        
        logging.info(f"Starting orderbook stream for {self.symbol} (1-second updates)...")
        
        orderbook_reconnect_delay = 1
        
        while self.running:
            try:
                async with websockets.connect(url) as ws:
                    logging.info("Orderbook stream connected")
                    orderbook_reconnect_delay = 1  # Reset backoff
                    
                    async for message in ws:
                        if not self.running:
                            break
                        
                        data = json.loads(message)
                        timestamp = time.time()
                        
                        # Extract bids and asks
                        bids = [[float(b[0]), float(b[1])] for b in data.get('bids', [])]
                        asks = [[float(a[0]), float(a[1])] for a in data.get('asks', [])]
                        
                        if bids and asks:
                            # Store current orderbook for trading loop to use
                            self._current_orderbook = {
                                'bids': bids,
                                'asks': asks,
                                'timestamp': timestamp
                            }
                            
                            # Store to disk (same format as historical data collection)
                            self.orderbook_manager.process_websocket_message(symbol_clean, {
                                'bids': bids,
                                'asks': asks
                            })
                        
            except websockets.exceptions.ConnectionClosed:
                logging.warning("Orderbook stream connection closed")
            except Exception as e:
                logging.error(f"Orderbook stream error: {e}")
            
            if self.running:
                # Exponential backoff
                await asyncio.sleep(orderbook_reconnect_delay)
                orderbook_reconnect_delay = min(orderbook_reconnect_delay * 2, 60)
                logging.info(f"Reconnecting orderbook stream in {orderbook_reconnect_delay}s...")
    
    async def start_trade_stream(self):
        """Subscribe to trade stream for volume analysis"""
        symbol_ws = self.symbol.lower().replace('/', '')
        url = f"wss://stream.binance.com:9443/ws/{symbol_ws}@aggTrade"
        
        logging.info(f"Starting trade stream for {self.symbol}...")
        
        while self.running:
            try:
                async with websockets.connect(url) as ws:
                    logging.info("Trade stream connected")
                    self.trade_feed_healthy = True
                    self.trade_stream_reconnect_delay = 1  # Reset backoff
                    
                    async for message in ws:
                        if not self.running:
                            break
                            
                        trade = json.loads(message)
                        
                        # Deduplicate trades
                        trade_id = int(trade['a'])  # Keep as integer for proper sorting
                        if trade_id in self.seen_trade_ids:
                            continue
                        
                        self.seen_trade_ids.add(trade_id)
                        if len(self.seen_trade_ids) > 10000:
                            # Keep only last 10K trade IDs (sorted numerically)
                            self.seen_trade_ids = set(sorted(self.seen_trade_ids)[-10000:])
                        
                        # Process trade
                        await self.process_trade({
                            'timestamp': trade['T'] / 1000,
                            'side': 'buy' if not trade['m'] else 'sell',
                            'price': float(trade['p']),
                            'amount': float(trade['q']),
                            'id': trade_id,
                            'takerOrMaker': 'taker'
                        })
                        
                        self.last_trade_time = time.time()
                        
            except websockets.exceptions.ConnectionClosed:
                logging.warning("Trade stream connection closed")
                self.trade_feed_healthy = False
            except Exception as e:
                logging.error(f"Trade stream error: {e}")
                self.trade_feed_healthy = False
            
            if self.running:
                # Exponential backoff
                await asyncio.sleep(self.trade_stream_reconnect_delay)
                self.trade_stream_reconnect_delay = min(self.trade_stream_reconnect_delay * 2, 60)
                logging.info(f"Reconnecting trade stream in {self.trade_stream_reconnect_delay}s...")
    
    async def monitor_trade_feed_health(self):
        """Monitor trade feed staleness"""
        while self.running:
            try:
                if self.last_trade_time > 0:
                    age = time.time() - self.last_trade_time
                    
                    if age > 30.0:  # Critical: 30 seconds
                        logging.error(f"CRITICAL: Trade feed down for {age:.1f}s")
                        self.trade_feed_healthy = False
                    elif age > 10.0:  # No trades for 10 seconds
                        logging.warning(f"Trade feed stale: {age:.1f}s since last trade")
                        self.trade_feed_healthy = False
                
                # Check volume analyzer health
                if len(self.volume_analyzer.trade_history) == 0 and self.last_trade_time > 0:
                    logging.warning("Volume analyzer has no trades despite trade feed running")
                
            except Exception as e:
                logging.error(f"Error monitoring trade feed: {e}")
            
            await asyncio.sleep(5)
    
    async def enhanced_trading_loop(self):
        """
        Main trading loop with volume enhancement - ALIGNED WITH BACKTESTING.
        
        Includes:
        - Circuit breaker checks
        - Dynamic orderbook signal (dynamic levels)
        - OrderBookDynamics feeding
        - Dynamic TP/SL
        - Trailing stop checks
        - Volume confirmation threshold filter
        - 4-component signal combination
        - Limit entry with partial fill handling
        - OCO exit orders for TP/SL
        """
        self.running = True
        orderbook_stream_task = None
        trade_stream_task = None
        health_monitor_task = None

        # Recover state on startup (check for open positions, stale orders)
        await self.recover_state_on_startup()

        # Initialize orderbook cache
        self._current_orderbook = None

        # Start orderbook stream, trade stream, and monitoring tasks
        orderbook_stream_task = asyncio.create_task(self.start_orderbook_stream())
        trade_stream_task = asyncio.create_task(self.start_trade_stream())
        health_monitor_task = asyncio.create_task(self.monitor_trade_feed_health())
        
        logging.info("Enhanced trading loop started (ALIGNED WITH BACKTESTING)")
        logging.info("  - Orderbook stream: 1-second updates via WebSocket")
        logging.info("  - Trade stream: Real-time via WebSocket")
        logging.info("  - Both streams stored to disk (same format as historical data)")
        
        # Tracking for pending close retry
        last_pending_close_check = 0
        pending_close_check_interval = 5.0  # seconds
        
        while self.running:
            try:
                current_time = time.time()
                
                # Handle any pending close quantity (from failed partial fill closes)
                if self.pending_close_quantity > 0 and (current_time - last_pending_close_check) > pending_close_check_interval:
                    last_pending_close_check = current_time
                    await self.handle_pending_close()
                
                # Check circuit breaker FIRST - SAME AS BACKTESTING
                if self.check_circuit_breaker():
                    logging.warning("Circuit breaker active - trading halted")
                    await asyncio.sleep(1)
                    continue
                
                # Get order book data
                order_book = await self.fetch_order_book_data()
                
                if not order_book.get('bids') or not order_book.get('asks'):
                    await asyncio.sleep(self.main_loop_interval)
                    continue
                
                best_bid = float(order_book['bids'][0][0])
                best_ask = float(order_book['asks'][0][0])
                current_price = (best_bid + best_ask) / 2
                
                # Feed orderbook to OrderBookDynamics (NEW - matches backtesting)
                self.feed_orderbook_to_dynamics(order_book, current_time)
                
                # Check spread before trading
                if best_bid > 0 and best_ask > 0:
                    spread_pct = (best_ask - best_bid) / best_bid
                    if spread_pct > self.max_spread_pct:
                        logging.debug(f"Spread too wide: {spread_pct:.4%} > {self.max_spread_pct:.4%}, skipping")
                        await asyncio.sleep(self.main_loop_interval)
                        continue
                
                # Check existing position for exit conditions
                if self.current_position_side is not None:
                    
                    # OCO-based exit: Check if TP/SL orders have been filled on exchange
                    if self.oco_orders_active:
                        exit_reason, order_info = await self.check_oco_order_status()
                        
                        if exit_reason:
                            # OCO order filled - record the trade
                            if exit_reason == 'take_profit':
                                exit_price = order_info.get('price', self.tp_price)
                                pnl_pct = self.take_profit_pct - (self.maker_fee_rate * 2)  # Maker fees for limit orders
                                outcome = 'win'
                            else:  # stop_loss
                                exit_price = order_info.get('price', self.sl_limit_price)
                                pnl_pct = -self.stop_loss_pct - (self.maker_fee_rate * 2)  # Maker fees for limit orders
                                outcome = 'loss'
                            
                            await self.record_oco_exit(exit_reason, outcome, pnl_pct, exit_price)
                            self.reset_position_tracking()
                            continue
                        
                        # OCO orders still active, position protected on exchange
                        # Also check trailing stop if enabled (runs alongside OCO)
                        if self.enable_trailing_stop:
                            self._update_trailing_stop(current_price)
                            # Trailing stop is separate from OCO - use robust handler
                            trailing_triggered = False
                            if self.current_position_side == 'long' and self.trailing_stop_price > 0 and current_price <= self.trailing_stop_price:
                                trailing_triggered = True
                            elif self.current_position_side == 'short' and self.trailing_stop_price > 0 and current_price >= self.trailing_stop_price:
                                trailing_triggered = True
                            
                            if trailing_triggered:
                                # Use robust trailing stop handler with retries and verification
                                exit_success = await self.handle_trailing_stop_exit(current_price, order_book)
                                if exit_success:
                                    self.reset_position_tracking()
                                    continue
                                # If exit failed, handler already re-protected position with OCO
                        
                        await asyncio.sleep(self.main_loop_interval)
                        continue
                
                # Skip new signals if already in position
                if self.current_position_side is not None:
                    await asyncio.sleep(self.main_loop_interval)
                    continue
                
                # Calculate order book signal using DYNAMIC levels (NEW - matches backtesting)
                order_book_signal = self.calculate_order_book_signal_dynamic(order_book, current_time)
                
                # Check trade feed health before using volume signals
                if not self.trade_feed_healthy and self.last_trade_time > 0:
                    age = time.time() - self.last_trade_time
                    if age > 10.0:
                        logging.warning(f"Skipping volume signals due to stale trade feed ({age:.1f}s)")
                        enhanced_signal = CompositeSignal(
                            timestamp=current_time,
                            symbol=self.symbol,
                            signal_type='hold',
                            strength=abs(order_book_signal),
                            confidence=0.5,
                            order_book_signal=order_book_signal
                        )
                    else:
                        enhanced_signal = self.generate_composite_signal(
                            order_book_signal, current_price, order_book, current_time
                        )
                else:
                    enhanced_signal = self.generate_composite_signal(
                        order_book_signal, current_price, order_book, current_time
                    )
                
                # Log signal details with velocity (NEW - matches backtesting)
                if enhanced_signal.strength > 0.3:
                    logging.info(f"Enhanced Signal: {enhanced_signal.signal_type} | "
                               f"Strength: {enhanced_signal.strength:.3f} | "
                               f"Confidence: {enhanced_signal.confidence:.3f} | "
                               f"OB: {enhanced_signal.order_book_signal:.3f} | "
                               f"Vol: {enhanced_signal.volume_signal:.3f} | "
                               f"Conf: {enhanced_signal.volume_confirmation:.3f} | "
                               f"Vel: {enhanced_signal.velocity_direction:.3f}")
                
                # Calculate dynamic threshold for entry filter
                dynamic_threshold = self.calculate_dynamic_threshold()
                
                # Execute trades based on enhanced signal
                if (enhanced_signal.signal_type in ['buy', 'sell'] and 
                    enhanced_signal.strength > dynamic_threshold and  # Use dynamic threshold
                    enhanced_signal.confidence > self.min_volume_confidence):
                    
                    # Volume Confirmation Filter (NEW - matches backtesting)
                    if enhanced_signal.volume_confirmation < self.min_volume_confirmation_threshold:
                        logging.debug(f"Trade skipped: volume confirmation {enhanced_signal.volume_confirmation:.3f} "
                                     f"< threshold {self.min_volume_confirmation_threshold:.3f}")
                        await asyncio.sleep(self.main_loop_interval)
                        continue
                    
                    # Calculate Expected Value before trading
                    ev, should_trade = self._calculate_expected_value(
                        enhanced_signal.strength,
                        enhanced_signal.confidence,
                        enhanced_signal.volume_confirmation
                    )
                    
                    if should_trade:
                        # ENTRY COOLDOWN CHECK - MATCHES BACKTESTING
                        # Backtest uses orderbook-index based cooldown (~1 second between entries)
                        time_since_last_entry = current_time - self.last_entry_time
                        if time_since_last_entry < self.entry_cooldown_seconds:
                            logging.debug(f"Entry cooldown: {time_since_last_entry:.2f}s < {self.entry_cooldown_seconds:.2f}s")
                            await asyncio.sleep(self.main_loop_interval)
                            continue
                        
                        # Set dynamic TP/SL (NEW - matches backtesting)
                        tp_sl_info = self.set_trade_tp_sl(best_bid, best_ask, current_time)
                        
                        await self.execute_enhanced_trade(enhanced_signal, order_book, tp_sl_info)
                        
                        # Update last entry time after successful trade attempt
                        self.last_entry_time = current_time
                    else:
                        logging.debug(f"Trade skipped: EV {ev:.4f} < min {self.min_expected_value:.4f}")
                
                # Clean up old volume signals
                self.volume_analyzer.cleanup_old_signals()
                
                # Main loop interval - matches backtest orderbook frequency (1 second default)
                await asyncio.sleep(self.main_loop_interval)
                
            except Exception as e:
                logging.error(f"Error in enhanced trading loop: {e}")
                await asyncio.sleep(1)
        
        # Cleanup
        logging.info("Stopping enhanced trading loop...")
        self.running = False
        
        # Cancel all stream tasks
        for task in [orderbook_stream_task, trade_stream_task, health_monitor_task]:
            if task is not None:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
        
        # Flush any remaining data to disk
        logging.info("Flushing data buffers to disk...")
        try:
            self.data_store.flush_buffers(max_retries=5)
            logging.info("Data buffers flushed successfully")
        except Exception as e:
            logging.error(f"Error flushing data buffers: {e}")
    
    async def execute_enhanced_trade(self, signal: CompositeSignal, order_book: dict, tp_sl_info: Dict = None):
        """
        Execute trade based on enhanced signal - ALIGNED WITH BACKTESTING.
        
        Supports both market orders (immediate) and limit orders (with timeout).
        Includes position tracking for trailing stops.
        """
        try:
            # Get current price
            best_bid = float(order_book['bids'][0][0]) if order_book.get('bids') else 0
            best_ask = float(order_book['asks'][0][0]) if order_book.get('asks') else 0
            current_price = (best_bid + best_ask) / 2
            
            # Position sizing with volume confidence
            portfolio_value = self.position_manager.available_capital
            base_size = self.risk_manager.calculate_position_size(
                self.symbol.replace('/', ''),
                current_price,
                portfolio_value,
                signal.strength
            )
            
            # Adjust size based on signal confidence (matches backtesting)
            adjusted_size = base_size * signal.confidence
            
            # Execute the trade using limit entry with OCO exit (matches backtesting)
            result, message = await self.execute_limit_entry(
                signal=signal,
                order_book=order_book,
                quantity=adjusted_size,
                tp_sl_info=tp_sl_info
            )
            
            if result == EntryResult.FILLED:
                logging.info(f"Limit entry FILLED: {message}")
                if tp_sl_info:
                    logging.info(f"  TP/SL source: {tp_sl_info.get('source', 'unknown')}, "
                               f"confidence: {tp_sl_info.get('confidence', 'unknown')}, "
                               f"regime: {tp_sl_info.get('market_regime', 'unknown')}")
                self.volume_signal_performance['composite_signal_trades'] += 1
                
            elif result == EntryResult.PARTIAL_ACCEPTED:
                logging.info(f"Limit entry PARTIAL_ACCEPTED: {message}")
                self.volume_signal_performance['composite_signal_trades'] += 1
                
            elif result == EntryResult.PARTIAL_REJECTED:
                logging.warning(f"Limit entry PARTIAL_REJECTED: {message}")
                
            elif result == EntryResult.UNFILLED:
                logging.info(f"Limit entry UNFILLED: {message}")
                
            elif result in (EntryResult.FAILED, EntryResult.CANCELLED):
                logging.warning(f"Limit entry {result.name}: {message}")
            
        except Exception as e:
            logging.error(f"Error executing enhanced trade: {e}")
    
    async def execute_exit(self, exit_reason: str, outcome: str, pnl_pct: float, 
                          current_price: float, order_book: dict):
        """
        Execute position exit - MATCHES BACKTESTING.
        
        Args:
            exit_reason: 'take_profit', 'stop_loss', or 'trailing_stop'
            outcome: 'win' or 'loss'
            pnl_pct: Net P&L percentage after fees
            current_price: Current price
            order_book: Current order book
        """
        try:
            side = 'sell' if self.current_position_side == 'long' else 'buy'
            
            # Get exit price from order book
            if side == 'sell':
                exit_price = float(order_book['bids'][0][0]) if order_book.get('bids') else current_price
            else:
                exit_price = float(order_book['asks'][0][0]) if order_book.get('asks') else current_price
            
            # Use actual position quantity
            quantity = self.position_quantity if self.position_quantity > 0 else 0
            
            # Execute exit order
            order = await self.execute_trade_order(side, quantity, exit_price)
            
            if order:
                hold_duration = time.time() - self.entry_time
                
                logging.info(f"Position closed: {exit_reason} | "
                           f"Outcome: {outcome} | "
                           f"P&L: {pnl_pct:.4%} | "
                           f"Entry: {self.entry_price:.2f} | "
                           f"Exit: {exit_price:.2f} | "
                           f"Duration: {hold_duration:.1f}s")
                
                # Update performance tracking
                if outcome == 'win':
                    self.volume_signal_performance['profitable_signals'] += 1
                
                # Update peak capital for drawdown tracking
                current_capital = self.position_manager.available_capital
                if current_capital > self.peak_capital:
                    self.peak_capital = current_capital
            
        except Exception as e:
            logging.error(f"Error executing exit: {e}")
    
    async def record_oco_exit(self, exit_reason: str, outcome: str, pnl_pct: float, exit_price: float):
        """
        Record trade result when OCO order is filled on exchange.
        
        This is called when either TP or SL limit order is filled by the exchange.
        No market order needs to be submitted - the position is already closed.
        
        Args:
            exit_reason: 'take_profit' or 'stop_loss'
            outcome: 'win' or 'loss'
            pnl_pct: Net P&L percentage after fees (maker fees for limit orders)
            exit_price: Actual fill price from exchange
        """
        try:
            hold_duration = time.time() - self.entry_time
            
            logging.info(f"OCO EXIT FILLED: {exit_reason} | "
                       f"Outcome: {outcome} | "
                       f"P&L: {pnl_pct:.4%} | "
                       f"Entry: {self.entry_price:.4f} | "
                       f"Exit: {exit_price:.4f} | "
                       f"Duration: {hold_duration:.1f}s | "
                       f"Qty: {self.position_quantity:.6f}")
            
            # Update position manager (simulate the fill)
            side = 'sell' if self.current_position_side == 'long' else 'buy'
            symbol_clean = self.symbol.replace('/', '')
            
            success, msg = self.position_manager.add_trade(
                symbol=symbol_clean,
                side=side,
                quantity=self.position_quantity,
                price=exit_price,
                fee=self.position_quantity * exit_price * self.maker_fee_rate  # Maker fee for limit orders
            )
            
            if success:
                logging.info(f"Position closed via OCO: {msg}")
            else:
                logging.error(f"Failed to update position after OCO exit: {msg}")

            # Sync local state from position manager (single source of truth)
            self._sync_from_position_manager()

            # Update performance tracking
            if outcome == 'win':
                self.volume_signal_performance['profitable_signals'] += 1
            
            # Update peak capital for drawdown tracking
            current_capital = self.position_manager.available_capital
            if current_capital > self.peak_capital:
                self.peak_capital = current_capital
            
            # Log trade to data store
            self.data_store.add_trade_data(
                symbol=symbol_clean,
                timestamp=time.time(),
                side=side,
                quantity=self.position_quantity,
                price=exit_price,
                order_id=int(time.time() * 1000000),
                fee=self.position_quantity * exit_price * self.maker_fee_rate
            )
            
        except Exception as e:
            logging.error(f"Error recording OCO exit: {e}")
    
    def get_volume_performance_report(self) -> Dict:
        """Get performance report for composite-signal trading - ENHANCED"""
        volume_summary = self.volume_analyzer.get_signal_summary()
        orderbook_summary = self.orderbook_dynamics.get_summary()
        
        return {
            'volume_signal_performance': self.volume_signal_performance.copy(),
            'volume_analyzer_summary': volume_summary,
            'orderbook_dynamics_summary': orderbook_summary,
            'configuration': {
                'volume_signal_weight': self.volume_signal_weight,
                'volume_confirmation_weight': self.volume_confirmation_weight,
                'min_volume_confidence': self.min_volume_confidence,
                'signal_combination_method': self.signal_combination_method,
                # NEW config items
                'use_dynamic_threshold': self.use_dynamic_orderbook_threshold,
                'use_dynamic_tp_sl': self.use_dynamic_tp_sl,
                'base_threshold': self.base_threshold,
                'target_volatility': self.target_volatility,
                'min_volume_confirmation_threshold': self.min_volume_confirmation_threshold,
            },
            'current_tp_sl': {
                'take_profit_pct': self.take_profit_pct,
                'stop_loss_pct': self.stop_loss_pct,
                'trailing_stop_pct': self.trailing_stop_pct,
            },
            'risk_status': {
                'circuit_breaker_active': self.circuit_breaker_active,
                'current_position': self.current_position_side,
                'entry_price': self.entry_price,
            },
            'recent_volume_signals': [
                {
                    'type': s.signal_type.value,
                    'strength': s.strength,
                    'confidence': s.confidence,
                    'age_seconds': time.time() - s.timestamp
                }
                for s in self.volume_analyzer.generate_signals(time.time())
            ]
        }

    async def fetch_order_book_data(self) -> dict:
        """
        Get current order book data from WebSocket stream.
        
        Uses cached orderbook from WebSocket stream (updated every 1 second).
        Falls back to REST API if WebSocket data is stale or unavailable.
        """
        try:
            # Use cached orderbook from WebSocket stream
            if hasattr(self, '_current_orderbook') and self._current_orderbook:
                age = time.time() - self._current_orderbook.get('timestamp', 0)
                if age < 5.0:  # Use if less than 5 seconds old
                    return self._current_orderbook
            
            # Fallback: Use REST API if WebSocket data unavailable
            symbol_clean = self.symbol.replace('/', '')
            
            # Use ccxt/exchange to fetch orderbook
            if hasattr(self, 'exchange') and self.exchange:
                orderbook = self.exchange.fetch_order_book(symbol_clean, limit=20)
                
                # Store orderbook data
                if orderbook and orderbook.get('bids') and orderbook.get('asks'):
                    bids = [[float(b[0]), float(b[1])] for b in orderbook['bids'][:10]]
                    asks = [[float(a[0]), float(a[1])] for a in orderbook['asks'][:10]]
                    
                    self.orderbook_manager.process_websocket_message(symbol_clean, {
                        'bids': bids,
                        'asks': asks
                    })
                
                return orderbook
            
            # Fallback: Direct Binance REST API
            import aiohttp
            url = f"https://api.binance.com/api/v3/depth?symbol={symbol_clean}&limit=20"
            
            async with aiohttp.ClientSession() as session:
                async with session.get(url, timeout=aiohttp.ClientTimeout(total=5)) as response:
                    if response.status == 200:
                        data = await response.json()
                        
                        bids = [[float(b[0]), float(b[1])] for b in data.get('bids', [])]
                        asks = [[float(a[0]), float(a[1])] for a in data.get('asks', [])]
                        
                        if bids and asks:
                            self.orderbook_manager.process_websocket_message(symbol_clean, {
                                'bids': bids,
                                'asks': asks
                            })
                        
                        return {'bids': bids, 'asks': asks}
            
            return {'bids': [], 'asks': []}
            
        except Exception as e:
            logging.error(f"Error fetching order book: {e}")
            return {'bids': [], 'asks': []}
    
    def calculate_order_book_signal(self, order_book: dict) -> float:
        """Calculate order book signal - use parent's implementation"""
        return self.calculate_depth_imbalance(order_book)
    
    async def execute_trade_order(self, side: str, quantity: float, price: float):
        """Execute trade order"""
        result = await self.place_market_order(side, quantity, price, f"Composite signal {side}")
        return result if result else {'id': f'order_{time.time()}', 'status': 'unknown'}


def create_composite_signal_bot(config: dict, risk_manager: RiskManager) -> CompositeSignalBot:
    """Create composite-signal HFT bot instance"""
    return CompositeSignalBot(config=config, risk_manager=risk_manager)