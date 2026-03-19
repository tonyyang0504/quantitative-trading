"""
Backtesting and Analysis Module

This package provides comprehensive tools for:
- Backtesting trading strategies on historical data
- Volume analysis and pattern detection
- Market regime detection and correlation analysis
- Performance metrics and reporting
- Parameter calibration for win probability models

Modules:
- backtest_engine: Core backtesting engine with event-driven simulation
- data_loader: Efficient data loading from HDF5 files
- performance: Performance metrics, reporting, and visualization
- volume_analysis: Volume pattern analysis and signal generation
- market_analysis: Market regime detection and correlation analysis
- composite_signal_strategy: Composite signal trading strategy for backtesting
- parameter_calibrator: Calibrates win probability parameters from backtest results
"""

from .backtest_engine import (
    BacktestEngine,
    BacktestConfig,
    BacktestResult,
    Position,
    Trade,
    Order,
    OrderType,
    OrderSide,
    OrderStatus,
    PositionSide
)
from .data_loader import HistoricalDataLoader
from .performance import PerformanceAnalyzer

from .volume_analysis import (
    VolumeAnalyzer,
    VolumeProfile,
    VolumeBar,
    VolumeSignal,
    calculate_volume_momentum
)

from ..signals.orderbook_analysis import (
    OrderBookAnalyzer,
    OrderBookSnapshot,
    OrderBookMetrics,
    LiquidityAnalysis,
    LiquidityState,
    ImbalanceDirection,
    calculate_order_book_features,
    simulate_market_order_execution
)

from .market_analysis import (
    MarketAnalyzer,
    MarketConditions,
    MarketRegime,
    VolatilityState,
    VolatilityMetrics,
    CorrelationAnalysis,
    calculate_vwap,
    calculate_twap,
    calculate_bollinger_bands,
    calculate_atr,
    calculate_rsi,
    calculate_macd,
    detect_support_resistance
)

from .composite_signal_strategy import (
    CompositeSignalStrategy,
    SignalRecord,
    TradeResult,
    BookDepthStrategy
)

from ..signals.book_depth_analyzer import (
    BookDepthAnalyzer,
    BookDepthSnapshot,
    BookDepthMetrics,
    DepthImbalanceState,
    LiquidityLevel,
    load_book_depth_from_dataframe,
    load_book_depth_from_csv,
    # BookTicker classes
    BookTickerSnapshot,
    BookTickerMetrics,
    BookTickerAnalyzer,
    # Combined analyzer
    CombinedOrderBookAnalyzer,
    CombinedOrderBookMetrics
)

from .data_loader import (
    HistoricalDataLoader,
    BookDepthLoader,
    BookDepthData,
    BookTickerLoader,
    BookTickerData,
    TradeData,
    create_volume_bars,
    create_tick_bars
)

from .parameter_calibrator import (
    ParameterCalibrator,
    CalibratedParameters,
    CalibrationBucket,
    ValidationResult
)

__all__ = [
    # Backtest Engine
    'BacktestEngine',
    'BacktestConfig',
    'BacktestResult',
    'Position',
    'Trade',
    'Order',
    'OrderType',
    'OrderSide',
    'OrderStatus',
    'PositionSide',
    
    # Data Loading
    'HistoricalDataLoader',
    
    # Performance Analysis
    'PerformanceAnalyzer',
    
    # Volume Analysis
    'VolumeAnalyzer',
    'VolumeProfile',
    'VolumeBar',
    'VolumeSignal',
    'calculate_volume_momentum',
    
    # Order Book Analysis
    'OrderBookAnalyzer',
    'OrderBookSnapshot',
    'OrderBookMetrics',
    'LiquidityAnalysis',
    'LiquidityState',
    'ImbalanceDirection',
    'calculate_order_book_features',
    'simulate_market_order_execution',
    
    # Market Analysis
    'MarketAnalyzer',
    'MarketConditions',
    'MarketRegime',
    'VolatilityState',
    'VolatilityMetrics',
    'CorrelationAnalysis',
    'calculate_vwap',
    'calculate_twap',
    'calculate_bollinger_bands',
    'calculate_atr',
    'calculate_rsi',
    'calculate_macd',
    'detect_support_resistance',
    
    # Composite Signal Strategy
    'CompositeSignalStrategy',
    'SignalRecord',
    'TradeResult',
    'BookDepthStrategy',
    
    # Book Depth Analysis
    'BookDepthAnalyzer',
    'BookDepthSnapshot',
    'BookDepthMetrics',
    'DepthImbalanceState',
    'LiquidityLevel',
    'load_book_depth_from_dataframe',
    'load_book_depth_from_csv',
    # BookTicker Analysis
    'BookTickerSnapshot',
    'BookTickerMetrics',
    'BookTickerAnalyzer',
    # Combined OrderBook Analysis
    'CombinedOrderBookAnalyzer',
    'CombinedOrderBookMetrics',
    
    # Data Loading (extended)
    'BookDepthLoader',
    'BookDepthData',
    'BookTickerLoader',
    'BookTickerData',
    'TradeData',
    'create_volume_bars',
    'create_tick_bars',
    
    # Parameter Calibration
    'ParameterCalibrator',
    'CalibratedParameters',
    'CalibrationBucket',
    'ValidationResult'
]
