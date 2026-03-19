"""
Volume Analysis Types and Analyzer

Type definitions for volume signals, trade records, and volume bars,
plus the canonical VolumeAnalyzer for signal generation.
"""

import numpy as np
import logging
from enum import Enum
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field
from collections import deque

logger = logging.getLogger(__name__)


class VolumeSignalType(Enum):
    BULLISH_VOLUME_SURGE = "bullish_volume_surge"
    BEARISH_VOLUME_SURGE = "bearish_volume_surge"
    VOLUME_IMBALANCE_BUY = "volume_imbalance_buy"
    VOLUME_IMBALANCE_SELL = "volume_imbalance_sell"
    INSTITUTIONAL_BUYING = "institutional_buying"
    INSTITUTIONAL_SELLING = "institutional_selling"
    VOLUME_EXHAUSTION = "volume_exhaustion"
    ACCUMULATION_PATTERN = "accumulation_pattern"
    DISTRIBUTION_PATTERN = "distribution_pattern"
    VOLUME_BREAKOUT = "volume_breakout"


@dataclass
class TradeRecord:
    """Individual trade record"""
    timestamp: float
    side: str  # 'buy' or 'sell'
    price: float
    quantity: float
    symbol: str = ""
    trade_id: int = 0
    is_maker: bool = False  # True if maker, False if taker
    fee: float = 0.0

    @property
    def notional_value(self) -> float:
        return self.price * self.quantity


class VolumeBar:
    """Volume bar aggregated over a time period, with VWAP tracking."""
    def __init__(self, timestamp: float, period_seconds: int, symbol: str = ""):
        self.timestamp = timestamp
        self.period_seconds = period_seconds
        self.symbol = symbol
        self.open: float = 0.0
        self.high: float = 0.0
        self.low: float = float('inf')
        self.close: float = 0.0
        self.total_volume: float = 0.0
        self.buy_volume: float = 0.0
        self.sell_volume: float = 0.0
        self.trade_count: int = 0
        self.vwap: float = 0.0
        self.large_trade_volume: float = 0.0
        self.small_trade_volume: float = 0.0
        self._notional_sum: float = 0.0

    @property
    def volume_imbalance(self) -> float:
        """Calculate buy/sell volume imbalance"""
        total = self.buy_volume + self.sell_volume
        if total == 0:
            return 0.0
        return (self.buy_volume - self.sell_volume) / total

    @property
    def average_trade_size(self) -> float:
        """Average trade size in this period"""
        return self.total_volume / self.trade_count if self.trade_count > 0 else 0.0


@dataclass
class VolumeSignal:
    """Volume-based trading signal"""
    timestamp: float
    signal_type: VolumeSignalType
    strength: float  # 0.0 to 1.0
    confidence: float  # 0.0 to 1.0
    symbol: str = ""
    metadata: Dict = field(default_factory=dict)

    def __str__(self):
        return f"{self.signal_type.value}: strength={self.strength:.3f}, confidence={self.confidence:.3f}"


