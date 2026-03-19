"""
Order Book Dynamics Analyzer

Calculates historical statistics on order book level consumption and price movements
to determine realistic TP/SL levels based on actual market behavior.

Key metrics:
- Average levels filled per time window
- Price change per level consumed
- Level fill velocity
- Directional price movement distribution
"""

import numpy as np
import logging
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from collections import deque
from enum import Enum


logger = logging.getLogger(__name__)


@dataclass
class OrderBookSnapshot:
    """Single order book snapshot"""
    timestamp: float
    bid_prices: np.ndarray  # Array of bid prices [level0, level1, ...]
    bid_volumes: np.ndarray  # Array of bid volumes
    ask_prices: np.ndarray  # Array of ask prices
    ask_volumes: np.ndarray  # Array of ask volumes
    mid_price: float = 0.0
    spread_pct: float = 0.0
    
    def __post_init__(self):
        if len(self.bid_prices) > 0 and len(self.ask_prices) > 0:
            best_bid = self.bid_prices[0]
            best_ask = self.ask_prices[0]
            self.mid_price = (best_bid + best_ask) / 2 if best_bid > 0 and best_ask > 0 else 0
            self.spread_pct = (best_ask - best_bid) / self.mid_price if self.mid_price > 0 else 0


@dataclass
class Trade:
    """Single trade record"""
    timestamp: float
    price: float
    quantity: float
    side: str  # 'buy' or 'sell'


@dataclass
class LevelFillEvent:
    """Event when a price level gets filled/consumed"""
    timestamp: float
    side: str  # 'bid' or 'ask' (which side was consumed)
    level_index: int  # 0 = best bid/ask, 1 = second level, etc.
    price_at_level: float
    starting_price: float  # Price at start of measurement window
    price_change_pct: float  # % change from starting price
    time_to_fill_seconds: float  # Time since window start


@dataclass
class OrderBookStats:
    """Aggregated order book dynamics statistics"""
    # Level fill statistics
    avg_levels_filled_per_minute: float = 0.0
    max_levels_filled_per_minute: int = 0
    
    # Price movement statistics
    avg_price_change_per_level_pct: float = 0.0
    avg_price_change_per_minute_pct: float = 0.0
    price_change_std_pct: float = 0.0
    
    # Time statistics
    avg_time_per_level_seconds: float = 0.0
    
    # Depth statistics
    avg_spread_pct: float = 0.0
    avg_bid_depth_pct: float = 0.0  # Total bid depth as % of mid price
    avg_ask_depth_pct: float = 0.0  # Total ask depth as % of mid price
    
    # Directional statistics
    upward_move_probability: float = 0.5  # P(price goes up)
    avg_upward_move_pct: float = 0.0
    avg_downward_move_pct: float = 0.0
    
    # Sample counts
    num_observations: int = 0
    time_window_seconds: float = 60.0


