"""
Example Trading Strategies

This module contains example trading strategies demonstrating
how to use the backtesting framework.
"""

import numpy as np
import logging
from typing import Dict, List, Optional

from .backtest_engine import TradingStrategy, Position, PositionSide
from ..signals.orderbook_analysis import OrderBookAnalyzer, ImbalanceDirection
from .market_analysis import MarketAnalyzer, MarketRegime


logger = logging.getLogger(__name__)


class VolumeImbalanceStrategy(TradingStrategy):
    """
    Strategy based on volume imbalance detection.
    
    Enters long when buy volume significantly exceeds sell volume,
    and short when sell volume dominates.
    """
    
    def __init__(
        self,
        imbalance_threshold: float = 0.3,
        lookback_periods: int = 20,
        take_profit_pct: float = 0.005,
        stop_loss_pct: float = 0.003
    ):
        """
        Initialize strategy.
        
        Args:
            imbalance_threshold: Minimum imbalance for signal
            lookback_periods: Periods for imbalance calculation
            take_profit_pct: Take profit percentage
            stop_loss_pct: Stop loss percentage
        """
        self.imbalance_threshold = imbalance_threshold
        self.lookback_periods = lookback_periods
        self.take_profit_pct = take_profit_pct
        self.stop_loss_pct = stop_loss_pct
        
        # State tracking
        self.buy_volumes: List[float] = []
        self.sell_volumes: List[float] = []
        self.entry_price: Optional[float] = None
        self.position_side: Optional[str] = None
    
    def on_trade(
        self,
        timestamp: float,
        price: float,
        quantity: float,
        side: str,
        position: Optional[Position]
    ) -> Optional[Dict]:
        """Process trade and generate signals."""
        
        # Track volumes
        if side == 'buy':
            self.buy_volumes.append(quantity)
        else:
            self.sell_volumes.append(quantity)
        
        # Keep only recent periods
        if len(self.buy_volumes) > self.lookback_periods:
            self.buy_volumes.pop(0)
        if len(self.sell_volumes) > self.lookback_periods:
            self.sell_volumes.pop(0)
        
        # Need enough data
        if len(self.buy_volumes) < self.lookback_periods:
            return None
        
        # Calculate imbalance
        total_buy = sum(self.buy_volumes)
        total_sell = sum(self.sell_volumes)
        total = total_buy + total_sell
        
        if total == 0:
            return None
        
        imbalance = (total_buy - total_sell) / total
        
        # Check for exit first
        if position is not None:
            pnl_pct = (price - position.entry_price) / position.entry_price
            
            if position.side == PositionSide.LONG:
                if pnl_pct >= self.take_profit_pct or pnl_pct <= -self.stop_loss_pct:
                    return {
                        'action': 'close',
                        'reason': 'take_profit' if pnl_pct > 0 else 'stop_loss'
                    }
            else:  # short
                pnl_pct = -pnl_pct
                if pnl_pct >= self.take_profit_pct or pnl_pct <= -self.stop_loss_pct:
                    return {
                        'action': 'close',
                        'reason': 'take_profit' if pnl_pct > 0 else 'stop_loss'
                    }
        
        # Generate entry signals
        if position is None:
            if imbalance > self.imbalance_threshold:
                return {
                    'action': 'open',
                    'side': 'long',
                    'size': 1.0,
                    'reason': f'buy_imbalance_{imbalance:.2f}'
                }
            elif imbalance < -self.imbalance_threshold:
                return {
                    'action': 'open',
                    'side': 'short',
                    'size': 1.0,
                    'reason': f'sell_imbalance_{imbalance:.2f}'
                }
        
        return None


class VolumeSurgeStrategy(TradingStrategy):
    """
    Strategy that trades on volume surges.
    
    Identifies unusually high volume and trades in the direction
    of the price movement during the surge.
    """
    
    def __init__(
        self,
        surge_threshold: float = 3.0,
        lookback_periods: int = 50,
        hold_periods: int = 10
    ):
        """
        Initialize strategy.
        
        Args:
            surge_threshold: Volume surge threshold (std devs)
            lookback_periods: Periods for baseline calculation
            hold_periods: Number of periods to hold position
        """
        self.surge_threshold = surge_threshold
        self.lookback_periods = lookback_periods
        self.hold_periods = hold_periods
        
        self.volumes: List[float] = []
        self.prices: List[float] = []
        self.hold_counter: int = 0
    
    def on_trade(
        self,
        timestamp: float,
        price: float,
        quantity: float,
        side: str,
        position: Optional[Position]
    ) -> Optional[Dict]:
        """Process trade and generate signals."""
        
        self.volumes.append(quantity)
        self.prices.append(price)
        
        # Keep recent data
        if len(self.volumes) > self.lookback_periods:
            self.volumes.pop(0)
            self.prices.pop(0)
        
        # Need enough data
        if len(self.volumes) < self.lookback_periods:
            return None
        
        # Check exit by hold period
        if position is not None:
            self.hold_counter += 1
            if self.hold_counter >= self.hold_periods:
                self.hold_counter = 0
                return {'action': 'close', 'reason': 'hold_period_expired'}
        
        # Detect volume surge
        mean_vol = np.mean(self.volumes[:-1])
        std_vol = np.std(self.volumes[:-1])
        current_vol = self.volumes[-1]
        
        if std_vol > 0:
            z_score = (current_vol - mean_vol) / std_vol
        else:
            z_score = 0
        
        if z_score > self.surge_threshold and position is None:
            # Determine direction from price
            price_change = price - self.prices[-2] if len(self.prices) > 1 else 0
            
            if price_change > 0:
                return {
                    'action': 'open',
                    'side': 'long',
                    'size': 1.0,
                    'reason': f'volume_surge_up_{z_score:.1f}'
                }
            else:
                return {
                    'action': 'open',
                    'side': 'short',
                    'size': 1.0,
                    'reason': f'volume_surge_down_{z_score:.1f}'
                }
        
        return None


