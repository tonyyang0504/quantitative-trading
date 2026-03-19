"""
Book Depth Analyzer Module

Analyzes percentage-based order book depth data from Binance Vision.
This data format provides cumulative depth at various percentage levels
from the mid-price, rather than individual price levels.

Data format:
    timestamp: When snapshot was taken
    percentage: Distance from mid-price (e.g., -5 = 5% below, +3 = 3% above)
    depth: Cumulative quantity at that percentage level
    notional: Cumulative notional value at that level
"""

import numpy as np
import pandas as pd
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from collections import deque
from enum import Enum


logger = logging.getLogger(__name__)


class DepthImbalanceState(Enum):
    """Depth imbalance states"""
    STRONG_BID = "strong_bid"      # Much more buy support
    MODERATE_BID = "moderate_bid"  # Slightly more buy support
    BALANCED = "balanced"          # Roughly equal
    MODERATE_ASK = "moderate_ask"  # Slightly more sell pressure
    STRONG_ASK = "strong_ask"      # Much more sell pressure


class LiquidityLevel(Enum):
    """Liquidity level classification"""
    VERY_HIGH = "very_high"
    HIGH = "high"
    NORMAL = "normal"
    LOW = "low"
    VERY_LOW = "very_low"


@dataclass
class BookDepthSnapshot:
    """Single book depth snapshot at a specific timestamp"""
    timestamp: float
    
    # Depth at various percentage levels (cumulative)
    # Negative = bid side, Positive = ask side
    bid_depth: Dict[int, float] = field(default_factory=dict)  # {-1: depth, -2: depth, ...}
    ask_depth: Dict[int, float] = field(default_factory=dict)  # {1: depth, 2: depth, ...}
    
    # Notional values
    bid_notional: Dict[int, float] = field(default_factory=dict)
    ask_notional: Dict[int, float] = field(default_factory=dict)
    
    def get_bid_depth_at(self, pct: int) -> float:
        """Get cumulative bid depth at X% below mid-price"""
        return self.bid_depth.get(-abs(pct), 0.0)
    
    def get_ask_depth_at(self, pct: int) -> float:
        """Get cumulative ask depth at X% above mid-price"""
        return self.ask_depth.get(abs(pct), 0.0)
    
    def get_depth_imbalance(self, pct: int = 5) -> float:
        """
        Calculate depth imbalance at specified % level.
        Returns value between -1 (all asks) and +1 (all bids)
        """
        bid = self.get_bid_depth_at(pct)
        ask = self.get_ask_depth_at(pct)
        total = bid + ask
        if total == 0:
            return 0.0
        return (bid - ask) / total
    
    def get_incremental_depth(self, pct: int, side: str = 'bid') -> float:
        """
        Get incremental (non-cumulative) depth at a specific % level.
        E.g., depth only between -4% and -5%, not cumulative from mid.
        """
        if side == 'bid':
            current = self.bid_depth.get(-abs(pct), 0.0)
            previous = self.bid_depth.get(-abs(pct) + 1, 0.0) if pct > 1 else 0.0
        else:
            current = self.ask_depth.get(abs(pct), 0.0)
            previous = self.ask_depth.get(abs(pct) - 1, 0.0) if pct > 1 else 0.0
        return max(0, current - previous)


@dataclass
class BookDepthMetrics:
    """Comprehensive book depth metrics for a snapshot"""
    timestamp: float
    
    # Imbalance metrics at different levels
    imbalance_1pct: float = 0.0  # Imbalance within 1%
    imbalance_2pct: float = 0.0  # Imbalance within 2%
    imbalance_3pct: float = 0.0  # Imbalance within 3%
    imbalance_5pct: float = 0.0  # Imbalance within 5%
    
    # Total depth
    total_bid_depth: float = 0.0  # At max level (e.g., 5%)
    total_ask_depth: float = 0.0
    
    # Notional values
    total_bid_notional: float = 0.0
    total_ask_notional: float = 0.0
    
    # Liquidity scores (0-100)
    bid_liquidity_score: float = 0.0
    ask_liquidity_score: float = 0.0
    overall_liquidity_score: float = 0.0
    
    # Depth distribution (how concentrated is liquidity near mid)
    bid_depth_concentration: float = 0.0  # Higher = more depth near mid
    ask_depth_concentration: float = 0.0
    
    # Derived signals
    depth_signal: float = 0.0  # Combined signal [-1, 1]
    liquidity_state: LiquidityLevel = LiquidityLevel.NORMAL
    imbalance_state: DepthImbalanceState = DepthImbalanceState.BALANCED
    
    def to_dict(self) -> Dict:
        """Convert to dictionary"""
        return {
            'timestamp': self.timestamp,
            'imbalance_1pct': self.imbalance_1pct,
            'imbalance_2pct': self.imbalance_2pct,
            'imbalance_3pct': self.imbalance_3pct,
            'imbalance_5pct': self.imbalance_5pct,
            'total_bid_depth': self.total_bid_depth,
            'total_ask_depth': self.total_ask_depth,
            'total_bid_notional': self.total_bid_notional,
            'total_ask_notional': self.total_ask_notional,
            'bid_liquidity_score': self.bid_liquidity_score,
            'ask_liquidity_score': self.ask_liquidity_score,
            'overall_liquidity_score': self.overall_liquidity_score,
            'depth_signal': self.depth_signal,
            'liquidity_state': self.liquidity_state.value,
            'imbalance_state': self.imbalance_state.value
        }


