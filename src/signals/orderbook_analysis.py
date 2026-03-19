"""
Order Book Analysis Module

Advanced order book analysis including depth analysis, microstructure metrics,
liquidity analysis, and order flow imbalance detection.
"""

import time as _time_module
import numpy as np
import pandas as pd
import logging
from typing import Dict, List, Tuple
from dataclasses import dataclass
from enum import Enum


logger = logging.getLogger(__name__)


class LiquidityState(Enum):
    """Order book liquidity states"""
    HIGH_LIQUIDITY = "high_liquidity"
    NORMAL_LIQUIDITY = "normal_liquidity"
    LOW_LIQUIDITY = "low_liquidity"
    THIN_BOOK = "thin_book"


class ImbalanceDirection(Enum):
    """Order book imbalance direction"""
    BID_HEAVY = "bid_heavy"
    ASK_HEAVY = "ask_heavy"
    BALANCED = "balanced"


@dataclass
class OrderBookSnapshot:
    """Order book snapshot with analysis"""
    timestamp: float
    bids: np.ndarray  # Shape: (levels, 2) - [price, quantity]
    asks: np.ndarray  # Shape: (levels, 2) - [price, quantity]
    
    @property
    def best_bid(self) -> float:
        return self.bids[0, 0] if len(self.bids) > 0 else 0.0
    
    @property
    def best_ask(self) -> float:
        return self.asks[0, 0] if len(self.asks) > 0 else 0.0
    
    @property
    def mid_price(self) -> float:
        return (self.best_bid + self.best_ask) / 2
    
    @property
    def spread(self) -> float:
        return self.best_ask - self.best_bid
    
    @property
    def spread_bps(self) -> float:
        mid = self.mid_price
        if mid > 0:
            return (self.spread / mid) * 10000
        return 0.0
    
    @property
    def total_bid_depth(self) -> float:
        return np.sum(self.bids[:, 1]) if len(self.bids) > 0 else 0.0
    
    @property
    def total_ask_depth(self) -> float:
        return np.sum(self.asks[:, 1]) if len(self.asks) > 0 else 0.0
    
    @property
    def depth_imbalance(self) -> float:
        total = self.total_bid_depth + self.total_ask_depth
        if total > 0:
            return (self.total_bid_depth - self.total_ask_depth) / total
        return 0.0


@dataclass
class OrderBookMetrics:
    """Comprehensive order book metrics"""
    timestamp: float
    mid_price: float
    spread: float
    spread_bps: float
    
    # Depth metrics
    bid_depth_1: float  # Best bid depth
    ask_depth_1: float  # Best ask depth
    bid_depth_5: float  # Top 5 bid depth
    ask_depth_5: float  # Top 5 ask depth
    bid_depth_10: float  # Top 10 bid depth
    ask_depth_10: float  # Top 10 ask depth
    total_bid_depth: float
    total_ask_depth: float
    
    # Imbalance metrics
    depth_imbalance_1: float
    depth_imbalance_5: float
    depth_imbalance_10: float
    depth_imbalance_total: float
    
    # Price levels
    bid_weighted_price: float  # Volume-weighted bid price
    ask_weighted_price: float  # Volume-weighted ask price
    microprice: float  # Imbalance-weighted mid price
    
    # Liquidity metrics
    bid_liquidity_score: float  # Depth-weighted distance from mid
    ask_liquidity_score: float
    
    def to_dict(self) -> Dict:
        return {
            'timestamp': self.timestamp,
            'mid_price': self.mid_price,
            'spread': self.spread,
            'spread_bps': self.spread_bps,
            'bid_depth_1': self.bid_depth_1,
            'ask_depth_1': self.ask_depth_1,
            'bid_depth_5': self.bid_depth_5,
            'ask_depth_5': self.ask_depth_5,
            'depth_imbalance_5': self.depth_imbalance_5,
            'microprice': self.microprice
        }


@dataclass
class LiquidityAnalysis:
    """Liquidity analysis results"""
    state: LiquidityState
    spread_percentile: float
    depth_percentile: float
    estimated_slippage_bps: Dict[float, float]  # Size -> slippage in bps
    market_impact_estimate: float
    liquidity_score: float  # 0-100