class MeanReversionStrategy(TradingStrategy):
    """
    Mean reversion strategy based on price deviations.
    
    Enters positions when price deviates significantly from
    moving average, betting on reversion to mean.
    """
    
    def __init__(
        self,
        window: int = 20,
        entry_zscore: float = 2.0,
        exit_zscore: float = 0.5
    ):
        """
        Initialize strategy.
        
        Args:
            window: Moving average window
            entry_zscore: Z-score for entry
            exit_zscore: Z-score for exit
        """
        self.window = window
        self.entry_zscore = entry_zscore
        self.exit_zscore = exit_zscore
        
        self.prices: List[float] = []
    
    def on_trade(
        self,
        timestamp: float,
        price: float,
        quantity: float,
        side: str,
        position: Optional[Position]
    ) -> Optional[Dict]:
        """Process trade and generate signals."""
        
        self.prices.append(price)
        
        if len(self.prices) > self.window * 2:
            self.prices.pop(0)
        
        if len(self.prices) < self.window:
            return None
        
        # Calculate z-score
        mean_price = np.mean(self.prices[-self.window:])
        std_price = np.std(self.prices[-self.window:])
        
        if std_price > 0:
            z_score = (price - mean_price) / std_price
        else:
            return None
        
        # Exit logic
        if position is not None:
            if position.side == PositionSide.LONG and z_score >= -self.exit_zscore:
                return {'action': 'close', 'reason': 'mean_reversion_exit'}
            elif position.side == PositionSide.SHORT and z_score <= self.exit_zscore:
                return {'action': 'close', 'reason': 'mean_reversion_exit'}
        
        # Entry logic
        if position is None:
            if z_score > self.entry_zscore:
                # Price too high, short
                return {
                    'action': 'open',
                    'side': 'short',
                    'size': 1.0,
                    'reason': f'overbought_{z_score:.2f}'
                }
            elif z_score < -self.entry_zscore:
                # Price too low, long
                return {
                    'action': 'open',
                    'side': 'long',
                    'size': 1.0,
                    'reason': f'oversold_{z_score:.2f}'
                }
        
        return None


class MomentumStrategy(TradingStrategy):
    """
    Momentum strategy that follows trends.
    
    Enters in direction of recent price movement when
    momentum is strong.
    """
    
    def __init__(
        self,
        fast_period: int = 10,
        slow_period: int = 30,
        momentum_threshold: float = 0.005,
        trailing_stop_pct: float = 0.01
    ):
        """
        Initialize strategy.
        
        Args:
            fast_period: Fast moving average period
            slow_period: Slow moving average period
            momentum_threshold: Minimum momentum for entry
            trailing_stop_pct: Trailing stop percentage
        """
        self.fast_period = fast_period
        self.slow_period = slow_period
        self.momentum_threshold = momentum_threshold
        self.trailing_stop_pct = trailing_stop_pct
        
        self.prices: List[float] = []
        self.highest_since_entry: float = 0
        self.lowest_since_entry: float = float('inf')
    
    def on_trade(
        self,
        timestamp: float,
        price: float,
        quantity: float,
        side: str,
        position: Optional[Position]
    ) -> Optional[Dict]:
        """Process trade and generate signals."""
        
        self.prices.append(price)
        
        if len(self.prices) > self.slow_period * 2:
            self.prices.pop(0)
        
        if len(self.prices) < self.slow_period:
            return None
        
        # Calculate moving averages
        fast_ma = np.mean(self.prices[-self.fast_period:])
        slow_ma = np.mean(self.prices[-self.slow_period:])
        momentum = (fast_ma - slow_ma) / slow_ma
        
        # Trailing stop logic
        if position is not None:
            if position.side == PositionSide.LONG:
                self.highest_since_entry = max(self.highest_since_entry, price)
                trailing_stop = self.highest_since_entry * (1 - self.trailing_stop_pct)
                if price < trailing_stop:
                    self.highest_since_entry = 0
                    return {'action': 'close', 'reason': 'trailing_stop'}
            else:  # short
                self.lowest_since_entry = min(self.lowest_since_entry, price)
                trailing_stop = self.lowest_since_entry * (1 + self.trailing_stop_pct)
                if price > trailing_stop:
                    self.lowest_since_entry = float('inf')
                    return {'action': 'close', 'reason': 'trailing_stop'}
        
        # Entry logic
        if position is None:
            if momentum > self.momentum_threshold:
                self.highest_since_entry = price
                return {
                    'action': 'open',
                    'side': 'long',
                    'size': 1.0,
                    'reason': f'momentum_up_{momentum:.4f}'
                }
            elif momentum < -self.momentum_threshold:
                self.lowest_since_entry = price
                return {
                    'action': 'open',
                    'side': 'short',
                    'size': 1.0,
                    'reason': f'momentum_down_{momentum:.4f}'
                }
        
        return None