class BookDepthAnalyzer:
    """
    Analyzer for percentage-based book depth data.
    
    Works with Binance Vision bookDepth data format which provides
    cumulative depth at percentage intervals from mid-price.
    
    Features:
    - Depth imbalance calculation at various % levels
    - Liquidity scoring
    - Depth change detection over time
    - Signal generation for backtesting
    """
    
    def __init__(
        self,
        max_pct_level: int = 5,
        history_size: int = 1000,
        strong_imbalance_threshold: float = 0.4,
        moderate_imbalance_threshold: float = 0.2,
        signal_weights: Optional[Dict[int, float]] = None
    ):
        """
        Initialize book depth analyzer.
        
        Args:
            max_pct_level: Maximum percentage level to analyze (default 5%)
            history_size: Number of snapshots to keep in history
            strong_imbalance_threshold: Threshold for strong imbalance signal
            moderate_imbalance_threshold: Threshold for moderate imbalance
            signal_weights: Weights for different % levels in signal calculation
        """
        self.max_pct_level = max_pct_level
        self.history_size = history_size
        self.strong_imbalance_threshold = strong_imbalance_threshold
        self.moderate_imbalance_threshold = moderate_imbalance_threshold
        
        # Default weights: closer levels have higher weight
        self.signal_weights = signal_weights or {
            1: 0.35,  # 1% level has highest weight
            2: 0.30,
            3: 0.20,
            4: 0.10,
            5: 0.05
        }
        
        # History tracking
        self.snapshot_history: deque = deque(maxlen=history_size)
        self.metrics_history: deque = deque(maxlen=history_size)
        
        # Running statistics for normalization (Welford's algorithm)
        self.depth_stats = {
            'bid_mean': 0.0,
            'bid_m2': 0.0,
            'bid_std': 0.0,
            'ask_mean': 0.0,
            'ask_m2': 0.0,
            'ask_std': 0.0,
            'total_mean': 0.0,
            'total_m2': 0.0,
            'total_std': 0.0
        }
        self._stats_count = 0
    
    def reset(self):
        """Reset analyzer state"""
        self.snapshot_history.clear()
        self.metrics_history.clear()
        self.depth_stats = {
            'bid_mean': 0.0, 'bid_std': 1.0,
            'ask_mean': 0.0, 'ask_std': 1.0,
            'total_mean': 0.0, 'total_std': 1.0
        }
        self._stats_count = 0
    
    def parse_depth_row(
        self,
        timestamp: float,
        percentage: int,
        depth: float,
        notional: float,
        current_snapshot: Optional[BookDepthSnapshot] = None
    ) -> BookDepthSnapshot:
        """
        Parse a single row of book depth data.
        
        Call this for each row with the same timestamp to build a complete snapshot.
        
        Args:
            timestamp: Unix timestamp
            percentage: Percentage level (-5 to +5, excluding 0)
            depth: Cumulative depth at this level
            notional: Cumulative notional value
            current_snapshot: Existing snapshot to add to (or None to create new)
            
        Returns:
            Updated BookDepthSnapshot
        """
        if current_snapshot is None or current_snapshot.timestamp != timestamp:
            current_snapshot = BookDepthSnapshot(timestamp=timestamp)
        
        if percentage < 0:
            # Bid side
            current_snapshot.bid_depth[percentage] = depth
            current_snapshot.bid_notional[percentage] = notional
        elif percentage > 0:
            # Ask side
            current_snapshot.ask_depth[percentage] = depth
            current_snapshot.ask_notional[percentage] = notional
        
        return current_snapshot
    
    def add_snapshot(self, snapshot: BookDepthSnapshot) -> BookDepthMetrics:
        """
        Add a complete snapshot and calculate metrics.
        
        Args:
            snapshot: Complete BookDepthSnapshot
            
        Returns:
            BookDepthMetrics for this snapshot
        """
        self.snapshot_history.append(snapshot)
        
        # Calculate metrics
        metrics = self._calculate_metrics(snapshot)
        self.metrics_history.append(metrics)
        
        # Update running statistics
        self._update_stats(snapshot)
        
        return metrics
    
    def _calculate_metrics(self, snapshot: BookDepthSnapshot) -> BookDepthMetrics:
        """Calculate comprehensive metrics from a snapshot"""
        timestamp = snapshot.timestamp
        
        # Imbalance at various levels
        imbalance_1pct = snapshot.get_depth_imbalance(1)
        imbalance_2pct = snapshot.get_depth_imbalance(2)
        imbalance_3pct = snapshot.get_depth_imbalance(3)
        imbalance_4pct = snapshot.get_depth_imbalance(4)
        imbalance_5pct = snapshot.get_depth_imbalance(5)

        # Total depth (at max level)
        total_bid_depth = snapshot.get_bid_depth_at(self.max_pct_level)
        total_ask_depth = snapshot.get_ask_depth_at(self.max_pct_level)

        # Total notional
        total_bid_notional = snapshot.bid_notional.get(-self.max_pct_level, 0.0)
        total_ask_notional = snapshot.ask_notional.get(self.max_pct_level, 0.0)

        # Liquidity scores (normalized 0-100)
        bid_liquidity_score = self._calculate_liquidity_score(total_bid_depth, 'bid')
        ask_liquidity_score = self._calculate_liquidity_score(total_ask_depth, 'ask')
        overall_liquidity_score = (bid_liquidity_score + ask_liquidity_score) / 2

        # Depth concentration (how much is near mid vs far)
        bid_depth_concentration = self._calculate_concentration(snapshot, 'bid')
        ask_depth_concentration = self._calculate_concentration(snapshot, 'ask')

        # Combined signal
        depth_signal = self._calculate_depth_signal(
            imbalance_1pct, imbalance_2pct, imbalance_3pct, imbalance_5pct,
            imbalance_4pct
        )
        
        # Classify states
        imbalance_state = self._classify_imbalance(depth_signal)
        liquidity_state = self._classify_liquidity(overall_liquidity_score)
        
        return BookDepthMetrics(
            timestamp=timestamp,
            imbalance_1pct=imbalance_1pct,
            imbalance_2pct=imbalance_2pct,
            imbalance_3pct=imbalance_3pct,
            imbalance_5pct=imbalance_5pct,
            total_bid_depth=total_bid_depth,
            total_ask_depth=total_ask_depth,
            total_bid_notional=total_bid_notional,
            total_ask_notional=total_ask_notional,
            bid_liquidity_score=bid_liquidity_score,
            ask_liquidity_score=ask_liquidity_score,
            overall_liquidity_score=overall_liquidity_score,
            bid_depth_concentration=bid_depth_concentration,
            ask_depth_concentration=ask_depth_concentration,
            depth_signal=depth_signal,
            liquidity_state=liquidity_state,
            imbalance_state=imbalance_state
        )
    
    def _calculate_liquidity_score(self, depth: float, side: str) -> float:
        """
        Calculate liquidity score (0-100) based on historical depth.
        """
        if self._stats_count < 10:
            return 50.0  # Not enough data, return neutral
        
        mean_key = f'{side}_mean'
        std_key = f'{side}_std'
        
        mean = self.depth_stats[mean_key]
        std = self.depth_stats[std_key]
        
        if std == 0:
            return 50.0
        
        # Z-score based scoring
        z_score = (depth - mean) / std
        
        # Convert to 0-100 scale (sigmoid-like)
        score = 50 + 50 * np.tanh(z_score / 2)
        
        return np.clip(score, 0, 100)
    
    def _calculate_concentration(self, snapshot: BookDepthSnapshot, side: str) -> float:
        """
        Calculate how concentrated depth is near the mid-price.
        Returns value 0-1, higher means more depth near mid.
        """
        if side == 'bid':
            depth_1 = snapshot.get_bid_depth_at(1)
            depth_5 = snapshot.get_bid_depth_at(5)
        else:
            depth_1 = snapshot.get_ask_depth_at(1)
            depth_5 = snapshot.get_ask_depth_at(5)
        
        if depth_5 == 0:
            return 0.0
        
        # Ratio of near-mid depth to total depth
        return depth_1 / depth_5
    
    def _calculate_depth_signal(
        self,
        imb_1: float,
        imb_2: float,
        imb_3: float,
        imb_5: float,
        imb_4: float = 0.0
    ) -> float:
        """
        Calculate weighted depth signal from imbalances at different levels.
        """
        weights = self.signal_weights

        # Use all 5 levels (1-5%) with proper fallback weights matching defaults
        signal = (
            weights.get(1, 0.35) * imb_1 +
            weights.get(2, 0.30) * imb_2 +
            weights.get(3, 0.20) * imb_3 +
            weights.get(4, 0.10) * imb_4 +
            weights.get(5, 0.05) * imb_5
        )
        
        return np.clip(signal, -1.0, 1.0)
    
    def _classify_imbalance(self, signal: float) -> DepthImbalanceState:
        """Classify imbalance state based on signal strength"""
        if signal > self.strong_imbalance_threshold:
            return DepthImbalanceState.STRONG_BID
        elif signal > self.moderate_imbalance_threshold:
            return DepthImbalanceState.MODERATE_BID
        elif signal < -self.strong_imbalance_threshold:
            return DepthImbalanceState.STRONG_ASK
        elif signal < -self.moderate_imbalance_threshold:
            return DepthImbalanceState.MODERATE_ASK
        else:
            return DepthImbalanceState.BALANCED
    
    def _classify_liquidity(self, score: float) -> LiquidityLevel:
        """Classify liquidity level based on score"""
        if score >= 80:
            return LiquidityLevel.VERY_HIGH
        elif score >= 60:
            return LiquidityLevel.HIGH
        elif score >= 40:
            return LiquidityLevel.NORMAL
        elif score >= 20:
            return LiquidityLevel.LOW
        else:
            return LiquidityLevel.VERY_LOW
    
    def _update_stats(self, snapshot: BookDepthSnapshot):
        """Update running statistics for normalization"""
        bid_depth = snapshot.get_bid_depth_at(self.max_pct_level)
        ask_depth = snapshot.get_ask_depth_at(self.max_pct_level)
        total_depth = bid_depth + ask_depth
        
        # Incremental mean and variance update (Welford's algorithm)
        self._stats_count += 1
        n = self._stats_count
        
        for key, value in [('bid', bid_depth), ('ask', ask_depth), ('total', total_depth)]:
            mean_key = f'{key}_mean'
            m2_key = f'{key}_m2'
            std_key = f'{key}_std'

            old_mean = self.depth_stats[mean_key]
            new_mean = old_mean + (value - old_mean) / n
            self.depth_stats[m2_key] += (value - old_mean) * (value - new_mean)
            self.depth_stats[mean_key] = new_mean

            if n > 1:
                self.depth_stats[std_key] = np.sqrt(max(0, self.depth_stats[m2_key] / (n - 1)))
    
    def get_depth_change(self, lookback: int = 10) -> Dict[str, float]:
        """
        Calculate depth change over the last N snapshots.
        
        Args:
            lookback: Number of snapshots to look back
            
        Returns:
            Dictionary with depth change metrics
        """
        if len(self.metrics_history) < lookback + 1:
            return {
                'bid_depth_change': 0.0,
                'ask_depth_change': 0.0,
                'imbalance_change': 0.0,
                'signal_momentum': 0.0
            }
        
        recent = self.metrics_history[-1]
        past = self.metrics_history[-lookback - 1]
        
        bid_change = (recent.total_bid_depth - past.total_bid_depth) / max(past.total_bid_depth, 1)
        ask_change = (recent.total_ask_depth - past.total_ask_depth) / max(past.total_ask_depth, 1)
        imbalance_change = recent.imbalance_5pct - past.imbalance_5pct
        
        # Signal momentum (trend of depth signal)
        signals = [m.depth_signal for m in list(self.metrics_history)[-lookback:]]
        signal_momentum = np.mean(np.diff(signals)) if len(signals) > 1 else 0.0
        
        return {
            'bid_depth_change': bid_change,
            'ask_depth_change': ask_change,
            'imbalance_change': imbalance_change,
            'signal_momentum': signal_momentum
        }
    
    def get_current_signal(self) -> Tuple[float, float]:
        """
        Get current depth-based trading signal.
        
        Returns:
            Tuple of (signal_strength, confidence)
            signal_strength: -1.0 (strong sell) to +1.0 (strong buy)
            confidence: 0.0 to 1.0
        """
        if len(self.metrics_history) == 0:
            return 0.0, 0.0
        
        recent = self.metrics_history[-1]
        
        # Base signal from depth imbalance
        signal = recent.depth_signal
        
        # Confidence based on:
        # 1. Signal consistency across levels
        level_signals = [
            recent.imbalance_1pct,
            recent.imbalance_2pct,
            recent.imbalance_3pct,
            recent.imbalance_5pct
        ]
        signal_std = np.std(level_signals)
        consistency_confidence = max(0, 1 - signal_std * 2)
        
        # 2. Liquidity confidence (higher liquidity = more reliable)
        liquidity_confidence = recent.overall_liquidity_score / 100
        
        # 3. Historical consistency
        if len(self.metrics_history) >= 5:
            recent_signals = [m.depth_signal for m in list(self.metrics_history)[-5:]]
            recent_std = np.std(recent_signals)
            history_confidence = max(0, 1 - recent_std * 2)
        else:
            history_confidence = 0.5
        
        # Combined confidence
        confidence = (
            0.4 * consistency_confidence +
            0.3 * liquidity_confidence +
            0.3 * history_confidence
        )
        
        return signal, np.clip(confidence, 0, 1)
    
    def get_liquidity_for_size(self, size: float, side: str = 'buy') -> Dict[str, float]:
        """
        Estimate available liquidity for a given trade size.
        
        Args:
            size: Trade size in base currency
            side: 'buy' or 'sell'
            
        Returns:
            Dictionary with liquidity analysis
        """
        if len(self.snapshot_history) == 0:
            return {
                'available': False,
                'estimated_slippage_pct': 0.0,
                'depth_at_1pct': 0.0,
                'sufficient_liquidity': False
            }
        
        snapshot = self.snapshot_history[-1]
        
        # For buy orders, we consume ask depth
        # For sell orders, we consume bid depth
        if side == 'buy':
            depth_1 = snapshot.get_ask_depth_at(1)
            depth_2 = snapshot.get_ask_depth_at(2)
            depth_5 = snapshot.get_ask_depth_at(5)
        else:
            depth_1 = snapshot.get_bid_depth_at(1)
            depth_2 = snapshot.get_bid_depth_at(2)
            depth_5 = snapshot.get_bid_depth_at(5)
        
        # Estimate which % level the order would reach
        if size <= depth_1:
            estimated_slippage = 0.5  # Within 1%, estimate 0.5% avg
        elif size <= depth_2:
            estimated_slippage = 1.5  # Within 2%, estimate 1.5% avg
        elif size <= depth_5:
            estimated_slippage = 3.0  # Within 5%, estimate 3% avg
        else:
            estimated_slippage = 5.0  # Beyond 5%
        
        return {
            'available': True,
            'estimated_slippage_pct': estimated_slippage,
            'depth_at_1pct': depth_1,
            'depth_at_2pct': depth_2,
            'depth_at_5pct': depth_5,
            'sufficient_liquidity': size <= depth_2
        }