class OrderBookAnalyzer:
    """
    Advanced order book analysis system.
    
    Features:
    - Depth analysis and visualization
    - Imbalance detection
    - Microprice calculation
    - Liquidity scoring
    - Market impact estimation
    - Spread analysis
    """
    
    def __init__(
        self,
        depth_levels: int = 10,
        imbalance_threshold: float = 0.3,
        spread_history_size: int = 1000
    ):
        """
        Initialize order book analyzer.
        
        Args:
            depth_levels: Number of depth levels to analyze
            imbalance_threshold: Threshold for significant imbalance
            spread_history_size: Size of spread history for percentile calculation
        """
        self.depth_levels = depth_levels
        self.imbalance_threshold = imbalance_threshold
        self.spread_history_size = spread_history_size
        
        # Historical tracking
        self.spread_history: List[float] = []
        self.depth_history: List[float] = []
    
    def analyze_snapshot(
        self,
        bids: np.ndarray,
        asks: np.ndarray,
        timestamp: float = None
    ) -> OrderBookMetrics:
        """
        Analyze a single order book snapshot.
        
        Args:
            bids: Bid levels (price, quantity)
            asks: Ask levels (price, quantity)
            timestamp: Snapshot timestamp
            
        Returns:
            OrderBookMetrics object
        """
        if timestamp is None:
            timestamp = _time_module.time()
        
        # Handle empty order book
        if len(bids) == 0 or len(asks) == 0:
            return OrderBookMetrics(
                timestamp=timestamp,
                mid_price=0.0,
                spread=0.0,
                spread_bps=0.0,
                bid_depth_1=0.0,
                ask_depth_1=0.0,
                bid_depth_5=0.0,
                ask_depth_5=0.0,
                bid_depth_10=0.0,
                ask_depth_10=0.0,
                total_bid_depth=0.0,
                total_ask_depth=0.0,
                depth_imbalance_1=0.0,
                depth_imbalance_5=0.0,
                depth_imbalance_10=0.0,
                depth_imbalance_total=0.0,
                bid_weighted_price=0.0,
                ask_weighted_price=0.0,
                microprice=0.0,
                bid_liquidity_score=0.0,
                ask_liquidity_score=0.0
            )
        
        # Basic metrics
        best_bid = bids[0, 0]
        best_ask = asks[0, 0]
        mid_price = (best_bid + best_ask) / 2
        spread = best_ask - best_bid
        spread_bps = (spread / mid_price) * 10000 if mid_price > 0 else 0.0
        
        # Depth at various levels
        bid_depth_1 = bids[0, 1]
        ask_depth_1 = asks[0, 1]
        bid_depth_5 = np.sum(bids[:5, 1]) if len(bids) >= 5 else np.sum(bids[:, 1])
        ask_depth_5 = np.sum(asks[:5, 1]) if len(asks) >= 5 else np.sum(asks[:, 1])
        bid_depth_10 = np.sum(bids[:10, 1]) if len(bids) >= 10 else np.sum(bids[:, 1])
        ask_depth_10 = np.sum(asks[:10, 1]) if len(asks) >= 10 else np.sum(asks[:, 1])
        total_bid_depth = np.sum(bids[:, 1])
        total_ask_depth = np.sum(asks[:, 1])
        
        # Imbalance at various levels
        def calc_imbalance(bid_d, ask_d):
            total = bid_d + ask_d
            return (bid_d - ask_d) / total if total > 0 else 0.0
        
        depth_imbalance_1 = calc_imbalance(bid_depth_1, ask_depth_1)
        depth_imbalance_5 = calc_imbalance(bid_depth_5, ask_depth_5)
        depth_imbalance_10 = calc_imbalance(bid_depth_10, ask_depth_10)
        depth_imbalance_total = calc_imbalance(total_bid_depth, total_ask_depth)
        
        # Volume-weighted prices
        bid_weighted_price = np.average(bids[:, 0], weights=bids[:, 1])
        ask_weighted_price = np.average(asks[:, 0], weights=asks[:, 1])
        
        # Microprice (imbalance-weighted mid price)
        # microprice = mid + imbalance * (spread/2)
        microprice = mid_price + depth_imbalance_1 * (spread / 2)
        
        # Liquidity scores (lower = more liquid)
        # Based on weighted distance of depth from mid price
        bid_distances = (mid_price - bids[:, 0]) / mid_price
        ask_distances = (asks[:, 0] - mid_price) / mid_price
        
        bid_liquidity_score = np.sum(bid_distances * bids[:, 1]) / total_bid_depth if total_bid_depth > 0 else 0.0
        ask_liquidity_score = np.sum(ask_distances * asks[:, 1]) / total_ask_depth if total_ask_depth > 0 else 0.0
        
        # Update history
        self.spread_history.append(spread)
        if len(self.spread_history) > self.spread_history_size:
            self.spread_history.pop(0)
        
        self.depth_history.append(total_bid_depth + total_ask_depth)
        if len(self.depth_history) > self.spread_history_size:
            self.depth_history.pop(0)
        
        return OrderBookMetrics(
            timestamp=timestamp,
            mid_price=mid_price,
            spread=spread,
            spread_bps=spread_bps,
            bid_depth_1=bid_depth_1,
            ask_depth_1=ask_depth_1,
            bid_depth_5=bid_depth_5,
            ask_depth_5=ask_depth_5,
            bid_depth_10=bid_depth_10,
            ask_depth_10=ask_depth_10,
            total_bid_depth=total_bid_depth,
            total_ask_depth=total_ask_depth,
            depth_imbalance_1=depth_imbalance_1,
            depth_imbalance_5=depth_imbalance_5,
            depth_imbalance_10=depth_imbalance_10,
            depth_imbalance_total=depth_imbalance_total,
            bid_weighted_price=bid_weighted_price,
            ask_weighted_price=ask_weighted_price,
            microprice=microprice,
            bid_liquidity_score=bid_liquidity_score,
            ask_liquidity_score=ask_liquidity_score
        )
    
    def estimate_slippage(
        self,
        bids: np.ndarray,
        asks: np.ndarray,
        order_size: float,
        side: str
    ) -> Tuple[float, float]:
        """
        Estimate slippage for a market order.
        
        Args:
            bids: Bid levels
            asks: Ask levels
            order_size: Order quantity
            side: 'buy' or 'sell'
            
        Returns:
            Tuple of (execution_price, slippage_bps)
        """
        mid_price = (bids[0, 0] + asks[0, 0]) / 2
        
        if side == 'buy':
            levels = asks
        else:
            levels = bids
        
        remaining = order_size
        total_cost = 0.0
        
        for price, quantity in levels:
            if remaining <= 0:
                break
            
            filled = min(remaining, quantity)
            total_cost += filled * price
            remaining -= filled
        
        if order_size - remaining > 0:
            execution_price = total_cost / (order_size - remaining)
        else:
            execution_price = levels[0, 0]
        
        slippage_bps = abs(execution_price - mid_price) / mid_price * 10000
        
        return execution_price, slippage_bps
    
    def analyze_liquidity(
        self,
        bids: np.ndarray,
        asks: np.ndarray,
        test_sizes: List[float] = None
    ) -> LiquidityAnalysis:
        """
        Perform comprehensive liquidity analysis.
        
        Args:
            bids: Bid levels
            asks: Ask levels
            test_sizes: Order sizes to test for slippage
            
        Returns:
            LiquidityAnalysis object
        """
        if test_sizes is None:
            test_sizes = [0.1, 0.5, 1.0, 5.0, 10.0]  # Example sizes
        
        mid_price = (bids[0, 0] + asks[0, 0]) / 2
        spread = asks[0, 0] - bids[0, 0]
        total_depth = np.sum(bids[:, 1]) + np.sum(asks[:, 1])
        
        # Spread percentile
        if len(self.spread_history) > 0:
            spread_percentile = (sum(s <= spread for s in self.spread_history) / 
                               len(self.spread_history) * 100)
        else:
            spread_percentile = 50.0
        
        # Depth percentile
        if len(self.depth_history) > 0:
            depth_percentile = (sum(d <= total_depth for d in self.depth_history) / 
                              len(self.depth_history) * 100)
        else:
            depth_percentile = 50.0
        
        # Estimate slippage for various sizes
        slippage_bps = {}
        for size in test_sizes:
            _, slip_buy = self.estimate_slippage(bids, asks, size, 'buy')
            _, slip_sell = self.estimate_slippage(bids, asks, size, 'sell')
            slippage_bps[size] = (slip_buy + slip_sell) / 2
        
        # Market impact estimate (simplified)
        market_impact = spread / mid_price * 10000  # Base impact is the spread
        
        # Liquidity score (0-100, higher is better)
        liquidity_score = (
            (100 - spread_percentile) * 0.4 +  # Tighter spread = better
            depth_percentile * 0.4 +  # More depth = better
            (100 - min(slippage_bps.get(1.0, 0), 100)) * 0.2  # Less slippage = better
        )
        
        # Determine state
        if spread_percentile > 80 or depth_percentile < 20:
            state = LiquidityState.THIN_BOOK
        elif spread_percentile > 60 or depth_percentile < 40:
            state = LiquidityState.LOW_LIQUIDITY
        elif spread_percentile < 30 and depth_percentile > 60:
            state = LiquidityState.HIGH_LIQUIDITY
        else:
            state = LiquidityState.NORMAL_LIQUIDITY
        
        return LiquidityAnalysis(
            state=state,
            spread_percentile=spread_percentile,
            depth_percentile=depth_percentile,
            estimated_slippage_bps=slippage_bps,
            market_impact_estimate=market_impact,
            liquidity_score=liquidity_score
        )
    
    def detect_imbalance_signal(
        self,
        metrics: OrderBookMetrics
    ) -> Tuple[ImbalanceDirection, float]:
        """
        Detect order book imbalance and generate signal.
        
        Args:
            metrics: Order book metrics
            
        Returns:
            Tuple of (direction, confidence)
        """
        imbalance = metrics.depth_imbalance_5  # Use top 5 levels
        
        if imbalance > self.imbalance_threshold:
            direction = ImbalanceDirection.BID_HEAVY
            confidence = min(abs(imbalance) / 0.5, 1.0)  # Normalize to 0-1
        elif imbalance < -self.imbalance_threshold:
            direction = ImbalanceDirection.ASK_HEAVY
            confidence = min(abs(imbalance) / 0.5, 1.0)
        else:
            direction = ImbalanceDirection.BALANCED
            confidence = 1.0 - abs(imbalance) / self.imbalance_threshold
        
        return direction, confidence
    
    def analyze_price_levels(
        self,
        bids: np.ndarray,
        asks: np.ndarray
    ) -> Dict:
        """
        Analyze key price levels from order book.
        
        Args:
            bids: Bid levels
            asks: Ask levels
            
        Returns:
            Dictionary with key price levels
        """
        # Find large orders (potential support/resistance)
        bid_quantities = bids[:, 1]
        ask_quantities = asks[:, 1]
        
        bid_threshold = np.percentile(bid_quantities, 90)
        ask_threshold = np.percentile(ask_quantities, 90)
        
        large_bids = bids[bid_quantities >= bid_threshold]
        large_asks = asks[ask_quantities >= ask_threshold]
        
        # Find price clusters
        bid_prices = bids[:, 0]
        ask_prices = asks[:, 0]
        
        return {
            'best_bid': bids[0, 0],
            'best_ask': asks[0, 0],
            'mid_price': (bids[0, 0] + asks[0, 0]) / 2,
            'large_bid_levels': large_bids.tolist(),
            'large_ask_levels': large_asks.tolist(),
            'bid_price_range': (bid_prices.min(), bid_prices.max()),
            'ask_price_range': (ask_prices.min(), ask_prices.max()),
            'total_bid_depth': np.sum(bid_quantities),
            'total_ask_depth': np.sum(ask_quantities)
        }


