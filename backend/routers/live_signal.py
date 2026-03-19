"""
Live Signal Router

Handles live trading signal generation, parameter updates, and status queries.
Extracted from server.py for modularity.
"""

import logging
import traceback

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException

from backend.state import live_strategies, live_strategy_lock
from backend.models import (
    LiveSignalRequest,
    LiveSignalResponse,
    LiveStrategyParams,
    UpdateParamsRequest,
)

from config.backtest_config_manager import load_config
from src.backtesting.composite_signal_strategy import CompositeSignalStrategy

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/live-signal", tags=["live-signal"])


def get_or_create_live_strategy(symbol: str):
    """Get or create a live strategy instance for the given symbol."""
    with live_strategy_lock:
        if symbol not in live_strategies:
            # Load default config
            config = load_config()

            # Create strategy with default parameters (same as backtesting)
            strategy = CompositeSignalStrategy(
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

                # Volume analyzer
                lookback_periods=config.volume_analyzer.lookback_periods,
                volume_surge_threshold=config.volume_analyzer.volume_surge_threshold,
                imbalance_threshold=config.volume_analyzer.imbalance_threshold,
                institutional_threshold=config.volume_analyzer.institutional_threshold,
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
                signal_type_weights={
                    'bullish_volume_surge': config.signal_type_weights.bullish_volume_surge,
                    'bearish_volume_surge': config.signal_type_weights.bearish_volume_surge,
                    'volume_imbalance_buy': config.signal_type_weights.volume_imbalance_buy,
                    'volume_imbalance_sell': config.signal_type_weights.volume_imbalance_sell,
                    'institutional_buying': config.signal_type_weights.institutional_buying,
                    'institutional_selling': config.signal_type_weights.institutional_selling,
                    'accumulation_pattern': config.signal_type_weights.accumulation_pattern,
                    'distribution_pattern': config.signal_type_weights.distribution_pattern,
                    'volume_breakout': config.signal_type_weights.volume_breakout,
                    'volume_exhaustion': config.signal_type_weights.volume_exhaustion,
                },

                # OrderBook dynamics
                ob_dynamics_lookback_seconds=config.orderbook_dynamics.lookback_seconds,
                ob_dynamics_num_levels=config.orderbook_dynamics.num_levels,
                ob_dynamics_min_observations=config.orderbook_dynamics.min_observations,
                ob_dynamics_time_window=config.orderbook_dynamics.time_window_seconds,
                ob_dynamics_confidence_factor=config.orderbook_dynamics.confidence_factor,
            )

            live_strategies[symbol] = {
                'strategy': strategy,
                'config': config,
                'created_at': datetime.now().isoformat(),
                'last_signal': None,
            }
            logger.info(f"Created live strategy for {symbol}")

        return live_strategies[symbol]