class OrderBookImbalanceStrategy(TradingStrategy):
    """
    Strategy based on order book imbalance.
    
    Enters positions when order book shows significant
    imbalance between bids and asks.
    """
    
    def __init__(
        self,
        imbalance_threshold: float = 0.4,
        hold_periods: int = 5
    ):
        """
        Initialize strategy.
        
        Args:
            imbalance_threshold: Minimum imbalance for signal
            hold_periods: Number of periods to hold
        """
        self.imbalance_threshold = imbalance_threshold
        self.hold_periods = hold_periods
        self.hold_counter = 0
        self.analyzer = OrderBookAnalyzer()
    
    def on_orderbook_update(
        self,
        timestamp: float,
        bids: np.ndarray,
        asks: np.ndarray,
        position: Optional[Position]
    ) -> Optional[Dict]:
        """Process order book update and generate signals."""
        
        if len(bids) == 0 or len(asks) == 0:
            return None
        
        metrics = self.analyzer.analyze_snapshot(bids, asks, timestamp)
        imbalance_dir, confidence = self.analyzer.detect_imbalance_signal(metrics)
        
        # Exit by hold period
        if position is not None:
            self.hold_counter += 1
            if self.hold_counter >= self.hold_periods:
                self.hold_counter = 0
                return {'action': 'close', 'reason': 'hold_period_expired'}
        
        # Entry based on imbalance
        if position is None and confidence > 0.6:
            if imbalance_dir == ImbalanceDirection.BID_HEAVY:
                self.hold_counter = 0
                return {
                    'action': 'open',
                    'side': 'long',
                    'size': 1.0,
                    'reason': f'bid_heavy_{confidence:.2f}'
                }
            elif imbalance_dir == ImbalanceDirection.ASK_HEAVY:
                self.hold_counter = 0
                return {
                    'action': 'open',
                    'side': 'short',
                    'size': 1.0,
                    'reason': f'ask_heavy_{confidence:.2f}'
                }
        
        return None
    
    def on_trade(
        self,
        timestamp: float,
        price: float,
        quantity: float,
        side: str,
        position: Optional[Position]
    ) -> Optional[Dict]:
        """Not used for this strategy."""
        return None


class RegimeAdaptiveStrategy(TradingStrategy):
    """
    Strategy that adapts to market regime.
    
    Uses different sub-strategies depending on detected
    market conditions (trending, ranging, volatile).
    """
    
    def __init__(
        self,
        lookback_periods: int = 100
    ):
        """
        Initialize strategy.
        
        Args:
            lookback_periods: Periods for regime detection
        """
        self.lookback_periods = lookback_periods
        self.market_analyzer = MarketAnalyzer(lookback_periods=lookback_periods)
        
        # Sub-strategies
        self.momentum_strategy = MomentumStrategy()
        self.mean_reversion_strategy = MeanReversionStrategy()
        
        self.prices: List[float] = []
        self.current_regime = MarketRegime.RANGING
    
    def on_trade(
        self,
        timestamp: float,
        price: float,
        quantity: float,
        side: str,
        position: Optional[Position]
    ) -> Optional[Dict]:
        """Process trade with regime adaptation."""
        
        self.prices.append(price)
        
        if len(self.prices) > self.lookback_periods * 2:
            self.prices.pop(0)
        
        if len(self.prices) < self.lookback_periods:
            return None
        
        # Detect regime
        conditions = self.market_analyzer.detect_regime(
            np.array(self.prices)
        )
        self.current_regime = conditions.regime
        
        # Route to appropriate sub-strategy
        if self.current_regime in [MarketRegime.TRENDING_UP, MarketRegime.TRENDING_DOWN]:
            return self.momentum_strategy.on_trade(
                timestamp, price, quantity, side, position
            )
        elif self.current_regime == MarketRegime.RANGING:
            return self.mean_reversion_strategy.on_trade(
                timestamp, price, quantity, side, position
            )
        else:
            # High volatility or other - close positions
            if position is not None:
                return {'action': 'close', 'reason': 'high_volatility'}
            return None
