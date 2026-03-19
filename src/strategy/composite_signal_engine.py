"""
CompositeSignalEngine — shared pure-computation strategy logic.

Contains signal combination, veto logic, exit conditions, TP/SL calculation,
circuit breaker, and other strategy methods used by both the live bot and
the backtest strategy.  No I/O, no exchange calls, no WebSocket.
"""

import logging
from collections import deque
from dataclasses import dataclass, field
from itertools import islice
from typing import Dict, List, Optional, Tuple

import numpy as np

from ..signals.orderbook_dynamics import OrderBookDynamics
from ..signals.volume_analyzer import VolumeAnalyzer, VolumeSignal, VolumeSignalType
from .config import CompositeStrategyConfig

logger = logging.getLogger(__name__)


@dataclass
class CompositeSignal:
    """Combined signal from order book and volume analysis"""
    timestamp: float
    symbol: str
    signal_type: str  # 'buy', 'sell', 'hold'
    strength: float   # 0.0 to 1.0
    confidence: float  # 0.0 to 1.0

    # Component signals (4 components)
    order_book_signal: float = 0.0
    volume_signal: float = 0.0
    volume_confirmation: float = 0.0
    velocity_direction: float = 0.0

    # Supporting data
    volume_signals: Optional[List[VolumeSignal]] = None
    metadata: Optional[Dict] = None