def load_book_depth_from_dataframe(
    df: pd.DataFrame,
    analyzer: Optional[BookDepthAnalyzer] = None
) -> Tuple[BookDepthAnalyzer, List[BookDepthMetrics]]:
    """
    Load book depth data from a pandas DataFrame.
    
    Expected columns: timestamp, percentage, depth, notional
    
    Args:
        df: DataFrame with book depth data
        analyzer: Optional existing analyzer to use
        
    Returns:
        Tuple of (analyzer, list of metrics)
    """
    if analyzer is None:
        analyzer = BookDepthAnalyzer()
    
    metrics_list = []
    current_snapshot = None
    current_timestamp = None
    
    # Sort by timestamp to ensure proper grouping
    df_sorted = df.sort_values(['timestamp', 'percentage'])
    
    for _, row in df_sorted.iterrows():
        timestamp = row['timestamp']
        if isinstance(timestamp, str):
            timestamp = pd.to_datetime(timestamp).timestamp()
        elif hasattr(timestamp, 'timestamp'):
            timestamp = timestamp.timestamp()
        
        percentage = int(row['percentage'])
        depth = float(row['depth'])
        notional = float(row['notional'])
        
        # New timestamp = new snapshot
        if current_timestamp != timestamp:
            # Save previous snapshot if exists
            if current_snapshot is not None:
                metrics = analyzer.add_snapshot(current_snapshot)
                metrics_list.append(metrics)
            
            current_timestamp = timestamp
            current_snapshot = None
        
        # Add this row to current snapshot
        current_snapshot = analyzer.parse_depth_row(
            timestamp, percentage, depth, notional, current_snapshot
        )
    
    # Don't forget the last snapshot
    if current_snapshot is not None:
        metrics = analyzer.add_snapshot(current_snapshot)
        metrics_list.append(metrics)
    
    return analyzer, metrics_list