def calculate_order_book_features(
    orderbook_df: pd.DataFrame,
    depth_levels: int = 5
) -> pd.DataFrame:
    """
    Calculate order book features from order book data.
    
    Args:
        orderbook_df: DataFrame with order book data
        depth_levels: Number of depth levels to include
        
    Returns:
        DataFrame with order book features
    """
    features = pd.DataFrame(index=orderbook_df.index)
    
    # Price columns
    bid_price_cols = [f'bid_price_{i}' for i in range(1, depth_levels + 1)]
    ask_price_cols = [f'ask_price_{i}' for i in range(1, depth_levels + 1)]
    bid_vol_cols = [f'bid_volume_{i}' for i in range(1, depth_levels + 1)]
    ask_vol_cols = [f'ask_volume_{i}' for i in range(1, depth_levels + 1)]
    
    # Mid price and spread
    features['mid_price'] = (orderbook_df['bid_price_1'] + orderbook_df['ask_price_1']) / 2
    features['spread'] = orderbook_df['ask_price_1'] - orderbook_df['bid_price_1']
    features['spread_bps'] = features['spread'] / features['mid_price'] * 10000
    
    # Depth
    features['bid_depth'] = orderbook_df[bid_vol_cols].sum(axis=1)
    features['ask_depth'] = orderbook_df[ask_vol_cols].sum(axis=1)
    features['total_depth'] = features['bid_depth'] + features['ask_depth']
    
    # Imbalance
    features['depth_imbalance'] = (features['bid_depth'] - features['ask_depth']) / features['total_depth']
    
    # First level imbalance
    features['imbalance_1'] = (
        (orderbook_df['bid_volume_1'] - orderbook_df['ask_volume_1']) /
        (orderbook_df['bid_volume_1'] + orderbook_df['ask_volume_1'])
    )
    
    # Volume-weighted mid price (microprice)
    bid_weight = orderbook_df['bid_volume_1']
    ask_weight = orderbook_df['ask_volume_1']
    total_weight = bid_weight + ask_weight
    
    features['microprice'] = (
        orderbook_df['bid_price_1'] * ask_weight +
        orderbook_df['ask_price_1'] * bid_weight
    ) / total_weight
    
    # Price range
    features['bid_range'] = orderbook_df['bid_price_1'] - orderbook_df[f'bid_price_{depth_levels}']
    features['ask_range'] = orderbook_df[f'ask_price_{depth_levels}'] - orderbook_df['ask_price_1']
    
    return features