@router.post("", response_model=LiveSignalResponse)
async def generate_live_signal(request: LiveSignalRequest):
    """
    Generate a trading signal using the same CompositeSignalStrategy as backtesting.

    This endpoint accepts current market data (trades + orderbook) and returns
    a BUY/SELL/HOLD signal with the same logic used in backtesting.

    NOTE: This API uses its OWN strategy instance, completely isolated from
    the Simulation engine. Both can run simultaneously without interference.
    """
    try:
        # Get or create strategy for this symbol (isolated from simulation)
        strategy_data = get_or_create_live_strategy(request.symbol)
        strategy = strategy_data['strategy']

        # Reset if requested
        if request.reset:
            with live_strategy_lock:
                if request.symbol in live_strategies:
                    del live_strategies[request.symbol]
                strategy_data = get_or_create_live_strategy(request.symbol)
                strategy = strategy_data['strategy']

        # Apply UI parameters if provided
        if request.params:
            params = request.params

            # Volume Analyzer settings
            strategy.volume_analyzer.lookback_periods = params.lookback_periods
            strategy.volume_analyzer.volume_surge_threshold = params.volume_surge_threshold
            strategy.volume_analyzer.imbalance_threshold = params.imbalance_threshold
            strategy.volume_analyzer.institutional_threshold = params.institutional_threshold

            # Signal Generation weights and thresholds
            strategy.order_book_weight = params.ob_weight
            strategy.volume_signal_weight = params.volume_signal_weight
            strategy.volume_confirmation_weight = params.volume_confirmation_weight
            strategy.velocity_weight = params.velocity_weight
            strategy.base_threshold = params.base_threshold
            strategy.confidence_threshold = params.confidence_threshold
            strategy.min_volume_confirmation_threshold = params.min_volume_confirmation
            strategy.volume_veto_threshold = params.volume_veto_threshold

            # Dynamic Threshold settings
            strategy.use_dynamic_orderbook_threshold = params.use_dynamic_orderbook_threshold
            strategy.use_dynamic_volume_threshold = params.use_dynamic_volume_threshold
            strategy.target_volatility = params.target_volatility
            strategy.volatility_lookback = params.volatility_lookback
            strategy.min_vol_adjustment = params.min_vol_adjustment
            strategy.max_vol_adjustment = params.max_vol_adjustment

            # TP/SL Settings
            strategy.use_dynamic_tp_sl = params.use_dynamic_tp_sl
            strategy.use_dynamic_rr_ratio = params.use_dynamic_rr_ratio
            strategy.target_rr_ratio = params.target_rr_ratio
            strategy.trailing_stop_ratio = params.trailing_stop_ratio
            strategy.min_edge_pct = params.min_edge_pct
            strategy.static_stop_loss_pct = params.static_stop_loss_pct
            strategy.static_take_profit_pct = params.static_take_profit_pct
            strategy.static_trailing_stop_pct = params.static_trailing_stop_pct

            # Orderbook Dynamics settings
            strategy.orderbook_dynamics.lookback_seconds = params.ob_lookback_seconds
            strategy.orderbook_dynamics.num_levels = params.ob_num_levels
            strategy.orderbook_dynamics.min_observations = params.ob_min_observations
            strategy.orderbook_dynamics.confidence_factor = params.ob_confidence_factor
            strategy.trending_rr_ratio = params.trending_rr_ratio
            strategy.normal_rr_ratio = params.normal_rr_ratio
            strategy.ranging_rr_ratio = params.ranging_rr_ratio

            # Risk Management settings
            strategy.circuit_breaker_loss_pct = params.circuit_breaker_loss_pct
            strategy.circuit_breaker_duration = params.circuit_breaker_duration
            strategy.max_position_size_pct = params.max_position_size_pct
            strategy.max_total_exposure_pct = params.max_total_exposure_pct
            strategy.max_daily_loss_pct = params.max_daily_loss_pct
            strategy.max_drawdown_pct = params.max_drawdown_pct
            strategy.min_volatility = params.min_volatility
            strategy.max_volatility = params.max_volatility
            strategy.max_hold_periods = params.max_hold_periods

            # Fees
            strategy.maker_fee_rate = params.maker_fee_rate
            strategy.taker_fee_rate = params.taker_fee_rate
            strategy.max_spread_pct = params.max_spread_pct

            # Latency Simulation
            strategy.latency_enabled = params.latency_enabled
            strategy.execution_latency_ms = params.execution_latency_ms
            strategy.latency_jitter_ms = params.latency_jitter_ms

            # Warmup
            strategy.min_1m_bars = params.min_1m_bars
            strategy.min_5m_bars = params.min_5m_bars
            strategy.min_trades_for_signal = params.min_trades_for_signal
            strategy.min_volume_multiplier = params.min_volume_multiplier

            # Expected Value
            strategy.ev_base_probability = params.ev_base_probability
            strategy.min_expected_value = params.min_expected_value
            strategy.ev_strength_multiplier = params.ev_strength_multiplier
            strategy.ev_confidence_multiplier = params.ev_confidence_multiplier
            strategy.ev_confirmation_multiplier = params.ev_confirmation_multiplier

        # Process trades one by one, EXACTLY like backtest does
        # NOTE: This is ISOLATED from simulation - they have separate strategy instances
        #
        # Backtest flow for EACH trade:
        # 1. orderbook_dynamics.add_orderbook_snapshot() - synced to trade timestamp
        # 2. orderbook_dynamics.add_trade()
        # 3. generate_signal() with actual trade data

        signal_result = None
        last_trade_side = 'buy'  # Default

        # Pre-compute orderbook data for use with each trade
        bid_prices = [b[0] for b in request.bids] if request.bids else []
        bid_volumes = [b[1] if len(b) > 1 else 0.0 for b in request.bids] if request.bids else []
        ask_prices = [a[0] for a in request.asks] if request.asks else []
        ask_volumes = [a[1] if len(a) > 1 else 0.0 for a in request.asks] if request.asks else []

        for trade in request.trades:
            trade_timestamp = trade.get('timestamp', request.timestamp)
            trade_side = trade.get('side', 'buy')
            trade_price = trade.get('price', request.price)
            trade_quantity = trade.get('quantity', 0.0)
            last_trade_side = trade_side

            # Step 1: Add orderbook snapshot for EACH trade (matching backtest)
            if request.bids and request.asks:
                strategy.orderbook_dynamics.add_orderbook_snapshot(
                    timestamp=trade_timestamp,
                    bid_prices=bid_prices,
                    bid_volumes=bid_volumes,
                    ask_prices=ask_prices,
                    ask_volumes=ask_volumes
                )

            # Step 2: Add trade to orderbook dynamics (matching backtest)
            strategy.orderbook_dynamics.add_trade(
                timestamp=trade_timestamp,
                price=trade_price,
                quantity=trade_quantity,
                side=trade_side
            )

            # Step 3: Generate signal with actual trade data (matching backtest)
            # Note: generate_signal internally adds to volume_analyzer
            signal_result = strategy.generate_signal(
                timestamp=trade_timestamp,
                price=trade_price,
                bid=request.bid,
                ask=request.ask,
                trade_side=trade_side,
                trade_quantity=trade_quantity,  # Use ACTUAL quantity like backtest
                bid_depths=request.bids if request.bids else None,
                ask_depths=request.asks if request.asks else None
            )

        # If no trades, still generate a signal with current state
        if not request.trades:
            if request.bids and request.asks:
                strategy.orderbook_dynamics.add_orderbook_snapshot(
                    timestamp=request.timestamp,
                    bid_prices=bid_prices,
                    bid_volumes=bid_volumes,
                    ask_prices=ask_prices,
                    ask_volumes=ask_volumes
                )

            signal_result = strategy.generate_signal(
                timestamp=request.timestamp,
                price=request.price,
                bid=request.bid,
                ask=request.ask,
                trade_side='buy',
                trade_quantity=0.0,
                bid_depths=request.bids if request.bids else None,
                ask_depths=request.asks if request.asks else None
            )

        # Get component signals for display
        volume_signals = strategy.volume_analyzer.generate_signals(request.timestamp)

        # Calculate orderbook signal
        raw_ob_signal = strategy._calculate_order_book_signal(
            request.bid, request.ask, request.price,
            request.bids if request.bids else None,
            request.asks if request.asks else None,
            request.timestamp
        )

        # Get velocity direction
        velocity_data = strategy.orderbook_dynamics.get_velocity_direction(
            current_timestamp=request.timestamp,
            lookback_seconds=60.0
        )
        velocity_direction = velocity_data['direction']

        # Calculate volume signal strength
        volume_signal_strength = strategy._calculate_volume_signal_strength(volume_signals)

        # Calculate volume confirmation
        volume_confirmation = strategy._calculate_volume_confirmation(
            raw_ob_signal, volume_signals, request.price, request.timestamp
        )

        # Calculate combined score
        combined_score = strategy._weighted_average_combination_with_velocity(
            raw_ob_signal, volume_signal_strength, volume_confirmation, velocity_direction
        )

        # Determine signal
        if signal_result:
            signal_type = signal_result['signal_type'].upper()
            strength = signal_result['strength']
            confidence = signal_result['confidence']
            vetoed = signal_result.get('signal_record', {}).metadata.get('vetoed', False) if hasattr(signal_result.get('signal_record', {}), 'metadata') else False
            reason = "Signal generated"
        else:
            # No signal (HOLD)
            signal_type = 'HOLD'
            strength = abs(combined_score)
            confidence = 0.0
            vetoed = strategy._should_volume_veto(volume_signals, raw_ob_signal)

            # Determine reason with warmup status
            bars_1m = len(strategy.volume_analyzer.volume_bars.get(60, []))
            bars_5m = len(strategy.volume_analyzer.volume_bars.get(300, []))

            if bars_1m < 10 or bars_5m < 3:
                reason = f"Warmup: {bars_1m}/10 1m, {bars_5m}/3 5m bars"
            elif vetoed:
                reason = "Volume veto active"
            elif abs(combined_score) < 0.1:
                reason = "Signal too weak"
            elif volume_confirmation < strategy.min_volume_confirmation_threshold:
                reason = "Insufficient volume confirmation"
            else:
                reason = "No clear signal"

        # Store last signal
        strategy_data['last_signal'] = {
            'signal': signal_type,
            'timestamp': request.timestamp,
            'price': request.price,
        }

        # Extract additional indicator data from strategy

        # Volume indicators
        volume_surge = 0.0
        volume_imbalance = 0.0
        institutional_activity = 0.0
        large_trade_ratio = 0.0
        active_volume_signal_names = []

        # Get volume bar data if available (volume_bars is Dict[int, Deque[VolumeBar]])
        # Use 60-second bars for most indicators
        bars_60s = strategy.volume_analyzer.volume_bars.get(60, [])
        if bars_60s and len(bars_60s) > 0:
            recent_bar = bars_60s[-1]
            volume_imbalance = recent_bar.volume_imbalance

            # Calculate volume surge (current vs average)
            if len(bars_60s) > 10:
                avg_vol = sum(b.total_volume for b in list(bars_60s)[-20:-1]) / max(1, min(19, len(bars_60s) - 1))
                if avg_vol > 0:
                    volume_surge = recent_bar.total_volume / avg_vol

            # Large trade ratio
            if recent_bar.total_volume > 0:
                large_trade_ratio = recent_bar.large_trade_volume / recent_bar.total_volume

        # Extract active volume signals
        for sig in volume_signals:
            sig_name = sig.signal_type.value if hasattr(sig.signal_type, 'value') else str(sig.signal_type)
            active_volume_signal_names.append(sig_name)

            # Check for institutional activity
            if 'institutional' in sig_name.lower():
                institutional_activity = max(institutional_activity, sig.strength)

        # Orderbook indicators
        total_bid_depth = sum(b[1] if len(b) > 1 else 0.0 for b in request.bids) if request.bids else 0.0
        total_ask_depth = sum(a[1] if len(a) > 1 else 0.0 for a in request.asks) if request.asks else 0.0
        total_depth = total_bid_depth + total_ask_depth
        book_imbalance = (total_bid_depth - total_ask_depth) / total_depth if total_depth > 0 else 0.0
        spread_pct = (request.ask - request.bid) / request.bid * 100 if request.bid > 0 else 0.0

        # Get OrderBookStats for advanced indicators
        ob_stats = strategy.orderbook_dynamics.get_stats(request.timestamp)
        levels_per_minute = ob_stats.avg_levels_filled_per_minute
        price_change_per_level = ob_stats.avg_price_change_per_level_pct * 100  # Convert to percent
        upward_move_prob = ob_stats.upward_move_probability
        avg_price_move_pct = ob_stats.avg_price_change_per_minute_pct * 100  # Convert to percent

        # Volume stats from analyzer
        avg_trade_size = strategy.volume_analyzer.volume_stats.get('avg_trade_size', 0.0)
        volume_volatility = strategy.volume_analyzer.volume_stats.get('volume_volatility', 0.0)

        # Get velocity data (already have velocity_direction from earlier)
        velocity_magnitude = velocity_data.get('velocity', 0.0)
        ask_consumed = velocity_data.get('ask_consumed', 0)
        bid_consumed = velocity_data.get('bid_consumed', 0)

        # Risk metrics - calculate volatility and dynamic threshold separately
        volatility = strategy.calculate_volatility() if hasattr(strategy, 'calculate_volatility') else 0.15
        dynamic_threshold = strategy.calculate_dynamic_threshold() if hasattr(strategy, 'calculate_dynamic_threshold') else 0.15

        # Market regime and R/R ratio from orderbook dynamics
        market_regime = "normal"
        rr_ratio = 1.5  # Default
        try:
            regime_data = strategy.orderbook_dynamics.calculate_dynamic_rr_ratio(request.timestamp)
            market_regime = regime_data.get('market_regime', 'normal')
            rr_ratio = regime_data.get('rr_ratio', 1.5)
        except Exception:
            # Fallback to defaults
            pass

        return LiveSignalResponse(
            signal=signal_type,
            strength=strength,
            confidence=confidence,
            orderbook_signal=raw_ob_signal,
            volume_signal=volume_signal_strength,
            volume_confirmation=volume_confirmation,
            velocity_direction=velocity_direction,
            combined_score=combined_score,
            volume_signals_count=len(volume_signals),
            vetoed=vetoed,
            reason=reason,
            # Volume indicators
            volume_surge=volume_surge,
            volume_imbalance=volume_imbalance,
            institutional_activity=institutional_activity,
            large_trade_ratio=large_trade_ratio,
            avg_trade_size=avg_trade_size,
            volume_volatility=volume_volatility,
            # Orderbook indicators
            book_imbalance=book_imbalance,
            bid_depth=total_bid_depth,
            ask_depth=total_ask_depth,
            spread_pct=spread_pct,
            levels_per_minute=levels_per_minute,
            price_change_per_level=price_change_per_level,
            # Velocity/momentum
            velocity_magnitude=velocity_magnitude,
            ask_consumed=ask_consumed,
            bid_consumed=bid_consumed,
            # Risk metrics
            volatility=volatility,
            dynamic_threshold=dynamic_threshold,
            market_regime=market_regime,
            rr_ratio=rr_ratio,
            upward_move_prob=upward_move_prob,
            avg_price_move_pct=avg_price_move_pct,
            # Active volume signals
            active_volume_signals=active_volume_signal_names
        )

    except Exception as e:
        logger.error(f"Error generating live signal: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/reset")