def load_book_depth_from_csv(
    filepath: str,
    analyzer: Optional[BookDepthAnalyzer] = None
) -> Tuple[BookDepthAnalyzer, List[BookDepthMetrics]]:
    """
    Load book depth data from a CSV file.
    
    Args:
        filepath: Path to CSV file
        analyzer: Optional existing analyzer to use
        
    Returns:
        Tuple of (analyzer, list of metrics)
    """
    df = pd.read_csv(filepath)
    return load_book_depth_from_dataframe(df, analyzer)


# =============================================================================
# Book Ticker Analyzer (Best Bid/Ask Data)
# =============================================================================

@dataclass
class BookTickerSnapshot:
    """Single book ticker snapshot (best bid/ask)"""
    timestamp: float
    update_id: int
    best_bid_price: float
    best_bid_qty: float
    best_ask_price: float
    best_ask_qty: float
    
    @property
    def mid_price(self) -> float:
        """Calculate mid price"""
        return (self.best_bid_price + self.best_ask_price) / 2
    
    @property
    def spread(self) -> float:
        """Calculate bid-ask spread"""
        return self.best_ask_price - self.best_bid_price
    
    @property
    def spread_bps(self) -> float:
        """Calculate spread in basis points"""
        mid = self.mid_price
        if mid > 0:
            return (self.spread / mid) * 10000
        return 0.0
    
    @property
    def top_imbalance(self) -> float:
        """Calculate top-of-book imbalance"""
        total = self.best_bid_qty + self.best_ask_qty
        if total > 0:
            return (self.best_bid_qty - self.best_ask_qty) / total
        return 0.0