class VolumeAnalyzer:
    """
    Canonical volume analyzer for signal generation.

    Detects volume surges, imbalances, institutional activity,
    accumulation/distribution patterns, breakouts, and exhaustion.
    """

    def __init__(
        self,
        lookback_periods: int = 200,
        volume_surge_threshold: float = 2.0,
        imbalance_threshold: float = 0.3,
        institutional_threshold: float = 5.0,
        large_trade_threshold: float = 0.1,
        # Detection method parameters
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
        exhaustion_price_move_threshold: float = 0.01
    ):
        self.lookback_periods = lookback_periods
        self.volume_surge_threshold = volume_surge_threshold
        self.imbalance_threshold = imbalance_threshold
        self.institutional_threshold = institutional_threshold
        self.large_trade_threshold = large_trade_threshold

        # Detection method parameters
        self.volume_surge_max_confidence_ratio = volume_surge_max_confidence_ratio
        self.institutional_large_trade_ratio = institutional_large_trade_ratio
        self.institutional_buy_sell_ratio = institutional_buy_sell_ratio
        self.institutional_max_confidence_trades = institutional_max_confidence_trades
        self.institutional_recent_trades_lookback = institutional_recent_trades_lookback
        self.accumulation_min_bars = accumulation_min_bars
        self.accumulation_imbalance_threshold = accumulation_imbalance_threshold
        self.accumulation_consistency_threshold = accumulation_consistency_threshold
        self.accumulation_strength_multiplier = accumulation_strength_multiplier
        self.breakout_min_bars = breakout_min_bars
        self.breakout_recent_bars_exclude = breakout_recent_bars_exclude
        self.breakout_volume_ratio = breakout_volume_ratio
        self.breakout_price_threshold = breakout_price_threshold
        self.exhaustion_lookback_bars = exhaustion_lookback_bars
        self.exhaustion_recent_bars = exhaustion_recent_bars
        self.exhaustion_volume_trend_threshold = exhaustion_volume_trend_threshold
        self.exhaustion_price_move_threshold = exhaustion_price_move_threshold

        # Trade history
        self.trade_history: deque = deque(maxlen=10000)

        # Volume bars for different periods
        self.volume_bars: Dict[int, deque] = {
            60: deque(maxlen=60),    # 1-minute bars, keep 60
            300: deque(maxlen=60)    # 5-minute bars, keep 60
        }
        self.current_bars: Dict[int, VolumeBar] = {}
        self.last_bar_times: Dict[int, float] = {}

        # Volume tracking
        self.volume_stats = {
            'avg_trade_size': 0.0,
            'avg_volume_1m': 0.0,
            'avg_volume_5m': 0.0,
            'total_volume': 0.0,
            'volume_volatility': 0.0
        }

        # Recent signals
        self.recent_signals: List[VolumeSignal] = []

        # Dynamic threshold support
        self.current_dynamic_threshold: Optional[float] = None
        self.use_dynamic_threshold: bool = False

    def _get_effective_imbalance_threshold(self) -> float:
        """Get the effective threshold for volume imbalance detection."""
        if self.use_dynamic_threshold and self.current_dynamic_threshold is not None:
            return self.current_dynamic_threshold
        return self.imbalance_threshold

    def add_trade(self, timestamp: float, side: str, price: float, quantity: float, **kwargs):
        """Add a trade to history and update volume bars.
        Extra kwargs (trade_id, is_maker, fee, symbol) are accepted for flexibility."""
        trade = TradeRecord(timestamp=timestamp, side=side, price=price, quantity=quantity)
        self.trade_history.append(trade)

        # Update volume bars
        self._update_volume_bars(trade)

        # Update statistics periodically
        if len(self.trade_history) % 10 == 0:
            self._update_statistics()

    def _update_volume_bars(self, trade: TradeRecord):
        """Update volume bars with new trade."""
        for period_seconds in self.volume_bars.keys():
            bar_time = int(trade.timestamp // period_seconds) * period_seconds

            # Initialize new bar if needed
            if period_seconds not in self.current_bars or self.last_bar_times.get(period_seconds, 0) < bar_time:
                # Save previous bar
                if period_seconds in self.current_bars:
                    self.volume_bars[period_seconds].append(self.current_bars[period_seconds])

                # Create new bar
                self.current_bars[period_seconds] = VolumeBar(bar_time, period_seconds)
                self.current_bars[period_seconds].open = trade.price
                self.current_bars[period_seconds].high = trade.price
                self.current_bars[period_seconds].low = trade.price
                self.last_bar_times[period_seconds] = bar_time

            # Update current bar
            bar = self.current_bars[period_seconds]
            bar.total_volume += trade.quantity
            bar.trade_count += 1
            bar.close = trade.price
            bar.high = max(bar.high, trade.price)
            bar.low = min(bar.low, trade.price)

            # Update VWAP
            bar._notional_sum += trade.price * trade.quantity
            bar.vwap = bar._notional_sum / bar.total_volume if bar.total_volume > 0 else trade.price

            # Update buy/sell volumes
            if trade.side.lower() == 'buy':
                bar.buy_volume += trade.quantity
            else:
                bar.sell_volume += trade.quantity

            # Update large/small trade volumes
            avg_trade_size = self.volume_stats.get('avg_trade_size', trade.quantity)
            if avg_trade_size > 0 and trade.quantity > avg_trade_size * self.institutional_threshold:
                bar.large_trade_volume += trade.quantity
            else:
                bar.small_trade_volume += trade.quantity

    def _update_statistics(self):
        """Update rolling statistics."""
        if len(self.trade_history) < 10:
            return

        # Use deque slicing via islice — avoids converting entire deque to list
        from itertools import islice
        n = len(self.trade_history)
        start = max(0, n - 100)
        recent_trades = list(islice(self.trade_history, start, n))

        # Average trade size
        self.volume_stats['avg_trade_size'] = float(np.mean([t.quantity for t in recent_trades]))

        # Total volume (from recent trades only)
        self.volume_stats['total_volume'] = sum(t.quantity for t in recent_trades)

        # Average volumes by timeframe (use last 30 bars for rolling average)
        for period, bars in self.volume_bars.items():
            if len(bars) > 0:
                recent_bars = list(bars)[-30:] if len(bars) > 30 else list(bars)
                volumes = [bar.total_volume for bar in recent_bars]
                if period == 60:
                    self.volume_stats['avg_volume_1m'] = float(np.mean(volumes))
                    self.volume_stats['avg_volume'] = self.volume_stats['avg_volume_1m']
                elif period == 300:
                    self.volume_stats['avg_volume_5m'] = float(np.mean(volumes))

        # Volume volatility (1-minute bars) - use recent bars only
        if len(self.volume_bars[60]) > 10:
            recent_1m = list(self.volume_bars[60])[-30:] if len(self.volume_bars[60]) > 30 else list(self.volume_bars[60])
            volumes = [bar.total_volume for bar in recent_1m]
            mean_vol = np.mean(volumes)
            if mean_vol > 1e-10:
                self.volume_stats['volume_volatility'] = float(np.std(volumes) / mean_vol)
            else:
                self.volume_stats['volume_volatility'] = 0.0

    def generate_signals(self, current_time: float) -> List[VolumeSignal]:
        """Generate all volume signals based on current state."""
        signals = []

        # Get current bars
        current_1m = self.current_bars.get(60)
        current_5m = self.current_bars.get(300)

        if not current_1m or not current_5m:
            return signals

        # Require minimum bars for reliable signal generation
        if len(self.volume_bars[60]) < 10 or len(self.volume_bars[300]) < 3:
            return signals

        # 1. Volume Surge Detection
        signals.extend(self._detect_volume_surge(current_1m, current_time))

        # 2. Volume Imbalance Signals
        signals.extend(self._detect_volume_imbalance(current_1m, current_time))

        # 3. Institutional Activity
        signals.extend(self._detect_institutional_activity(current_1m, current_time))

        # 4. Accumulation/Distribution Patterns
        signals.extend(self._detect_accumulation_distribution(current_time))

        # 5. Volume Breakout Signals
        signals.extend(self._detect_volume_breakout(current_5m, current_time))

        # 6. Volume Exhaustion
        signals.extend(self._detect_volume_exhaustion(current_time))

        self.recent_signals = signals
        return signals

    def _detect_volume_surge(self, current_bar: VolumeBar, timestamp: float) -> List[VolumeSignal]:
        """Detect unusual volume surges."""
        signals = []

        avg_volume = self.volume_stats.get('avg_volume_1m', 0)
        if avg_volume == 0 or current_bar.total_volume == 0:
            return signals

        volume_ratio = current_bar.total_volume / avg_volume

        if volume_ratio > self.volume_surge_threshold:
            signal_type = (VolumeSignalType.BULLISH_VOLUME_SURGE
                          if current_bar.volume_imbalance > 0
                          else VolumeSignalType.BEARISH_VOLUME_SURGE)

            strength = min(1.0, (volume_ratio - self.volume_surge_threshold) / self.volume_surge_threshold)
            confidence = min(1.0, volume_ratio / self.volume_surge_max_confidence_ratio)

            signals.append(VolumeSignal(
                timestamp=timestamp,
                signal_type=signal_type,
                strength=strength,
                confidence=confidence,
                metadata={
                    'volume_ratio': volume_ratio,
                    'current_volume': current_bar.total_volume,
                    'avg_volume': avg_volume,
                    'volume_imbalance': current_bar.volume_imbalance
                }
            ))

        return signals

    def _detect_volume_imbalance(self, current_bar: VolumeBar, timestamp: float) -> List[VolumeSignal]:
        """Detect buy/sell volume imbalances.

        Uses dynamic threshold if enabled, otherwise static threshold.
        """
        signals = []

        imbalance = abs(current_bar.volume_imbalance)

        effective_threshold = self._get_effective_imbalance_threshold()

        if imbalance > effective_threshold:
            signal_type = (VolumeSignalType.VOLUME_IMBALANCE_BUY
                          if current_bar.volume_imbalance > 0
                          else VolumeSignalType.VOLUME_IMBALANCE_SELL)

            strength = min(1.0, (imbalance - effective_threshold) / (1.0 - effective_threshold))
            avg_vol = self.volume_stats.get('avg_volume_1m', 0)
            confidence = min(1.0, current_bar.total_volume / avg_vol) if avg_vol > 0 else 0.5

            signals.append(VolumeSignal(
                timestamp=timestamp,
                signal_type=signal_type,
                strength=strength,
                confidence=confidence,
                metadata={
                    'volume_imbalance': current_bar.volume_imbalance,
                    'buy_volume': current_bar.buy_volume,
                    'sell_volume': current_bar.sell_volume,
                    'threshold_used': effective_threshold,
                    'threshold_type': 'dynamic' if self.use_dynamic_threshold else 'static'
                }
            ))

        return signals

    def _detect_institutional_activity(self, current_bar: VolumeBar, timestamp: float) -> List[VolumeSignal]:
        """Detect large institutional trades."""
        signals = []

        if current_bar.total_volume == 0:
            return signals

        large_trade_ratio = current_bar.large_trade_volume / current_bar.total_volume

        if large_trade_ratio > self.institutional_large_trade_ratio:
            avg_trade_size = self.volume_stats.get('avg_trade_size', 0)
            large_threshold = avg_trade_size * self.institutional_threshold

            from itertools import islice
            _n = len(self.trade_history)
            _start = max(0, _n - self.institutional_recent_trades_lookback)
            recent_large_trades = [t for t in islice(self.trade_history, _start, _n)
                                 if t.quantity > large_threshold]

            if recent_large_trades:
                buy_large = sum(t.quantity for t in recent_large_trades if t.side.lower() == 'buy')
                sell_large = sum(t.quantity for t in recent_large_trades if t.side.lower() == 'sell')

                if buy_large > sell_large * self.institutional_buy_sell_ratio:
                    signal_type = VolumeSignalType.INSTITUTIONAL_BUYING
                elif sell_large > buy_large * self.institutional_buy_sell_ratio:
                    signal_type = VolumeSignalType.INSTITUTIONAL_SELLING
                else:
                    return signals

                strength = min(1.0, large_trade_ratio * 2)
                confidence = min(1.0, len(recent_large_trades) / float(self.institutional_max_confidence_trades))

                signals.append(VolumeSignal(
                    timestamp=timestamp,
                    signal_type=signal_type,
                    strength=strength,
                    confidence=confidence,
                    metadata={
                        'large_trade_ratio': large_trade_ratio,
                        'large_trade_count': len(recent_large_trades),
                        'buy_large_volume': buy_large,
                        'sell_large_volume': sell_large
                    }
                ))

        return signals

    def _detect_accumulation_distribution(self, timestamp: float) -> List[VolumeSignal]:
        """Detect accumulation/distribution patterns."""
        signals = []

        if len(self.volume_bars[300]) < self.accumulation_min_bars:
            return signals

        recent_bars = list(self.volume_bars[300])[-self.accumulation_min_bars:]

        cumulative_imbalance = sum(bar.volume_imbalance * bar.total_volume for bar in recent_bars)
        total_volume = sum(bar.total_volume for bar in recent_bars)

        if total_volume == 0:
            return signals

        normalized_imbalance = cumulative_imbalance / total_volume

        imbalances = [bar.volume_imbalance for bar in recent_bars]
        consistency = sum(1 for imb in imbalances if imb * normalized_imbalance > 0) / len(imbalances)

        if abs(normalized_imbalance) > self.accumulation_imbalance_threshold and consistency > self.accumulation_consistency_threshold:
            signal_type = (VolumeSignalType.ACCUMULATION_PATTERN
                          if normalized_imbalance > 0
                          else VolumeSignalType.DISTRIBUTION_PATTERN)

            strength = min(1.0, abs(normalized_imbalance) * self.accumulation_strength_multiplier)
            confidence = consistency

            signals.append(VolumeSignal(
                timestamp=timestamp,
                signal_type=signal_type,
                strength=strength,
                confidence=confidence,
                metadata={
                    'normalized_imbalance': normalized_imbalance,
                    'consistency': consistency,
                    'pattern_length': len(recent_bars)
                }
            ))

        return signals

    def _detect_volume_breakout(self, current_bar: VolumeBar, timestamp: float) -> List[VolumeSignal]:
        """Detect volume breakouts with price movement."""
        signals = []

        if len(self.volume_bars[300]) < self.breakout_min_bars:
            return signals

        recent_bars = list(self.volume_bars[300])[-self.breakout_min_bars:]
        avg_volume = np.mean([bar.total_volume for bar in recent_bars[:-1]])

        volume_ratio = current_bar.total_volume / max(avg_volume, 1e-8)

        recent_highs = [bar.high for bar in recent_bars[:-self.breakout_recent_bars_exclude]]
        recent_lows = [bar.low for bar in recent_bars[:-self.breakout_recent_bars_exclude]]

        if not recent_highs or not recent_lows:
            return signals

        resistance = max(recent_highs)
        support = min(recent_lows)

        breakout_multiplier_high = 1.0 + self.breakout_price_threshold
        breakout_multiplier_low = 1.0 - self.breakout_price_threshold
        price_breakout = (current_bar.high > resistance * breakout_multiplier_high or
                         current_bar.low < support * breakout_multiplier_low)

        if volume_ratio > self.breakout_volume_ratio and price_breakout:
            strength = float(min(1.0, (volume_ratio - self.breakout_volume_ratio) / 2.0))
            confidence = float(min(1.0, volume_ratio / 3.0))

            signals.append(VolumeSignal(
                timestamp=timestamp,
                signal_type=VolumeSignalType.VOLUME_BREAKOUT,
                strength=strength,
                confidence=confidence,
                metadata={
                    'volume_ratio': volume_ratio,
                    'price_breakout': current_bar.high > resistance * breakout_multiplier_high,
                    'resistance': resistance,
                    'support': support,
                    'current_high': current_bar.high,
                    'current_low': current_bar.low
                }
            ))

        return signals

    def _detect_volume_exhaustion(self, timestamp: float) -> List[VolumeSignal]:
        """Detect volume exhaustion patterns."""
        signals = []

        if len(self.volume_bars[60]) < self.exhaustion_lookback_bars:
            return signals

        recent_bars = list(self.volume_bars[60])[-self.exhaustion_lookback_bars:]

        volumes = [bar.total_volume for bar in recent_bars[-self.exhaustion_recent_bars:]]
        prices = [bar.close for bar in recent_bars[-self.exhaustion_recent_bars:]]

        volume_trend = np.polyfit(range(len(volumes)), volumes, 1)[0]
        price_trend = np.polyfit(range(len(prices)), prices, 1)[0]

        avg_vol = self.volume_stats.get('avg_volume_1m', 0)
        if avg_vol > 0 and volume_trend < -avg_vol * self.exhaustion_volume_trend_threshold and abs(price_trend) > 0 and prices[-1] > 0:
            strength = min(1.0, abs(volume_trend) / avg_vol)
            confidence = min(1.0, abs(price_trend) / (prices[-1] * self.exhaustion_price_move_threshold))

            signals.append(VolumeSignal(
                timestamp=timestamp,
                signal_type=VolumeSignalType.VOLUME_EXHAUSTION,
                strength=strength,
                confidence=confidence,
                metadata={
                    'volume_trend': volume_trend,
                    'price_trend': price_trend,
                    'avg_recent_volume': np.mean(volumes),
                    'price_direction': 'up' if price_trend > 0 else 'down'
                }
            ))

        return signals

    def get_volume_profile(self, lookback_minutes: int = 60, current_time: float = None) -> Dict:
        """
        Get volume profile analysis.

        Args:
            lookback_minutes: Minutes to look back (default 60 = 1 hour)
            current_time: Current timestamp for time-based filtering
        """
        if len(self.trade_history) < 10:
            return {}

        # Multi-key cache: reuse result if same lookback + same second
        _cache_key = (lookback_minutes, int(current_time) if current_time else 0)
        if not hasattr(self, '_vp_cache'):
            self._vp_cache = {}
        cached = self._vp_cache.get(_cache_key)
        if cached is not None:
            return cached

        # Time-based filtering — iterate from end of deque, stop at cutoff
        if current_time is not None:
            cutoff_time = current_time - (lookback_minutes * 60)
            buy_volume = 0.0
            sell_volume = 0.0
            vwap_num = 0.0
            vwap_den = 0.0
            price_min = float('inf')
            price_max = float('-inf')
            price_levels = {}
            trade_count = 0

            for _idx in range(len(self.trade_history) - 1, -1, -1):
                t = self.trade_history[_idx]
                if t.timestamp <= cutoff_time:
                    break
                trade_count += 1
                p = t.price
                q = t.quantity
                is_buy = (t.side == 'buy')

                if is_buy:
                    buy_volume += q
                else:
                    sell_volume += q

                vwap_num += p * q
                vwap_den += q

                if p < price_min:
                    price_min = p
                if p > price_max:
                    price_max = p

                bucket = int(p * 10000 + 0.5)
                lvl = price_levels.get(bucket)
                if lvl is None:
                    lvl = [0.0, 0.0, 0.0]  # [total, buy, sell]
                    price_levels[bucket] = lvl
                lvl[0] += q
                if is_buy:
                    lvl[1] += q
                else:
                    lvl[2] += q
        else:
            # Fallback to last 100 trades if no timestamp
            from itertools import islice
            _n = len(self.trade_history)
            _start = max(0, _n - 100)
            recent_trades = list(islice(self.trade_history, _start, _n))
            if not recent_trades:
                self._vp_cache[_cache_key] = {}
                return {}
            buy_volume = 0.0
            sell_volume = 0.0
            vwap_num = 0.0
            vwap_den = 0.0
            price_min = float('inf')
            price_max = float('-inf')
            price_levels = {}
            trade_count = len(recent_trades)
            for t in recent_trades:
                p = t.price
                q = t.quantity
                is_buy = (t.side == 'buy')
                if is_buy:
                    buy_volume += q
                else:
                    sell_volume += q
                vwap_num += p * q
                vwap_den += q
                if p < price_min:
                    price_min = p
                if p > price_max:
                    price_max = p
                bucket = int(p * 10000 + 0.5)
                lvl = price_levels.get(bucket)
                if lvl is None:
                    lvl = [0.0, 0.0, 0.0]
                    price_levels[bucket] = lvl
                lvl[0] += q
                if is_buy:
                    lvl[1] += q
                else:
                    lvl[2] += q

        if trade_count == 0:
            self._vp_cache[_cache_key] = {}
            return {}

        total_volume = buy_volume + sell_volume
        if total_volume == 0:
            self._vp_cache[_cache_key] = {}
            return {}

        vwap = vwap_num / vwap_den if vwap_den > 0 else 0.0

        # Top-5 price levels by volume using heapq instead of full sort
        import heapq
        top5_raw = heapq.nlargest(5, price_levels.items(), key=lambda x: x[1][0])
        top5 = [(b / 10000.0, {'volume': v[0], 'buy_volume': v[1], 'sell_volume': v[2]}) for b, v in top5_raw]

        result = {
            'buy_volume': buy_volume,
            'sell_volume': sell_volume,
            'total_volume': total_volume,
            'vwap': vwap,
            'trade_count': trade_count,
            'high_volume_prices': top5,
            'price_range': (price_min, price_max) if trade_count > 0 else (0, 0)
        }

        # Store in cache (clear cache when second changes to bound memory)
        _sec = int(current_time) if current_time else 0
        if not hasattr(self, '_vp_cache_sec') or self._vp_cache_sec != _sec:
            self._vp_cache = {}
            self._vp_cache_sec = _sec
        self._vp_cache[_cache_key] = result

        return result

    def get_signal_summary(self) -> Dict:
        """Return summary of volume analyzer state."""
        return {
            'trade_count': len(self.trade_history),
            'volume_stats': dict(self.volume_stats),
            'bar_counts': {k: len(v) for k, v in self.volume_bars.items()},
        }

    def cleanup_old_signals(self):
        """No-op for compatibility."""
        pass

    def set_dynamic_threshold(self, threshold: float, use_dynamic: bool = True):
        """Set dynamic threshold for volume imbalance detection."""
        self.use_dynamic_threshold = use_dynamic
        if use_dynamic:
            self.current_dynamic_threshold = threshold