async def reset_live_signal(symbol: str = "BTCUSDT"):
    """Reset the live signal strategy state for a symbol."""
    with live_strategy_lock:
        if symbol in live_strategies:
            del live_strategies[symbol]
            return {"status": "reset", "symbol": symbol}
        return {"status": "not_found", "symbol": symbol}


@router.post("/params")
async def update_live_signal_params(request: UpdateParamsRequest):
    """Update strategy parameters and optionally reset state."""
    try:
        with live_strategy_lock:
            # If strategy exists, update its parameters
            if request.symbol in live_strategies:
                strategy = live_strategies[request.symbol]['strategy']
                params = request.params

                # Volume Analyzer settings
                strategy.volume_analyzer.lookback_periods = params.lookback_periods
                strategy.volume_analyzer.volume_surge_threshold = params.volume_surge_threshold
                strategy.volume_analyzer.imbalance_threshold = params.imbalance_threshold
                strategy.volume_analyzer.institutional_threshold = params.institutional_threshold

                # Signal Generation weights and thresholds
                strategy.order_book_weight = params.ob_weight
                strategy.volume_signal_weight = params.volume_signal_weight
                strategy.volume_confirmation_weight = params.volume_confirmation_weight
                strategy.velocity_weight = params.velocity_weight
                strategy.base_threshold = params.base_threshold
                strategy.confidence_threshold = params.confidence_threshold
                strategy.min_volume_confirmation_threshold = params.min_volume_confirmation
                strategy.volume_veto_threshold = params.volume_veto_threshold

                # Dynamic Threshold settings
                strategy.use_dynamic_orderbook_threshold = params.use_dynamic_orderbook_threshold
                strategy.use_dynamic_volume_threshold = params.use_dynamic_volume_threshold
                strategy.target_volatility = params.target_volatility
                strategy.volatility_lookback = params.volatility_lookback
                strategy.min_vol_adjustment = params.min_vol_adjustment
                strategy.max_vol_adjustment = params.max_vol_adjustment

                # TP/SL Settings
                strategy.use_dynamic_tp_sl = params.use_dynamic_tp_sl
                strategy.use_dynamic_rr_ratio = params.use_dynamic_rr_ratio
                strategy.target_rr_ratio = params.target_rr_ratio
                strategy.trailing_stop_ratio = params.trailing_stop_ratio
                strategy.min_edge_pct = params.min_edge_pct
                strategy.static_stop_loss_pct = params.static_stop_loss_pct
                strategy.static_take_profit_pct = params.static_take_profit_pct
                strategy.static_trailing_stop_pct = params.static_trailing_stop_pct

                # Orderbook Dynamics settings
                strategy.orderbook_dynamics.lookback_seconds = params.ob_lookback_seconds
                strategy.orderbook_dynamics.num_levels = params.ob_num_levels
                strategy.orderbook_dynamics.min_observations = params.ob_min_observations
                strategy.orderbook_dynamics.confidence_factor = params.ob_confidence_factor
                strategy.trending_rr_ratio = params.trending_rr_ratio
                strategy.normal_rr_ratio = params.normal_rr_ratio
                strategy.ranging_rr_ratio = params.ranging_rr_ratio

                # Risk Management settings
                strategy.circuit_breaker_loss_pct = params.circuit_breaker_loss_pct
                strategy.circuit_breaker_duration = params.circuit_breaker_duration
                strategy.max_position_size_pct = params.max_position_size_pct
                strategy.max_total_exposure_pct = params.max_total_exposure_pct
                strategy.max_daily_loss_pct = params.max_daily_loss_pct
                strategy.max_drawdown_pct = params.max_drawdown_pct
                strategy.min_volatility = params.min_volatility
                strategy.max_volatility = params.max_volatility
                strategy.max_hold_periods = params.max_hold_periods

                # Fees
                strategy.maker_fee_rate = params.maker_fee_rate
                strategy.taker_fee_rate = params.taker_fee_rate
                strategy.max_spread_pct = params.max_spread_pct

                # Latency Simulation
                strategy.latency_enabled = params.latency_enabled
                strategy.execution_latency_ms = params.execution_latency_ms
                strategy.latency_jitter_ms = params.latency_jitter_ms

                # Warmup
                strategy.min_1m_bars = params.min_1m_bars
                strategy.min_5m_bars = params.min_5m_bars
                strategy.min_trades_for_signal = params.min_trades_for_signal
                strategy.min_volume_multiplier = params.min_volume_multiplier

                # Expected Value
                strategy.ev_base_probability = params.ev_base_probability
                strategy.min_expected_value = params.min_expected_value
                strategy.ev_strength_multiplier = params.ev_strength_multiplier
                strategy.ev_confidence_multiplier = params.ev_confidence_multiplier
                strategy.ev_confirmation_multiplier = params.ev_confirmation_multiplier

                return {
                    "status": "updated",
                    "symbol": request.symbol,
                    "params": params.dict()
                }
            else:
                # Strategy doesn't exist yet, it will be created with next signal request
                return {
                    "status": "pending",
                    "symbol": request.symbol,
                    "message": "Strategy will be created with parameters on next signal request"
                }
    except Exception as e:
        logger.error(f"Error updating live signal params: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/status")
async def live_signal_status():
    """Get status of live signal strategies."""
    with live_strategy_lock:
        status = {}
        for symbol, data in live_strategies.items():
            status[symbol] = {
                'created_at': data['created_at'],
                'last_signal': data['last_signal'],
                'volume_bars_count': len(data['strategy'].volume_analyzer.volume_bars),
                'trades_count': data['strategy'].volume_analyzer.trades_processed if hasattr(data['strategy'].volume_analyzer, 'trades_processed') else 0,
            }
        return {"strategies": status}