@dataclass
class BookTickerMetrics:
    """Comprehensive book ticker metrics"""
    timestamp: float
    
    # Price metrics
    mid_price: float = 0.0
    best_bid: float = 0.0
    best_ask: float = 0.0
    
    # Spread metrics
    spread: float = 0.0
    spread_bps: float = 0.0
    spread_percentile: float = 50.0  # Where current spread falls in history
    
    # Top-of-book
    best_bid_qty: float = 0.0
    best_ask_qty: float = 0.0
    top_imbalance: float = 0.0
    
    # Derived signals
    microprice: float = 0.0  # Imbalance-weighted mid price
    spread_signal: float = 0.0  # -1 (wide) to +1 (tight)
    
    def to_dict(self) -> Dict:
        return {
            'timestamp': self.timestamp,
            'mid_price': self.mid_price,
            'best_bid': self.best_bid,
            'best_ask': self.best_ask,
            'spread': self.spread,
            'spread_bps': self.spread_bps,
            'top_imbalance': self.top_imbalance,
            'microprice': self.microprice,
            'spread_signal': self.spread_signal
        }


class BookTickerAnalyzer:
    """
    Analyzer for book ticker data (best bid/ask).
    
    Provides:
    - Spread analysis
    - Microprice calculation
    - Top-of-book imbalance
    """
    
    def __init__(
        self,
        history_size: int = 10000,
        spread_history_size: int = 1000
    ):
        """
        Initialize book ticker analyzer.
        
        Args:
            history_size: Number of snapshots to keep in history
            spread_history_size: Size of spread history for percentile calculation
        """
        self.history_size = history_size
        self.spread_history_size = spread_history_size
        
        self.snapshot_history: deque = deque(maxlen=history_size)
        self.metrics_history: deque = deque(maxlen=history_size)
        self.spread_history: deque = deque(maxlen=spread_history_size)
        
        # Running statistics (Welford's algorithm)
        self.stats = {
            'spread_mean': 0.0,
            'spread_m2': 0.0,
            'spread_std': 0.0,
            'price_mean': 0.0
        }
        self._stats_count = 0
    
    def reset(self):
        """Reset analyzer state"""
        self.snapshot_history.clear()
        self.metrics_history.clear()
        self.spread_history.clear()
        self.stats = {'spread_mean': 0.0, 'spread_std': 1.0, 'price_mean': 0.0}
        self._stats_count = 0
    
    def add_snapshot(self, snapshot: BookTickerSnapshot) -> BookTickerMetrics:
        """Add a snapshot and calculate metrics"""
        self.snapshot_history.append(snapshot)
        
        # Update spread history
        self.spread_history.append(snapshot.spread_bps)
        
        # Calculate metrics
        metrics = self._calculate_metrics(snapshot)
        self.metrics_history.append(metrics)
        
        # Update stats
        self._update_stats(snapshot)
        
        return metrics
    
    def _calculate_metrics(self, snapshot: BookTickerSnapshot) -> BookTickerMetrics:
        """Calculate metrics from a snapshot"""
        # Basic metrics
        mid_price = snapshot.mid_price
        spread = snapshot.spread
        spread_bps = snapshot.spread_bps
        top_imbalance = snapshot.top_imbalance
        
        # Microprice (imbalance-weighted mid)
        # If more bid quantity, price should be closer to ask (bullish)
        microprice = mid_price + top_imbalance * (spread / 2)
        
        # Spread percentile
        if len(self.spread_history) >= 10:
            spread_percentile = sum(1 for s in self.spread_history if s <= spread_bps) / len(self.spread_history) * 100
        else:
            spread_percentile = 50.0
        
        # Spread signal: tight spread = positive, wide spread = negative
        spread_signal = 0.0
        if self._stats_count >= 10 and self.stats['spread_std'] > 0:
            z_score = (spread_bps - self.stats['spread_mean']) / self.stats['spread_std']
            spread_signal = -np.tanh(z_score)  # Negative z-score (tight) = positive signal
        
        return BookTickerMetrics(
            timestamp=snapshot.timestamp,
            mid_price=mid_price,
            best_bid=snapshot.best_bid_price,
            best_ask=snapshot.best_ask_price,
            spread=spread,
            spread_bps=spread_bps,
            spread_percentile=spread_percentile,
            best_bid_qty=snapshot.best_bid_qty,
            best_ask_qty=snapshot.best_ask_qty,
            top_imbalance=top_imbalance,
            microprice=microprice,
            spread_signal=spread_signal
        )
    
    def _update_stats(self, snapshot: BookTickerSnapshot):
        """Update running statistics"""
        self._stats_count += 1
        n = self._stats_count
        
        # Update spread stats
        spread = snapshot.spread_bps
        old_mean = self.stats['spread_mean']
        new_mean = old_mean + (spread - old_mean) / n
        
        self.stats['spread_m2'] += (spread - old_mean) * (spread - new_mean)
        self.stats['spread_mean'] = new_mean

        if n > 1:
            self.stats['spread_std'] = np.sqrt(max(0, self.stats['spread_m2'] / (n - 1)))
        self.stats['price_mean'] = self.stats['price_mean'] + (snapshot.mid_price - self.stats['price_mean']) / n
    
    def get_current_signal(self) -> Tuple[float, float]:
        """
        Get current ticker-based trading signal.
        
        Returns:
            Tuple of (signal, confidence)
        """
        if len(self.metrics_history) == 0:
            return 0.0, 0.0
        
        recent = self.metrics_history[-1]
        
        # Signal based on top imbalance and spread
        signal = recent.top_imbalance
        
        # Boost signal if spread is tight (more confidence)
        if recent.spread_signal > 0:
            signal *= (1 + recent.spread_signal * 0.3)
        
        # Confidence based on spread tightness and data quantity
        spread_confidence = max(0, 1 - recent.spread_percentile / 100)
        data_confidence = min(1, len(self.metrics_history) / 100)
        confidence = 0.6 * spread_confidence + 0.4 * data_confidence
        
        return np.clip(signal, -1, 1), np.clip(confidence, 0, 1)
    
    def get_microprice(self) -> float:
        """Get current microprice"""
        if len(self.metrics_history) == 0:
            return 0.0
        return self.metrics_history[-1].microprice
    
    def get_spread_stats(self) -> Dict:
        """Get spread statistics"""
        if len(self.metrics_history) == 0:
            return {}
        
        recent = self.metrics_history[-1]
        return {
            'current_spread_bps': recent.spread_bps,
            'mean_spread_bps': self.stats['spread_mean'],
            'std_spread_bps': self.stats['spread_std'],
            'percentile': recent.spread_percentile
        }