class OrderBookDynamics:
    """
    Analyzes historical order book and trade data to calculate
    realistic TP/SL levels based on actual market behavior.
    
    Key functionality:
    1. Track order book snapshots over time
    2. Match trades to order book levels to detect level fills
    3. Calculate statistics on price movements per level consumed
    4. Provide dynamic TP/SL recommendations based on current market state
    """
    
    def __init__(
        self,
        lookback_seconds: float = 300.0,  # 5 minutes lookback for stats
        num_levels: int = 20,  # Number of order book levels to track
        min_observations: int = 10,  # Minimum observations for reliable stats
        time_window_seconds: float = 60.0,  # Time window for "per minute" stats
        # Market regime detection thresholds
        trending_velocity_threshold: float = 0.7,  # |velocity| > this = trending
        ranging_velocity_threshold: float = 0.3,   # |velocity| < this = ranging
        trending_volatility_threshold: float = 0.001,  # std > 0.1% for trending
        ranging_volatility_threshold: float = 0.0005,  # std < 0.05% for ranging
        # R:R ratios by market regime (all default to 1.5 - best performing config)
        # These can be fine-tuned with more historical data in the future
        trending_rr_ratio: float = 1.5,   # Default 1.5, can increase for trending markets
        normal_rr_ratio: float = 1.5,     # Default - matches best performing config
        ranging_rr_ratio: float = 1.5,    # Default 1.5, can decrease for choppy markets
    ):
        self.lookback_seconds = lookback_seconds
        self.num_levels = num_levels
        self.min_observations = min_observations
        self.time_window_seconds = time_window_seconds
        
        # Market regime detection thresholds
        self.trending_velocity_threshold = trending_velocity_threshold
        self.ranging_velocity_threshold = ranging_velocity_threshold
        self.trending_volatility_threshold = trending_volatility_threshold
        self.ranging_volatility_threshold = ranging_volatility_threshold
        
        # R:R ratios by market regime
        self.trending_rr_ratio = trending_rr_ratio
        self.normal_rr_ratio = normal_rr_ratio
        self.ranging_rr_ratio = ranging_rr_ratio
        
        # Historical data storage
        self.orderbook_history: deque = deque(maxlen=10000)  # Order book snapshots
        self.trade_history: deque = deque(maxlen=50000)  # Trade records
        self.level_fill_events: deque = deque(maxlen=5000)  # Level fill events
        
        # Tracking state
        self.current_window_start: float = 0.0
        self.window_start_snapshot: Optional[OrderBookSnapshot] = None
        self.levels_touched_in_window: Dict[str, set] = {'bid': set(), 'ask': set()}
        
        # Cached statistics
        self._cached_stats: Optional[OrderBookStats] = None
        self._cache_timestamp: float = 0.0
        self._cache_valid_seconds: float = 10.0  # Re-calculate stats every 10 seconds
        
    def add_orderbook_snapshot(
        self,
        timestamp: float,
        bid_prices: List[float],
        bid_volumes: List[float],
        ask_prices: List[float],
        ask_volumes: List[float]
    ):
        """
        Add a new order book snapshot.
        
        Args:
            timestamp: Unix timestamp
            bid_prices: List of bid prices [best_bid, level1, level2, ...]
            bid_volumes: List of bid volumes
            ask_prices: List of ask prices [best_ask, level1, level2, ...]
            ask_volumes: List of ask volumes
        """
        snapshot = OrderBookSnapshot(
            timestamp=timestamp,
            bid_prices=np.array(bid_prices[:self.num_levels], dtype=np.float64),
            bid_volumes=np.array(bid_volumes[:self.num_levels], dtype=np.float64),
            ask_prices=np.array(ask_prices[:self.num_levels], dtype=np.float64),
            ask_volumes=np.array(ask_volumes[:self.num_levels], dtype=np.float64)
        )
        
        self.orderbook_history.append(snapshot)
        
        # Initialize window tracking
        if self.window_start_snapshot is None:
            self._start_new_window(snapshot)
        elif timestamp - self.current_window_start >= self.time_window_seconds:
            # Window complete, record stats and start new window
            self._finalize_window(snapshot)
            self._start_new_window(snapshot)
    
    def add_trade(self, timestamp: float, price: float, quantity: float, side: str):
        """
        Add a trade and check if it consumed any order book levels.
        
        Args:
            timestamp: Unix timestamp
            price: Trade price
            quantity: Trade quantity
            side: 'buy' or 'sell'
        """
        trade = Trade(timestamp=timestamp, price=price, quantity=quantity, side=side)
        self.trade_history.append(trade)
        
        # Check if trade consumed any levels
        if self.window_start_snapshot is not None:
            self._check_level_consumption(trade)
    
    def _start_new_window(self, snapshot: OrderBookSnapshot):
        """Start a new measurement window"""
        self.current_window_start = snapshot.timestamp
        self.window_start_snapshot = snapshot
        self.levels_touched_in_window = {'bid': set(), 'ask': set()}
    
    def _check_level_consumption(self, trade: Trade):
        """Check if a trade consumed any order book levels"""
        if self.window_start_snapshot is None:
            return
        
        start_snapshot = self.window_start_snapshot
        
        # For buy trades, check if any ask levels were consumed
        if trade.side == 'buy':
            for i, ask_price in enumerate(start_snapshot.ask_prices):
                if ask_price > 0 and trade.price >= ask_price:
                    if i not in self.levels_touched_in_window['ask']:
                        self.levels_touched_in_window['ask'].add(i)
                        
                        # Record level fill event
                        price_change = (trade.price - start_snapshot.mid_price) / start_snapshot.mid_price
                        event = LevelFillEvent(
                            timestamp=trade.timestamp,
                            side='ask',
                            level_index=i,
                            price_at_level=ask_price,
                            starting_price=start_snapshot.mid_price,
                            price_change_pct=price_change,
                            time_to_fill_seconds=trade.timestamp - self.current_window_start
                        )
                        self.level_fill_events.append(event)
        
        # For sell trades, check if any bid levels were consumed
        else:  # sell
            for i, bid_price in enumerate(start_snapshot.bid_prices):
                if bid_price > 0 and trade.price <= bid_price:
                    if i not in self.levels_touched_in_window['bid']:
                        self.levels_touched_in_window['bid'].add(i)
                        
                        # Record level fill event
                        price_change = (start_snapshot.mid_price - trade.price) / start_snapshot.mid_price
                        event = LevelFillEvent(
                            timestamp=trade.timestamp,
                            side='bid',
                            level_index=i,
                            price_at_level=bid_price,
                            starting_price=start_snapshot.mid_price,
                            price_change_pct=-price_change,  # Negative for downward move
                            time_to_fill_seconds=trade.timestamp - self.current_window_start
                        )
                        self.level_fill_events.append(event)
    
    def _finalize_window(self, current_snapshot: OrderBookSnapshot):
        """Finalize the current window and record aggregate stats"""
        # Window stats are recorded via level_fill_events
        pass
    
    def get_stats(self, current_timestamp: float = None) -> OrderBookStats:
        """
        Calculate and return order book dynamics statistics.
        
        Args:
            current_timestamp: Current time for lookback calculation
        
        Returns:
            OrderBookStats with aggregated metrics
        """
        # Check cache validity
        if (self._cached_stats is not None and 
            current_timestamp is not None and
            current_timestamp - self._cache_timestamp < self._cache_valid_seconds):
            return self._cached_stats
        
        stats = OrderBookStats(time_window_seconds=self.time_window_seconds)
        
        if len(self.level_fill_events) < self.min_observations:
            # Not enough data, return defaults
            stats.num_observations = len(self.level_fill_events)
            return stats
        
        # Filter to lookback window
        if current_timestamp is not None:
            cutoff = current_timestamp - self.lookback_seconds
            events = [e for e in self.level_fill_events if e.timestamp >= cutoff]
        else:
            events = list(self.level_fill_events)
        
        if len(events) < self.min_observations:
            stats.num_observations = len(events)
            return stats
        
        # Calculate level fill statistics
        level_indices = [e.level_index for e in events]
        max_level_per_window = max(level_indices) + 1 if level_indices else 0
        
        # Group events by time windows to calculate per-minute stats
        window_groups = {}
        for e in events:
            window_key = int(e.timestamp / self.time_window_seconds)
            if window_key not in window_groups:
                window_groups[window_key] = []
            window_groups[window_key].append(e)
        
        levels_per_window = [max(e.level_index for e in group) + 1 for group in window_groups.values()]
        stats.avg_levels_filled_per_minute = np.mean(levels_per_window) if levels_per_window else 0.0
        stats.max_levels_filled_per_minute = max(levels_per_window) if levels_per_window else 0
        
        # Calculate price movement statistics
        price_changes = [abs(e.price_change_pct) for e in events]
        stats.avg_price_change_per_level_pct = np.mean(price_changes) if price_changes else 0.0
        stats.price_change_std_pct = np.std(price_changes) if len(price_changes) > 1 else 0.0
        
        # Calculate price change per minute (from window groups)
        window_price_changes = []
        for group in window_groups.values():
            if group:
                max_change = max(abs(e.price_change_pct) for e in group)
                window_price_changes.append(max_change)
        stats.avg_price_change_per_minute_pct = np.mean(window_price_changes) if window_price_changes else 0.0
        
        # Calculate time statistics
        fill_times = [e.time_to_fill_seconds for e in events if e.level_index > 0]
        if fill_times:
            stats.avg_time_per_level_seconds = np.mean(fill_times)
        
        # Calculate depth statistics from recent order books
        if len(self.orderbook_history) > 0:
            recent_spreads = []
            recent_bid_depths = []
            recent_ask_depths = []
            
            for ob in list(self.orderbook_history)[-100:]:  # Last 100 snapshots
                if ob.spread_pct > 0:
                    recent_spreads.append(ob.spread_pct)
                
                if ob.mid_price > 0:
                    # Calculate total depth as % of mid price
                    bid_depth = np.sum(ob.bid_prices * ob.bid_volumes) / (ob.mid_price * (np.sum(ob.bid_volumes) + 0.001))
                    ask_depth = np.sum(ob.ask_prices * ob.ask_volumes) / (ob.mid_price * (np.sum(ob.ask_volumes) + 0.001))
                    recent_bid_depths.append(abs(1 - bid_depth))
                    recent_ask_depths.append(abs(ask_depth - 1))
            
            stats.avg_spread_pct = np.mean(recent_spreads) if recent_spreads else 0.0
            stats.avg_bid_depth_pct = np.mean(recent_bid_depths) if recent_bid_depths else 0.0
            stats.avg_ask_depth_pct = np.mean(recent_ask_depths) if recent_ask_depths else 0.0
        
        # Calculate directional statistics
        upward_moves = [e.price_change_pct for e in events if e.price_change_pct > 0]
        downward_moves = [abs(e.price_change_pct) for e in events if e.price_change_pct < 0]
        
        total_moves = len(upward_moves) + len(downward_moves)
        stats.upward_move_probability = len(upward_moves) / total_moves if total_moves > 0 else 0.5
        stats.avg_upward_move_pct = np.mean(upward_moves) if upward_moves else 0.0
        stats.avg_downward_move_pct = np.mean(downward_moves) if downward_moves else 0.0
        
        stats.num_observations = len(events)
        
        # Cache the result
        self._cached_stats = stats
        self._cache_timestamp = current_timestamp if current_timestamp else 0.0
        
        return stats
    
    def calculate_dynamic_rr_ratio(
        self,
        current_timestamp: float,
        velocity_lookback_seconds: float = 60.0
    ) -> Dict:
        """
        Calculate dynamic R:R ratio based on market regime detection.
        
        Market Regime Detection (Velocity-based):
        - TRENDING: |velocity_direction| > trending_velocity_threshold (default 0.7)
                    Strong directional order flow indicates clear trend
        - RANGING:  |velocity_direction| < ranging_velocity_threshold (default 0.3)
                    Balanced order flow indicates choppy/mean-reverting market
        - NORMAL:   Everything else (0.3 <= |velocity| <= 0.7)
                    Moderate directional bias
        
        Args:
            current_timestamp: Current time for calculations
            velocity_lookback_seconds: Lookback window for velocity calculation
            
        Returns:
            Dict with:
                - rr_ratio: The calculated R:R ratio (1.5, 2.0, or 3.0)
                - market_regime: 'trending', 'ranging', or 'normal'
                - velocity_direction: The raw velocity direction value
                - abs_velocity: The absolute velocity value
        """
        # Get velocity direction
        velocity_data = self.get_velocity_direction(current_timestamp, velocity_lookback_seconds)
        velocity_direction = velocity_data['direction']
        abs_velocity = abs(velocity_direction)
        
        # Get stats for additional context (optional, not used in regime detection)
        stats = self.get_stats(current_timestamp)
        price_std_pct = stats.price_change_std_pct
        
        # Determine market regime based on velocity only
        # This is more reliable since velocity is always calculated from order book consumption
        if abs_velocity > self.trending_velocity_threshold:
            # Strong directional order flow = trending market
            # Use higher R:R to let winners run
            market_regime = 'trending'
            rr_ratio = self.trending_rr_ratio
        elif abs_velocity < self.ranging_velocity_threshold:
            # Balanced order flow = ranging/choppy market
            # Use lower R:R to take quick profits before reversal
            market_regime = 'ranging'
            rr_ratio = self.ranging_rr_ratio
        else:
            # Moderate directional bias = normal market
            # Use standard R:R
            market_regime = 'normal'
            rr_ratio = self.normal_rr_ratio
        
        return {
            'rr_ratio': rr_ratio,
            'market_regime': market_regime,
            'velocity_direction': velocity_direction,
            'abs_velocity': abs_velocity,
            'price_std_pct': price_std_pct,
            'trending_threshold': self.trending_velocity_threshold,
            'ranging_threshold': self.ranging_velocity_threshold
        }
    
    def calculate_dynamic_tp_sl(
        self,
        current_timestamp: float,
        maker_fee_rate: float = 0.0,
        taker_fee_rate: float = 0.001,
        min_edge_pct: float = 0.0005,
        target_rr_ratio: Optional[float] = None,  # Now optional - will use dynamic if None
        trailing_stop_ratio: float = 0.5,
        confidence_factor: float = 0.8,  # Use 80% of historical movement as target
        # Bounds
        min_stop_loss_pct: float = 0.0005,
        max_stop_loss_pct: float = 0.01,
        min_take_profit_pct: float = 0.001,
        max_take_profit_pct: float = 0.02
    ) -> Dict:
        """
        Calculate dynamic TP/SL based on historical order book dynamics.
        
        Logic:
        1. Get historical price movement per level filled
        2. Get average levels filled per minute
        3. Calculate expected price movement = levels × price_per_level × confidence
        4. Set TP = expected movement (what market historically achieves)
        5. Set SL based on R:R ratio and cost structure
        
        Args:
            current_timestamp: Current time
            maker_fee_rate: Fee for limit orders (entry, TP exit, SL exit)
            taker_fee_rate: Fee for market orders (kept for reference, not used)
            min_edge_pct: Minimum profit edge above costs
            target_rr_ratio: Target reward:risk ratio (if None, uses dynamic regime-based ratio)
            trailing_stop_ratio: Trailing stop as fraction of TP
            confidence_factor: Use X% of historical movement (conservative)
            *_pct: Bounds for TP/SL values
        
        Returns:
            Dict with TP/SL percentages and metadata
        """
        stats = self.get_stats(current_timestamp)
        
        # Calculate dynamic R:R ratio based on market regime
        rr_data = self.calculate_dynamic_rr_ratio(current_timestamp)
        
        # Use dynamic R:R if not explicitly provided
        if target_rr_ratio is None:
            target_rr_ratio = rr_data['rr_ratio']
        
        result = {
            'take_profit_pct': 0.005,  # Default 0.50%
            'stop_loss_pct': 0.002,    # Default 0.20%
            'trailing_stop_pct': 0.0025,  # Default 0.25%
            'is_dynamic': False,
            'confidence': 'low',
            'market_regime': rr_data['market_regime'],
            'dynamic_rr_ratio': rr_data['rr_ratio'],
            'stats': {}
        }
        
        # Check if we have enough data for reliable calculation
        if stats.num_observations < self.min_observations:
            logger.debug(f"Insufficient data for dynamic TP/SL: {stats.num_observations} observations")
            return result
        
        # Calculate expected price movement based on historical data
        # Take Profit = avg_levels_filled × avg_price_per_level × confidence_factor
        expected_move_pct = (
            stats.avg_levels_filled_per_minute * 
            stats.avg_price_change_per_level_pct * 
            confidence_factor
        )
        
        # Alternative: Use direct per-minute price change
        direct_move_pct = stats.avg_price_change_per_minute_pct * confidence_factor
        
        # Use the more conservative of the two
        target_move_pct = min(expected_move_pct, direct_move_pct) if expected_move_pct > 0 else direct_move_pct
        
        # Ensure target covers costs
        # Winning trade costs: entry (maker) + exit (maker for TP)
        win_costs = maker_fee_rate + maker_fee_rate + stats.avg_spread_pct + min_edge_pct
        
        # Losing trade costs: entry (maker) + exit (taker for SL)
        loss_costs = maker_fee_rate + taker_fee_rate + stats.avg_spread_pct
        
        # Take Profit must exceed win costs
        take_profit_pct = max(target_move_pct, win_costs * 1.5)
        take_profit_pct = max(min_take_profit_pct, min(max_take_profit_pct, take_profit_pct))
        
        # Stop Loss based on R:R ratio
        # We want: TP / SL >= target_rr_ratio
        # So: SL <= TP / target_rr_ratio
        stop_loss_pct = take_profit_pct / target_rr_ratio
        
        # But SL must at least cover adverse price movement scenarios
        # Use the price std as a measure of adverse movement risk
        min_sl_from_volatility = stats.price_change_std_pct * 1.5
        stop_loss_pct = max(stop_loss_pct, min_sl_from_volatility, loss_costs)
        stop_loss_pct = max(min_stop_loss_pct, min(max_stop_loss_pct, stop_loss_pct))
        
        # Recalculate TP to maintain R:R if SL was adjusted up
        if stop_loss_pct * target_rr_ratio > take_profit_pct:
            take_profit_pct = stop_loss_pct * target_rr_ratio
            take_profit_pct = min(max_take_profit_pct, take_profit_pct)
        
        # Trailing stop = fraction of take profit
        trailing_stop_pct = take_profit_pct * trailing_stop_ratio
        trailing_stop_pct = max(min_stop_loss_pct, trailing_stop_pct)
        
        # Determine confidence level
        if stats.num_observations >= 100:
            confidence = 'high'
        elif stats.num_observations >= 50:
            confidence = 'medium'
        else:
            confidence = 'low'
        
        result.update({
            'take_profit_pct': take_profit_pct,
            'stop_loss_pct': stop_loss_pct,
            'trailing_stop_pct': trailing_stop_pct,
            'is_dynamic': True,
            'confidence': confidence,
            'market_regime': rr_data['market_regime'],
            'dynamic_rr_ratio': rr_data['rr_ratio'],
            'stats': {
                'avg_levels_per_min': stats.avg_levels_filled_per_minute,
                'avg_price_per_level_pct': stats.avg_price_change_per_level_pct,
                'avg_price_per_min_pct': stats.avg_price_change_per_minute_pct,
                'spread_pct': stats.avg_spread_pct,
                'price_std_pct': stats.price_change_std_pct,
                'num_observations': stats.num_observations,
                'expected_move_pct': target_move_pct,
                'win_costs_pct': win_costs,
                'loss_costs_pct': loss_costs,
                'actual_rr_ratio': take_profit_pct / stop_loss_pct if stop_loss_pct > 0 else 0,
                'velocity_direction': rr_data['velocity_direction'],
                'abs_velocity': rr_data['abs_velocity']
            }
        })
        
        logger.debug(f"Dynamic TP/SL: TP={take_profit_pct:.4%}, SL={stop_loss_pct:.4%}, "
                    f"Trail={trailing_stop_pct:.4%}, Conf={confidence}")
        
        return result
    
    def reset(self):
        """Reset all historical data"""
        self.orderbook_history.clear()
        self.trade_history.clear()
        self.level_fill_events.clear()
        self.current_window_start = 0.0
        self.window_start_snapshot = None
        self.levels_touched_in_window = {'bid': set(), 'ask': set()}
        self._cached_stats = None
        self._cache_timestamp = 0.0
    
    def get_summary(self) -> Dict:
        """Get a summary of current state"""
        stats = self.get_stats()
        return {
            'orderbook_snapshots': len(self.orderbook_history),
            'trades': len(self.trade_history),
            'level_fill_events': len(self.level_fill_events),
            'stats': {
                'avg_levels_per_min': stats.avg_levels_filled_per_minute,
                'avg_price_per_level_pct': f"{stats.avg_price_change_per_level_pct:.4%}",
                'avg_spread_pct': f"{stats.avg_spread_pct:.4%}",
                'observations': stats.num_observations
            }
        }

    def get_velocity_direction(
        self, 
        current_timestamp: float, 
        lookback_seconds: float = 60.0
    ) -> Dict:
        """
        Calculate directional velocity based on which side of order book is being consumed.
        
        This measures the FLOW of orders - which side is being eaten through faster.
        - Ask levels consumed = buying pressure (buyers lifting offers) = BULLISH
        - Bid levels consumed = selling pressure (sellers hitting bids) = BEARISH
        
        Args:
            current_timestamp: Current time for lookback calculation
            lookback_seconds: Time window to analyze (default 60 seconds)
        
        Returns:
            Dict with:
                - direction: Float in range [-1, +1]
                    +1 = Only ask levels consumed (strong buying, bullish)
                    -1 = Only bid levels consumed (strong selling, bearish)
                     0 = Equal consumption on both sides
                - ask_consumed: Number of ask levels consumed (buying pressure)
                - bid_consumed: Number of bid levels consumed (selling pressure)
                - total_consumed: Total levels consumed
                - velocity: Total levels consumed per minute (market activity)
        """
        cutoff = current_timestamp - lookback_seconds
        recent_events = [e for e in self.level_fill_events if e.timestamp >= cutoff]
        
        if not recent_events:
            return {
                'direction': 0.0,
                'ask_consumed': 0,
                'bid_consumed': 0,
                'total_consumed': 0,
                'velocity': 0.0
            }
        
        # Count consumed levels by side
        ask_consumed = sum(1 for e in recent_events if e.side == 'ask')  # Buying pressure
        bid_consumed = sum(1 for e in recent_events if e.side == 'bid')  # Selling pressure
        
        total_consumed = ask_consumed + bid_consumed
        
        if total_consumed == 0:
            return {
                'direction': 0.0,
                'ask_consumed': 0,
                'bid_consumed': 0,
                'total_consumed': 0,
                'velocity': 0.0
            }
        
        # velocity_direction: positive = bullish (ask consumed), negative = bearish (bid consumed)
        direction = (ask_consumed - bid_consumed) / total_consumed
        
        # Calculate velocity (levels per minute)
        velocity = total_consumed / (lookback_seconds / 60.0)
        
        return {
            'direction': direction,
            'ask_consumed': ask_consumed,
            'bid_consumed': bid_consumed,
            'total_consumed': total_consumed,
            'velocity': velocity
        }