def simulate_market_order_execution(
    bids: np.ndarray,
    asks: np.ndarray,
    side: str,
    quantity: float
) -> Dict:
    """
    Simulate market order execution against order book.
    
    Args:
        bids: Bid levels
        asks: Ask levels
        side: 'buy' or 'sell'
        quantity: Order quantity
        
    Returns:
        Execution details dictionary
    """
    mid_price = (bids[0, 0] + asks[0, 0]) / 2
    
    if side == 'buy':
        levels = asks.copy()
    else:
        levels = bids.copy()
    
    fills = []
    remaining = quantity
    total_value = 0.0
    
    for price, available in levels:
        if remaining <= 0:
            break
        
        fill_qty = min(remaining, available)
        fills.append({
            'price': price,
            'quantity': fill_qty,
            'value': price * fill_qty
        })
        
        total_value += price * fill_qty
        remaining -= fill_qty
    
    filled_qty = quantity - remaining
    avg_price = total_value / filled_qty if filled_qty > 0 else 0.0
    slippage = abs(avg_price - mid_price)
    slippage_bps = (slippage / mid_price) * 10000 if mid_price > 0 else 0.0
    
    return {
        'side': side,
        'requested_quantity': quantity,
        'filled_quantity': filled_qty,
        'unfilled_quantity': remaining,
        'average_price': avg_price,
        'total_value': total_value,
        'slippage': slippage,
        'slippage_bps': slippage_bps,
        'fills': fills,
        'levels_consumed': len(fills)
    }