def load_book_ticker_from_dataframe(
    df: pd.DataFrame,
    analyzer: Optional[BookTickerAnalyzer] = None
) -> Tuple[BookTickerAnalyzer, List[BookTickerMetrics]]:
    """
    Load book ticker data from a pandas DataFrame.
    
    Expected columns: timestamp (or transaction_time), best_bid_price, best_bid_qty,
                      best_ask_price, best_ask_qty, update_id
    """
    if analyzer is None:
        analyzer = BookTickerAnalyzer()
    
    metrics_list = []
    
    # Determine timestamp column
    ts_col = 'timestamp' if 'timestamp' in df.columns else 'transaction_time'
    
    # Sort by timestamp
    df_sorted = df.sort_values(ts_col)
    
    for _, row in df_sorted.iterrows():
        timestamp = row[ts_col]
        if isinstance(timestamp, (int, float)) and timestamp > 1e12:
            timestamp = timestamp / 1000  # Convert milliseconds to seconds
        elif hasattr(timestamp, 'timestamp'):
            timestamp = timestamp.timestamp()
        
        snapshot = BookTickerSnapshot(
            timestamp=float(timestamp),
            update_id=int(row.get('update_id', 0)),
            best_bid_price=float(row['best_bid_price']),
            best_bid_qty=float(row['best_bid_qty']),
            best_ask_price=float(row['best_ask_price']),
            best_ask_qty=float(row['best_ask_qty'])
        )
        
        metrics = analyzer.add_snapshot(snapshot)
        metrics_list.append(metrics)
    
    return analyzer, metrics_list