class CompositeSignalEngine:
    """Shared strategy computation engine.

    Holds the pure-computation methods that both the backtest strategy and
    the live bot delegate to.  Callers inject *volume_analyzer* and
    *orderbook_dynamics* instances and manage their own mutable position /
    portfolio state.
    """

    def __init__(
        self,
        config: CompositeStrategyConfig,
        volume_analyzer: VolumeAnalyzer,
        orderbook_dynamics: OrderBookDynamics,
        *,
        signal_weights: Optional[Dict] = None,
    ):
        self.config = config
        self.volume_analyzer = volume_analyzer
        self.orderbook_dynamics = orderbook_dynamics

        # Resolved normalised weights (use private post-init values)
        self.ob_weight = config._ob_weight
        self.volume_signal_weight = config._volume_signal_weight
        self.volume_confirmation_weight = config._volume_confirmation_weight
        self.velocity_weight = config._velocity_weight

        # Build signal-type weight map
        if signal_weights is not None:
            self.signal_weights = signal_weights
        elif config.signal_type_weights is not None:
            stw = config.signal_type_weights
            self.signal_weights = {
                VolumeSignalType.BULLISH_VOLUME_SURGE: stw.get('bullish_volume_surge', 0.8),
                VolumeSignalType.BEARISH_VOLUME_SURGE: stw.get('bearish_volume_surge', -0.8),
                VolumeSignalType.VOLUME_IMBALANCE_BUY: stw.get('volume_imbalance_buy', 0.6),
                VolumeSignalType.VOLUME_IMBALANCE_SELL: stw.get('volume_imbalance_sell', -0.6),
                VolumeSignalType.INSTITUTIONAL_BUYING: stw.get('institutional_buying', 0.9),
                VolumeSignalType.INSTITUTIONAL_SELLING: stw.get('institutional_selling', -0.9),
                VolumeSignalType.ACCUMULATION_PATTERN: stw.get('accumulation_pattern', 0.7),
                VolumeSignalType.DISTRIBUTION_PATTERN: stw.get('distribution_pattern', -0.7),
                VolumeSignalType.VOLUME_BREAKOUT: stw.get('volume_breakout', 0.5),
                VolumeSignalType.VOLUME_EXHAUSTION: stw.get('volume_exhaustion', 0.3),
            }
        else:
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
                VolumeSignalType.VOLUME_EXHAUSTION: 0.3,
            }

        # Mutable state — managed by the engine
        self.price_history: deque = deque(maxlen=max(100, config.volatility_lookback + 10))
        self._vol_cache_len: int = 0
        self._vol_cache_val: float = config.target_volatility

        # TP/SL current values
        self.stop_loss_pct: float = config.static_stop_loss_pct
        self.take_profit_pct: float = config.static_take_profit_pct
        self.trailing_stop_pct: float = config.static_trailing_stop_pct

        # Trailing stop tracking
        self.trailing_stop_price: float = 0.0
        self.highest_price_since_entry: float = 0.0
        self.lowest_price_since_entry: float = float('inf')

    # ------------------------------------------------------------------
    # 1. generate_composite_signal  (orchestrator — not extracted as a
    #    single method because live bot and backtest have different
    #    orchestration logic.  Instead, the sub-methods below are shared.)
    # ------------------------------------------------------------------

    # ------------------------------------------------------------------
    # 2. calculate_volatility
    # ------------------------------------------------------------------
    def calculate_volatility(self, prices: List[float] = None) -> float:
        """Calculate annualised volatility from log returns.

        If *prices* is ``None``, uses ``self.price_history``.  Result is
        cached until the price-history length changes.
        """
        cfg = self.config
        _ph_len = len(self.price_history)

        if prices is None and self._vol_cache_len == _ph_len:
            return self._vol_cache_val

        if prices is None:
            _start = max(0, _ph_len - cfg.volatility_lookback)
            prices = list(islice(self.price_history, _start, _ph_len))

        if len(prices) < 2:
            return cfg.target_volatility

        prices = prices[-cfg.volatility_lookback:]

        returns = []
        for i in range(1, len(prices)):
            if prices[i - 1] > 0:
                returns.append(np.log(prices[i] / prices[i - 1]))

        if len(returns) < 2:
            return cfg.target_volatility

        std_dev = np.std(returns)
        if np.isnan(std_dev) or np.isinf(std_dev):
            return cfg.target_volatility
        intervals_per_day = 1440
        annualized_vol = std_dev * np.sqrt(intervals_per_day * 365)

        result = max(0.01, annualized_vol)
        self._vol_cache_len = _ph_len
        self._vol_cache_val = result
        return result

    # ------------------------------------------------------------------
    # 3. calculate_dynamic_threshold
    # ------------------------------------------------------------------
    def calculate_dynamic_threshold(self) -> float:
        """Dynamic threshold = base_threshold * clamp(vol / target_vol)."""
        cfg = self.config
        volatility = self.calculate_volatility()
        vol_adjustment = min(
            cfg.max_vol_adjustment,
            max(cfg.min_vol_adjustment, volatility / cfg.target_volatility),
        )
        return cfg.base_threshold * vol_adjustment

    # ------------------------------------------------------------------
    # 4. calculate_volume_signal_strength
    # ------------------------------------------------------------------
    def calculate_volume_signal_strength(self, volume_signals: List[VolumeSignal]) -> float:
        """Aggregate volume signal strength using configurable signal_weights."""
        if not volume_signals:
            return 0.0

        total_strength = 0.0
        total_weight = 0.0

        for signal in volume_signals:
            weight = self.signal_weights.get(signal.signal_type, 0.0)
            contribution = weight * signal.strength * signal.confidence
            total_strength += contribution
            total_weight += abs(weight) * signal.confidence

        if total_weight == 0:
            return 0.0

        normalized_strength = total_strength / total_weight

        breakout_signals = [s for s in volume_signals if s.signal_type == VolumeSignalType.VOLUME_BREAKOUT]
        if breakout_signals:
            max_breakout_confidence = max(s.confidence for s in breakout_signals)
            normalized_strength *= (1 + (self.config.volume_breakout_multiplier - 1) * max_breakout_confidence)

        return float(np.clip(normalized_strength, -1.0, 1.0))

    # ------------------------------------------------------------------
    # 5. calculate_volume_confirmation
    # ------------------------------------------------------------------
    def calculate_volume_confirmation(
        self,
        order_book_signal: float,
        volume_signals: List[VolumeSignal],
        current_price: float,
        timestamp: float = None,
    ) -> float:
        """Calculate how well volume confirms the order book signal."""
        if not volume_signals or abs(order_book_signal) < 0.1:
            return 0.0

        volume_profile = self.volume_analyzer.get_volume_profile(
            lookback_minutes=30,
            current_time=timestamp,
        )
        if not volume_profile:
            return 0.0

        confirmation_score = 0.0

        # 1. Volume direction confirmation
        buy_vol = volume_profile.get('buy_volume', 0)
        sell_vol = volume_profile.get('sell_volume', 0)
        total_vol = volume_profile.get('total_volume', 1)
        volume_imbalance = (buy_vol - sell_vol) / max(total_vol, 1)

        if ((order_book_signal > 0 and volume_imbalance > 0.1) or
                (order_book_signal < 0 and volume_imbalance < -0.1)):
            confirmation_score += 0.4 * abs(volume_imbalance)

        # 2. VWAP confirmation
        vwap = volume_profile.get('vwap', current_price)
        price_vs_vwap = (current_price - vwap) / vwap if vwap > 0 else 0

        if ((order_book_signal > 0 and price_vs_vwap > 0.001) or
                (order_book_signal < 0 and price_vs_vwap < -0.001)):
            confirmation_score += 0.3 * min(abs(price_vs_vwap) * 1000, 1.0)

        # 3. Institutional activity confirmation
        for signal in volume_signals:
            if signal.signal_type == VolumeSignalType.INSTITUTIONAL_BUYING and order_book_signal > 0:
                confirmation_score += 0.3 * signal.strength * signal.confidence
            elif signal.signal_type == VolumeSignalType.INSTITUTIONAL_SELLING and order_book_signal < 0:
                confirmation_score += 0.3 * signal.strength * signal.confidence

        return float(np.clip(confirmation_score, -1.0, 1.0))

    # ------------------------------------------------------------------
    # 6. weighted_average_combination_with_velocity
    # ------------------------------------------------------------------
    def weighted_average_combination_with_velocity(
        self,
        order_book_signal: float,
        volume_signal: float,
        volume_confirmation: float,
        velocity_direction: float,
    ) -> float:
        """4-component weighted average signal combination."""
        combined = (
            self.ob_weight * order_book_signal
            + self.volume_signal_weight * volume_signal
            + self.volume_confirmation_weight * volume_confirmation
            + self.velocity_weight * velocity_direction
        )
        return float(np.clip(combined, -1.0, 1.0))

    # ------------------------------------------------------------------
    # 7. multiplicative_combination
    # ------------------------------------------------------------------
    def multiplicative_combination(
        self,
        order_book_signal: float,
        volume_signal: float,
        volume_confirmation: float,
    ) -> float:
        """Combine signals using multiplicative method."""
        combined = order_book_signal

        if abs(volume_signal) > 0.1:
            volume_multiplier = 1.0 + (self.volume_signal_weight * volume_signal)
            combined *= volume_multiplier

        if abs(volume_confirmation) > 0.1:
            confirmation_multiplier = 1.0 + (self.volume_confirmation_weight * volume_confirmation)
            combined *= confirmation_multiplier

        return float(np.clip(combined, -1.0, 1.0))

    # ------------------------------------------------------------------
    # 8. calculate_overall_confidence
    # ------------------------------------------------------------------
    def calculate_overall_confidence(
        self,
        order_book_signal: float,
        volume_signal: float,
        volume_confirmation: float,
        volume_signals: List[VolumeSignal],
    ) -> float:
        """Calculate overall signal confidence."""
        base_confidence = min(abs(order_book_signal), 1.0)

        if volume_signals:
            avg_volume_confidence = np.mean([s.confidence for s in volume_signals])
            volume_signal_confidence = min(abs(volume_signal), 1.0) * avg_volume_confidence
        else:
            volume_signal_confidence = 0.0

        confirmation_confidence = min(abs(volume_confirmation), 1.0)

        overall_confidence = (
            0.5 * base_confidence
            + 0.3 * volume_signal_confidence
            + 0.2 * confirmation_confidence
        )

        # Bonus for signal alignment
        if ((order_book_signal > 0 and volume_signal > 0 and volume_confirmation > 0) or
                (order_book_signal < 0 and volume_signal < 0 and volume_confirmation < 0)):
            overall_confidence *= 1.2

        return float(min(overall_confidence, 1.0))

    # ------------------------------------------------------------------
    # 9. calculate_expected_value
    # ------------------------------------------------------------------
    def calculate_expected_value(
        self,
        strength: float,
        confidence: float,
        volume_confirmation: float,
    ) -> Tuple[float, bool]:
        """Calculate Expected Value for a potential trade.

        Returns ``(expected_value, should_trade)``.
        """
        cfg = self.config

        win_probability = cfg.ev_base_probability
        win_probability += strength * cfg.ev_strength_multiplier
        win_probability += confidence * cfg.ev_confidence_multiplier
        win_probability += abs(volume_confirmation) * cfg.ev_confirmation_multiplier
        win_probability = max(0.35, min(0.75, win_probability))

        # Fee model: entry is maker (limit), exit TP is maker (limit), exit SL is taker (stop)
        win_fees = cfg.maker_fee_rate + cfg.maker_fee_rate
        loss_fees = cfg.maker_fee_rate + cfg.maker_fee_rate

        net_take_profit = self.take_profit_pct - win_fees
        net_stop_loss = self.stop_loss_pct + loss_fees

        expected_value = (win_probability * net_take_profit -
                          (1 - win_probability) * net_stop_loss)

        should_trade = expected_value > cfg.min_expected_value
        return expected_value, should_trade

    # ------------------------------------------------------------------
    # 10. should_volume_veto
    # ------------------------------------------------------------------
    def should_volume_veto(
        self,
        volume_signals: List[VolumeSignal],
        order_book_signal: float,
    ) -> bool:
        """Determine if volume signals should veto the order book signal."""
        if not volume_signals or abs(order_book_signal) < 0.3:
            return False

        cfg = self.config

        # Strong opposing institutional signals
        for signal in volume_signals:
            if signal.signal_type == VolumeSignalType.INSTITUTIONAL_SELLING:
                if (order_book_signal > 0
                        and signal.strength > cfg.volume_veto_threshold
                        and signal.confidence > 0.6):
                    return True
            elif signal.signal_type == VolumeSignalType.INSTITUTIONAL_BUYING:
                if (order_book_signal < 0
                        and signal.strength > cfg.volume_veto_threshold
                        and signal.confidence > 0.6):
                    return True

        # Volume exhaustion
        for signal in volume_signals:
            if signal.signal_type == VolumeSignalType.VOLUME_EXHAUSTION and signal.confidence > 0.5:
                price_direction = signal.metadata.get('price_direction', 'unknown')
                if price_direction == 'up' and order_book_signal > 0:
                    return True
                elif price_direction == 'down' and order_book_signal < 0:
                    return True

        return False

    # ------------------------------------------------------------------
    # 11. set_trade_tp_sl
    # ------------------------------------------------------------------
    def set_trade_tp_sl(self, bid: float, ask: float, timestamp: float = None) -> Dict:
        """Set TP/SL for a new trade.

        Two-tier approach:
        1. OrderBookDynamics historical level fill statistics
        2. Fallback: spread + fees calculation
        """
        cfg = self.config

        if not cfg.use_dynamic_tp_sl:
            self.stop_loss_pct = cfg.static_stop_loss_pct
            self.take_profit_pct = cfg.static_take_profit_pct
            self.trailing_stop_pct = cfg.static_trailing_stop_pct
            return {'source': 'static', 'confidence': 'high', 'is_dynamic': False}

        # Try OrderBookDynamics-based calculation
        if timestamp is not None:
            rr_ratio_to_use = None if cfg.use_dynamic_rr_ratio else cfg.target_rr_ratio
            ob_levels = self.orderbook_dynamics.calculate_dynamic_tp_sl(
                current_timestamp=timestamp,
                maker_fee_rate=cfg.maker_fee_rate,
                taker_fee_rate=cfg.taker_fee_rate,
                min_edge_pct=cfg.min_edge_pct,
                target_rr_ratio=rr_ratio_to_use,
                trailing_stop_ratio=cfg.trailing_stop_ratio,
                confidence_factor=cfg.ob_dynamics_confidence_factor,
                min_stop_loss_pct=cfg.min_stop_loss_pct,
                max_stop_loss_pct=cfg.max_stop_loss_pct,
                min_take_profit_pct=cfg.min_take_profit_pct,
                max_take_profit_pct=cfg.max_take_profit_pct,
            )

            if ob_levels.get('is_dynamic', False):
                self.take_profit_pct = ob_levels['take_profit_pct']
                self.stop_loss_pct = ob_levels['stop_loss_pct']
                self.trailing_stop_pct = ob_levels['trailing_stop_pct']

                logger.debug(
                    "OB Dynamics TP/SL: TP=%.4f%%, SL=%.4f%%, Trail=%.4f%%, "
                    "Conf=%s, Regime=%s, R:R=%.1f, Obs=%d",
                    self.take_profit_pct, self.stop_loss_pct, self.trailing_stop_pct,
                    ob_levels['confidence'],
                    ob_levels.get('market_regime', 'unknown'),
                    ob_levels.get('dynamic_rr_ratio', 2.0),
                    ob_levels['stats'].get('num_observations', 0),
                )

                return {
                    'take_profit_pct': self.take_profit_pct,
                    'stop_loss_pct': self.stop_loss_pct,
                    'trailing_stop_pct': self.trailing_stop_pct,
                    'source': 'orderbook_dynamics',
                    'confidence': ob_levels['confidence'],
                    'market_regime': ob_levels.get('market_regime', 'unknown'),
                    'dynamic_rr_ratio': ob_levels.get('dynamic_rr_ratio', 2.0),
                    'stats': ob_levels['stats'],
                    'is_dynamic': True,
                }

        # Fallback: spread + fees
        return self._set_tp_sl_from_spread(bid, ask)

    def _set_tp_sl_from_spread(self, bid: float, ask: float) -> Dict:
        """Spread-based TP/SL fallback calculation."""
        cfg = self.config

        if bid <= 0 or ask <= 0:
            self.stop_loss_pct = cfg.static_stop_loss_pct
            self.take_profit_pct = cfg.static_take_profit_pct
            self.trailing_stop_pct = cfg.static_trailing_stop_pct
            return {'source': 'static', 'is_dynamic': False}

        mid_price = (bid + ask) / 2
        spread_pct = (ask - bid) / mid_price if mid_price > 0 else 0

        entry_fee = cfg.maker_fee_rate
        exit_profit_fee = cfg.maker_fee_rate
        exit_loss_fee = cfg.maker_fee_rate  # SL exits use stop-limit (maker) orders

        total_cost = spread_pct + entry_fee + exit_profit_fee + cfg.min_edge_pct
        min_stop_loss_cost = spread_pct + entry_fee + exit_loss_fee

        self.stop_loss_pct = max(min_stop_loss_cost * 1.5, cfg.min_stop_loss_pct)
        self.stop_loss_pct = min(self.stop_loss_pct, cfg.max_stop_loss_pct)

        self.take_profit_pct = self.stop_loss_pct * cfg.target_rr_ratio
        self.take_profit_pct = max(self.take_profit_pct, total_cost * 1.2)
        self.take_profit_pct = max(self.take_profit_pct, cfg.min_take_profit_pct)
        self.take_profit_pct = min(self.take_profit_pct, cfg.max_take_profit_pct)

        self.trailing_stop_pct = self.take_profit_pct * cfg.trailing_stop_ratio
        self.trailing_stop_pct = max(self.trailing_stop_pct, cfg.min_stop_loss_pct)

        logger.debug(
            "Spread-based TP/SL: TP=%.4f%%, SL=%.4f%%, Trail=%.4f%%, Spread=%.4f%%",
            self.take_profit_pct, self.stop_loss_pct, self.trailing_stop_pct, spread_pct,
        )

        return {
            'take_profit_pct': self.take_profit_pct,
            'stop_loss_pct': self.stop_loss_pct,
            'trailing_stop_pct': self.trailing_stop_pct,
            'spread_pct': spread_pct,
            'total_cost_pct': total_cost,
            'source': 'spread_fees',
            'is_dynamic': False if not cfg.use_dynamic_tp_sl else True,
        }

    # ------------------------------------------------------------------
    # 12. update_trailing_stop
    # ------------------------------------------------------------------
    def update_trailing_stop(self, current_price: float, side: str, entry_price: float):
        """Update trailing stop price.

        For long: stop trails below the highest price.
        For short: stop trails above the lowest price.
        """
        if side == 'long':
            self.highest_price_since_entry = max(self.highest_price_since_entry, current_price)
            trailing_stop = self.highest_price_since_entry * (1 - self.trailing_stop_pct)
            fixed_stop = entry_price * (1 - self.stop_loss_pct)
            self.trailing_stop_price = max(trailing_stop, fixed_stop)
        else:  # short
            if current_price > 0:
                self.lowest_price_since_entry = min(self.lowest_price_since_entry, current_price)
            trailing_stop = self.lowest_price_since_entry * (1 + self.trailing_stop_pct)
            fixed_stop = entry_price * (1 + self.stop_loss_pct)
            self.trailing_stop_price = min(trailing_stop, fixed_stop)

    # ------------------------------------------------------------------
    # 13. check_exit_conditions
    # ------------------------------------------------------------------
    def check_exit_conditions(
        self,
        current_price: float,
        side: str,
        entry_price: float,
        min_hold_elapsed: bool,
    ) -> Tuple[Optional[str], str, float]:
        """Check all exit conditions.

        Args:
            current_price: Current market price.
            side: 'long' or 'short'.
            entry_price: Price at which position was entered.
            min_hold_elapsed: Whether minimum hold time has passed
                (caller decides — live uses time, backtest uses bar count).

        Returns:
            ``(exit_reason, outcome, net_pnl_pct)`` or ``(None, '', 0.0)``.
        """
        if not min_hold_elapsed:
            return None, '', 0.0

        cfg = self.config

        # Raw P&L
        if side == 'long':
            raw_pnl_pct = (current_price - entry_price) / entry_price
        else:
            raw_pnl_pct = (entry_price - current_price) / entry_price

        # Update trailing stop
        self.update_trailing_stop(current_price, side, entry_price)

        # Take profit (both sides maker)
        tp_fee = cfg.maker_fee_rate + cfg.maker_fee_rate
        tp_net_pnl = raw_pnl_pct - tp_fee
        if raw_pnl_pct >= self.take_profit_pct:
            return 'take_profit', 'win', tp_net_pnl

        # Stop loss (both sides maker — stop-limit order)
        sl_fee = cfg.maker_fee_rate + cfg.maker_fee_rate
        sl_net_pnl = raw_pnl_pct - sl_fee
        if raw_pnl_pct <= -self.stop_loss_pct:
            return 'stop_loss', 'loss', sl_net_pnl

        # Trailing stop (only if enabled)
        if cfg.enable_trailing_stop and self.trailing_stop_price > 0:
            trailing_fee = cfg.maker_fee_rate + cfg.taker_fee_rate
            trailing_net_pnl = raw_pnl_pct - trailing_fee
            if side == 'long' and current_price <= self.trailing_stop_price:
                outcome = 'win' if trailing_net_pnl > 0 else 'loss'
                return 'trailing_stop', outcome, trailing_net_pnl
            elif side == 'short' and current_price >= self.trailing_stop_price:
                outcome = 'win' if trailing_net_pnl > 0 else 'loss'
                return 'trailing_stop', outcome, trailing_net_pnl

        return None, '', 0.0

    # ------------------------------------------------------------------
    # 14. check_circuit_breaker
    # ------------------------------------------------------------------
    def check_circuit_breaker(
        self,
        current_capital: float,
        initial_capital: float,
        peak_capital: float,
        daily_start_capital: float,
    ) -> Tuple[bool, str]:
        """Check if circuit breaker should halt trading.

        Returns ``(should_halt, reason)``.  Caller manages cooldown state.
        """
        cfg = self.config

        # Total loss check
        if initial_capital > 0:
            total_loss = (initial_capital - current_capital) / initial_capital
            if total_loss >= cfg.circuit_breaker_loss_pct:
                return True, f"Total loss {total_loss:.2%} exceeds limit {cfg.circuit_breaker_loss_pct:.2%}"

        # Daily loss check
        if daily_start_capital > 0:
            daily_pnl = (current_capital - daily_start_capital) / daily_start_capital
            if daily_pnl < -cfg.max_daily_loss_pct:
                return True, f"Daily loss limit hit: {daily_pnl:.2%}"

        # Max drawdown check
        if peak_capital > 0:
            drawdown = (peak_capital - current_capital) / peak_capital
            if drawdown > cfg.max_drawdown_pct:
                return True, f"Max drawdown hit: {drawdown:.2%}"

        return False, ''

    # ------------------------------------------------------------------
    # 15. calculate_order_book_signal_dynamic
    # ------------------------------------------------------------------
    def calculate_order_book_signal_dynamic(
        self,
        order_book: dict,
        timestamp: float = None,
    ) -> float:
        """Calculate order book signal using dynamic number of levels."""
        if not order_book.get('bids') or not order_book.get('asks'):
            return 0.0

        stats = self.orderbook_dynamics.get_stats(timestamp)
        avg_levels = stats.avg_levels_filled_per_minute

        if avg_levels > 0:
            num_levels = max(5, round(avg_levels))
        else:
            num_levels = 5

        bid_depth = sum(float(bid[1]) for bid in order_book['bids'][:num_levels])
        ask_depth = sum(float(ask[1]) for ask in order_book['asks'][:num_levels])

        if bid_depth + ask_depth == 0:
            return 0.0

        return (bid_depth - ask_depth) / (bid_depth + ask_depth)

    # ------------------------------------------------------------------
    # Helpers for callers
    # ------------------------------------------------------------------
    def reset_trailing_stop(self, entry_price: float = 0.0):
        """Reset trailing stop state for a new position."""
        self.trailing_stop_price = 0.0
        self.highest_price_since_entry = entry_price if entry_price > 0 else 0.0
        self.lowest_price_since_entry = entry_price if entry_price > 0 else float('inf')

    def reset_tp_sl_to_static(self):
        """Reset TP/SL values to static defaults."""
        cfg = self.config
        self.stop_loss_pct = cfg.static_stop_loss_pct
        self.take_profit_pct = cfg.static_take_profit_pct
        self.trailing_stop_pct = cfg.static_trailing_stop_pct
