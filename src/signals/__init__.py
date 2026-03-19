"""
Signals Layer Module
Contains signal types, signal generators, and analysis tools
"""

from .volume_analyzer import (
    VolumeAnalyzer,
    VolumeSignal,
    VolumeSignalType,
    TradeRecord,
    VolumeBar,
)

from .orderbook_analysis import (
    OrderBookAnalyzer,
    OrderBookSnapshot,
    OrderBookMetrics,
    LiquidityAnalysis,
    LiquidityState,
    ImbalanceDirection,
    calculate_order_book_features,
    simulate_market_order_execution,
)

from .book_depth_analyzer import (
    BookDepthAnalyzer,
    BookDepthSnapshot,
    BookDepthMetrics,
    DepthImbalanceState,
    LiquidityLevel,
    load_book_depth_from_dataframe,
    load_book_depth_from_csv,
    BookTickerSnapshot,
    BookTickerMetrics,
    BookTickerAnalyzer,
    CombinedOrderBookAnalyzer,
    CombinedOrderBookMetrics,
)

from .orderbook_dynamics import OrderBookDynamics

from .orderbook_to_depth_converter import (
    OrderBookToDepthConverter,
    RealTimeDepthAnalyzer,
)

__all__ = [
    # Volume Analysis
    'VolumeAnalyzer',
    'VolumeSignal',
    'VolumeSignalType',
    'TradeRecord',
    'VolumeBar',
    # Order Book Analysis
    'OrderBookAnalyzer',
    'OrderBookSnapshot',
    'OrderBookMetrics',
    'LiquidityAnalysis',
    'LiquidityState',
    'ImbalanceDirection',
    'calculate_order_book_features',
    'simulate_market_order_execution',
    # Book Depth Analysis
    'BookDepthAnalyzer',
    'BookDepthSnapshot',
    'BookDepthMetrics',
    'DepthImbalanceState',
    'LiquidityLevel',
    'load_book_depth_from_dataframe',
    'load_book_depth_from_csv',
    'BookTickerSnapshot',
    'BookTickerMetrics',
    'BookTickerAnalyzer',
    'CombinedOrderBookAnalyzer',
    'CombinedOrderBookMetrics',
    # Order Book Dynamics
    'OrderBookDynamics',
    # Depth Converter
    'OrderBookToDepthConverter',
    'RealTimeDepthAnalyzer',
]