# =============================================================================
# Combined Order Book Analyzer (Depth + Ticker)
# =============================================================================

@dataclass
class CombinedOrderBookMetrics:
    """Combined metrics from both bookDepth and bookTicker"""
    timestamp: float
    
    # From bookTicker
    mid_price: float = 0.0
    spread_bps: float = 0.0
    microprice: float = 0.0
    top_imbalance: float = 0.0
    
    # From bookDepth
    depth_imbalance_1pct: float = 0.0
    depth_imbalance_5pct: float = 0.0
    total_bid_depth: float = 0.0
    total_ask_depth: float = 0.0
    liquidity_score: float = 0.0
    
    # Combined signals
    combined_signal: float = 0.0
    combined_confidence: float = 0.0
    
    def to_dict(self) -> Dict:
        return {
            'timestamp': self.timestamp,
            'mid_price': self.mid_price,
            'spread_bps': self.spread_bps,
            'microprice': self.microprice,
            'top_imbalance': self.top_imbalance,
            'depth_imbalance_1pct': self.depth_imbalance_1pct,
            'depth_imbalance_5pct': self.depth_imbalance_5pct,
            'total_bid_depth': self.total_bid_depth,
            'total_ask_depth': self.total_ask_depth,
            'liquidity_score': self.liquidity_score,
            'combined_signal': self.combined_signal,
            'combined_confidence': self.combined_confidence
        }


class CombinedOrderBookAnalyzer:
    """
    Combined analyzer using both bookDepth and bookTicker data.
    
    Provides:
    - Complete order book picture (spread + depth)
    - Combined trading signals
    - Better confidence estimation
    """
    
    def __init__(
        self,
        depth_analyzer: Optional[BookDepthAnalyzer] = None,
        ticker_analyzer: Optional[BookTickerAnalyzer] = None,
        # Signal weights
        ticker_weight: float = 0.4,  # Weight for ticker-based signals
        depth_weight: float = 0.6,   # Weight for depth-based signals
    ):
        """
        Initialize combined analyzer.
        
        Args:
            depth_analyzer: BookDepthAnalyzer instance (or None to create new)
            ticker_analyzer: BookTickerAnalyzer instance (or None to create new)
            ticker_weight: Weight for ticker signals in combined signal
            depth_weight: Weight for depth signals in combined signal
        """
        self.depth_analyzer = depth_analyzer or BookDepthAnalyzer()
        self.ticker_analyzer = ticker_analyzer or BookTickerAnalyzer()
        self.ticker_weight = ticker_weight
        self.depth_weight = depth_weight
        
        self.metrics_history: deque = deque(maxlen=10000)
    
    def reset(self):
        """Reset both analyzers"""
        self.depth_analyzer.reset()
        self.ticker_analyzer.reset()
        self.metrics_history.clear()
    
    def get_combined_signal(self, timestamp: float = None) -> Tuple[float, float]:
        """
        Get combined trading signal from both data sources.
        
        Returns:
            Tuple of (signal, confidence)
        """
        # Get signals from both analyzers
        depth_signal, depth_conf = self.depth_analyzer.get_current_signal()
        ticker_signal, ticker_conf = self.ticker_analyzer.get_current_signal()
        
        # Weight signals
        combined_signal = (
            self.depth_weight * depth_signal +
            self.ticker_weight * ticker_signal
        )
        
        # Combine confidence - boost if signals align
        base_confidence = (
            self.depth_weight * depth_conf +
            self.ticker_weight * ticker_conf
        )
        
        # Signal alignment bonus
        if (depth_signal > 0 and ticker_signal > 0) or (depth_signal < 0 and ticker_signal < 0):
            alignment_bonus = 0.15 * min(abs(depth_signal), abs(ticker_signal))
            base_confidence = min(1.0, base_confidence + alignment_bonus)
        
        return np.clip(combined_signal, -1, 1), np.clip(base_confidence, 0, 1)
    
    def get_combined_metrics(self, timestamp: float = None) -> Optional[CombinedOrderBookMetrics]:
        """
        Get combined metrics at current/specified time.
        """
        depth_metrics = None
        ticker_metrics = None
        
        if len(self.depth_analyzer.metrics_history) > 0:
            depth_metrics = self.depth_analyzer.metrics_history[-1]
        
        if len(self.ticker_analyzer.metrics_history) > 0:
            ticker_metrics = self.ticker_analyzer.metrics_history[-1]
        
        if depth_metrics is None and ticker_metrics is None:
            return None
        
        # Get combined signal
        signal, confidence = self.get_combined_signal(timestamp)
        
        # Use timestamp from most recent data
        ts = timestamp or (ticker_metrics.timestamp if ticker_metrics else depth_metrics.timestamp)
        
        return CombinedOrderBookMetrics(
            timestamp=ts,
            # From ticker
            mid_price=ticker_metrics.mid_price if ticker_metrics else 0.0,
            spread_bps=ticker_metrics.spread_bps if ticker_metrics else 0.0,
            microprice=ticker_metrics.microprice if ticker_metrics else 0.0,
            top_imbalance=ticker_metrics.top_imbalance if ticker_metrics else 0.0,
            # From depth
            depth_imbalance_1pct=depth_metrics.imbalance_1pct if depth_metrics else 0.0,
            depth_imbalance_5pct=depth_metrics.imbalance_5pct if depth_metrics else 0.0,
            total_bid_depth=depth_metrics.total_bid_depth if depth_metrics else 0.0,
            total_ask_depth=depth_metrics.total_ask_depth if depth_metrics else 0.0,
            liquidity_score=depth_metrics.overall_liquidity_score if depth_metrics else 0.0,
            # Combined
            combined_signal=signal,
            combined_confidence=confidence
        )
    
    def get_execution_recommendation(self, trade_size: float, side: str) -> Dict:
        """
        Get execution recommendation for a trade.
        
        Args:
            trade_size: Size of trade
            side: 'buy' or 'sell'
            
        Returns:
            Dict with execution recommendation
        """
        # Get current spread
        spread_stats = self.ticker_analyzer.get_spread_stats()
        spread_bps = spread_stats.get('current_spread_bps', 0)
        spread_percentile = spread_stats.get('percentile', 50)
        
        # Get liquidity
        liquidity = self.depth_analyzer.get_liquidity_for_size(trade_size, side)
        
        # Determine if spread is favorable
        spread_favorable = spread_percentile < 40  # Below 40th percentile
        
        # Determine if liquidity is sufficient
        liquidity_sufficient = liquidity.get('sufficient_liquidity', False)
        
        # Recommendation
        if spread_favorable and liquidity_sufficient:
            recommendation = 'EXECUTE'
            reason = 'Favorable spread and sufficient liquidity'
        elif not spread_favorable and liquidity_sufficient:
            recommendation = 'WAIT_FOR_SPREAD'
            reason = f'Spread at {spread_percentile:.0f}th percentile - wait for tighter'
        elif spread_favorable and not liquidity_sufficient:
            recommendation = 'REDUCE_SIZE'
            reason = 'Good spread but insufficient liquidity'
        else:
            recommendation = 'WAIT'
            reason = 'Wide spread and low liquidity'
        
        return {
            'recommendation': recommendation,
            'reason': reason,
            'spread_bps': spread_bps,
            'spread_percentile': spread_percentile,
            'estimated_slippage_pct': liquidity.get('estimated_slippage_pct', 0),
            'sufficient_liquidity': liquidity_sufficient
        }


def load_combined_orderbook_data(
    depth_df: pd.DataFrame = None,
    ticker_df: pd.DataFrame = None
) -> CombinedOrderBookAnalyzer:
    """
    Load both bookDepth and bookTicker data into a combined analyzer.
    
    Args:
        depth_df: DataFrame with bookDepth data
        ticker_df: DataFrame with bookTicker data
        
    Returns:
        CombinedOrderBookAnalyzer with loaded data
    """
    depth_analyzer = None
    ticker_analyzer = None
    
    if depth_df is not None and len(depth_df) > 0:
        depth_analyzer, _ = load_book_depth_from_dataframe(depth_df)
    
    if ticker_df is not None and len(ticker_df) > 0:
        ticker_analyzer, _ = load_book_ticker_from_dataframe(ticker_df)
    
    return CombinedOrderBookAnalyzer(
        depth_analyzer=depth_analyzer,
        ticker_analyzer=ticker_analyzer
    )
