#!/usr/bin/env python3
"""
Comprehensive Backtest Script - All Datasets with Detailed Trade Analysis
Runs backtests on all datasets from shortest to longest, saves results to CSV.

Configuration:
    All parameters are loaded from config/backtest_config.json
    You can also override parameters via command line arguments.
    
Parallel Execution:
    Use --workers N to run N backtests in parallel (default: 1 for sequential)
    Recommended: Use number of CPU cores - 1 for optimal performance
"""

import os
import sys
import glob
import re
import argparse
import pandas as pd
import numpy as np
from datetime import datetime, timedelta
from pathlib import Path
from concurrent.futures import ProcessPoolExecutor, as_completed
import multiprocessing

# Add project root to path - handle running from any directory
script_dir = Path(__file__).resolve().parent
project_root = script_dir.parent
sys.path.insert(0, str(project_root))
os.chdir(project_root)  # Change to project root

from src.backtesting.composite_signal_strategy import CompositeSignalStrategy
from config.backtest_config_manager import BacktestConfig, load_config


def parse_duration_from_filename(filename: str) -> float:
    """Extract duration in hours from filename"""
    match = re.search(r'(\d+\.?\d*)h', filename)
    if match:
        return float(match.group(1))
    return float('inf')


def calculate_strategy_metrics(trade_results: list, detailed_trades: list = None, initial_capital: float = 10000.0, baseline_pnl_pct: float = 0.0, duration_hours: float = None) -> dict:
    """Calculate comprehensive strategy metrics including long/short breakdown
    
    Args:
        trade_results: List of TradeResult objects
        detailed_trades: List of detailed trade dictionaries
        initial_capital: Initial capital for equity curve
        baseline_pnl_pct: Buy-and-hold return based on price change during backtest period
        duration_hours: Actual duration of backtest in hours (for proper Sharpe calculation)
    """
    if not trade_results:
        return {
            'total_trades': 0,
            'win_rate': 0.0,
            'total_pnl_pct': 0.0,
            'avg_pnl_pct': 0.0,
            'sharpe_ratio': 0.0,
            'sortino_ratio': 0.0,
            'max_drawdown_pct': 0.0,
            'profit_factor': 0.0,
            'avg_win_pct': 0.0,
            'avg_loss_pct': 0.0,
            'max_win_pct': 0.0,
            'max_loss_pct': 0.0,
            'avg_hold_duration': 0,
            'avg_hold_duration_seconds': 0.0,
            'win_count': 0,
            'loss_count': 0,
            'long_count': 0,
            'short_count': 0,
            'long_pnl_pct': 0.0,
            'short_pnl_pct': 0.0,
            'long_win_rate': 0.0,
            'short_win_rate': 0.0,
            'baseline_pnl_pct': baseline_pnl_pct,
            'strategy_vs_baseline': 0.0,
            'avg_volatility': 0.0,
            'min_volatility': 0.0,
            'max_volatility': 0.0,
            'avg_dynamic_threshold': 0.0
        }
    
    # Extract PnL values - kept in decimal format (0.00175 = 0.175%)
    # All _pct fields use decimal format for consistency and easier calculations
    pnl_values = [t.pnl_pct for t in trade_results]
    wins = [p for p in pnl_values if p > 0]
    losses = [p for p in pnl_values if p <= 0]
    
    # Basic metrics
    total_trades = len(trade_results)
    win_count = len(wins)
    loss_count = len(losses)
    win_rate = win_count / total_trades if total_trades > 0 else 0
    total_pnl = sum(pnl_values)
    avg_pnl = np.mean(pnl_values) if pnl_values else 0
    
    # Win/Loss metrics
    avg_win = np.mean(wins) if wins else 0
    avg_loss = np.mean(losses) if losses else 0
    max_win = max(wins) if wins else 0
    max_loss = min(losses) if losses else 0
    
    # Profit factor
    gross_profit = sum(wins) if wins else 0
    gross_loss = abs(sum(losses)) if losses else 0
    profit_factor = gross_profit / gross_loss if gross_loss > 0 else float('inf') if gross_profit > 0 else 0
    
    # Hold duration (in bars/periods)
    hold_durations = [t.hold_duration for t in trade_results]
    avg_hold = np.mean(hold_durations) if hold_durations else 0
    
    # Hold duration in seconds (from detailed_trades if available)
    avg_hold_seconds = 0.0
    if detailed_trades:
        hold_seconds_list = [t.get('hold_duration_seconds', 0) for t in detailed_trades if t.get('hold_duration_seconds') is not None]
        avg_hold_seconds = np.mean(hold_seconds_list) if hold_seconds_list else 0.0
    
    # Long/Short breakdown (from detailed_trades)
    long_count = 0
    short_count = 0
    long_pnl = 0.0
    short_pnl = 0.0
    long_wins = 0
    short_wins = 0
    
    if detailed_trades:
        for t in detailed_trades:
            if t.get('pnl_pct') is not None:
                pnl = t['pnl_pct']  # Already in decimal format (0.00175 = 0.175%)
                if t['side'] == 'long':
                    long_count += 1
                    long_pnl += pnl
                    if pnl > 0:
                        long_wins += 1
                else:
                    short_count += 1
                    short_pnl += pnl
                    if pnl > 0:
                        short_wins += 1
    
    long_win_rate = long_wins / long_count if long_count > 0 else 0.0
    short_win_rate = short_wins / short_count if short_count > 0 else 0.0
    
    # Volatility statistics (from detailed_trades)
    avg_volatility = 0.0
    min_volatility = 0.0
    max_volatility = 0.0
    avg_dynamic_threshold = 0.0
    
    if detailed_trades:
        volatility_list = [t.get('volatility', 0) for t in detailed_trades if t.get('volatility') is not None and t.get('volatility') > 0]
        threshold_list = [t.get('dynamic_threshold', 0) for t in detailed_trades if t.get('dynamic_threshold') is not None and t.get('dynamic_threshold') > 0]
        
        if volatility_list:
            avg_volatility = float(np.mean(volatility_list))
            min_volatility = float(np.min(volatility_list))
            max_volatility = float(np.max(volatility_list))
        
        if threshold_list:
            avg_dynamic_threshold = float(np.mean(threshold_list))
    
    # Equity curve for Sharpe/Sortino/Drawdown
    # pnl_values are in decimal format (0.00175 = 0.175%)
    equity = [initial_capital]
    for pnl in pnl_values:
        equity.append(equity[-1] * (1 + pnl))
    
    # Returns for Sharpe calculation
    returns = pnl_values
    
    # Sharpe Ratio (annualized)
    # Calculate actual trades per day from duration
    if duration_hours and duration_hours > 0:
        trades_per_day = total_trades / (duration_hours / 24.0)
    else:
        # Fallback: estimate from average hold duration if available
        if avg_hold_seconds > 0:
            trades_per_day = 86400 / avg_hold_seconds  # seconds per day / avg hold
        else:
            trades_per_day = 100  # Conservative fallback
    
    if len(returns) > 1 and np.std(returns) > 0:
        sharpe = (np.mean(returns) / np.std(returns)) * np.sqrt(trades_per_day * 365)
    else:
        sharpe = 0.0
    
    # Sortino Ratio (only downside deviation)
    downside_returns = [r for r in returns if r < 0]
    if len(downside_returns) > 1 and np.std(downside_returns) > 0:
        sortino = (np.mean(returns) / np.std(downside_returns)) * np.sqrt(trades_per_day * 365)
    else:
        sortino = sharpe  # Fallback to Sharpe if no downside
    
    # Maximum Drawdown (in decimal format: 0.015 = 1.5%)
    peak = equity[0]
    max_dd = 0
    for value in equity:
        if value > peak:
            peak = value
        dd = (peak - value) / peak
        if dd > max_dd:
            max_dd = dd
    
    return {
        'total_trades': total_trades,
        'win_rate': win_rate,
        'total_pnl_pct': total_pnl,
        'avg_pnl_pct': avg_pnl,
        'sharpe_ratio': sharpe,
        'sortino_ratio': sortino,
        'max_drawdown_pct': max_dd,
        'profit_factor': profit_factor,
        'avg_win_pct': avg_win,
        'avg_loss_pct': avg_loss,
        'max_win_pct': max_win,
        'max_loss_pct': max_loss,
        'avg_hold_duration': avg_hold,
        'avg_hold_duration_seconds': avg_hold_seconds,
        'win_count': win_count,
        'loss_count': loss_count,
        'long_count': long_count,
        'short_count': short_count,
        'long_pnl_pct': long_pnl,
        'short_pnl_pct': short_pnl,
        'long_win_rate': long_win_rate,
        'short_win_rate': short_win_rate,
        'final_equity': equity[-1] if equity else initial_capital,
        'baseline_pnl_pct': baseline_pnl_pct,
        'strategy_vs_baseline': total_pnl - baseline_pnl_pct,  # Positive means strategy outperforms buy-and-hold
        'avg_volatility': avg_volatility,
        'min_volatility': min_volatility,
        'max_volatility': max_volatility,
        'avg_dynamic_threshold': avg_dynamic_threshold
    }


def load_backtest_data(data_file: str) -> dict:
    """Load and parse backtest data from an HDF5 file.
    
    This function extracts data loading so it can be cached and reused
    across multiple optimization trials instead of re-reading disk each time.
    
    Args:
        data_file: Path to HDF5 data file
        
    Returns:
        dict with 'trades_df', 'ob_df', 'ob_timestamps' keys
    """
    import h5py
    
    with h5py.File(data_file, 'r') as f:
        # Load trades - handle different file formats
        trades_grp = f['trades']
        
        if isinstance(trades_grp, h5py.Group) and 'data' in trades_grp:
            trades_data = trades_grp['data'][:]
            trades_df = pd.DataFrame({
                'timestamp': trades_data['timestamp'],
                'price': trades_data['price'],
                'quantity': trades_data['quantity'],
                'side': [s.decode() if isinstance(s, bytes) else s for s in trades_data['side']]
            })
        elif hasattr(trades_grp, 'dtype') and trades_grp.dtype.names:
            trades_data = trades_grp[:]
            trades_df = pd.DataFrame({
                'timestamp': trades_data['timestamp'],
                'price': trades_data['price'],
                'quantity': trades_data['quantity'],
                'side': [s.decode() if isinstance(s, bytes) else s for s in trades_data['side']]
            })
        else:
            trades_df = pd.DataFrame({
                'timestamp': trades_grp['timestamp'][:],
                'price': trades_grp['price'][:],
                'quantity': trades_grp['quantity'][:],
                'side': [s.decode() if isinstance(s, bytes) else s for s in trades_grp['side'][:]]
            })
        
        # Load orderbook - handle different file formats
        ob_grp = f['orderbook']
        
        if isinstance(ob_grp, h5py.Group) and 'data' in ob_grp:
            ob_data = ob_grp['data'][:]
            ob_df = pd.DataFrame({
                'timestamp': ob_data['timestamp'],
                'bids': list(ob_data['bids']),
                'asks': list(ob_data['asks'])
            })
        elif isinstance(ob_grp, h5py.Group) and 'bid_prices' in ob_grp:
            timestamps = ob_grp['timestamp'][:]
            bid_prices = ob_grp['bid_prices'][:]
            bid_volumes = ob_grp['bid_volumes'][:]
            ask_prices = ob_grp['ask_prices'][:]
            ask_volumes = ob_grp['ask_volumes'][:]
            
            bids_combined = []
            asks_combined = []
            for i in range(len(timestamps)):
                bids_combined.append(list(zip(bid_prices[i], bid_volumes[i])))
                asks_combined.append(list(zip(ask_prices[i], ask_volumes[i])))
            
            ob_df = pd.DataFrame({
                'timestamp': timestamps,
                'bids': bids_combined,
                'asks': asks_combined
            })
        elif isinstance(ob_grp, h5py.Group) and 'bids' in ob_grp:
            ob_df = pd.DataFrame({
                'timestamp': ob_grp['timestamp'][:],
                'bids': list(ob_grp['bids'][:]),
                'asks': list(ob_grp['asks'][:])
            })
        else:
            ob_data = ob_grp[:]
            ob_df = pd.DataFrame({
                'timestamp': ob_data['timestamp'],
                'bids': list(ob_data['bids']),
                'asks': list(ob_data['asks'])
            })
    
    # Create time index for orderbook lookup
    ob_df = ob_df.sort_values('timestamp').reset_index(drop=True)
    ob_timestamps = ob_df['timestamp'].values
    
    return {
        'trades_df': trades_df,
        'ob_df': ob_df,
        'ob_timestamps': ob_timestamps,
    }


def run_backtest(data_file: str, strategy: CompositeSignalStrategy, **kwargs) -> tuple:
    """Run backtest on a single data file, return trades and metrics.
    
    Uses the same approach as quick_backtest_single.py - directly call generate_signal()
    for each trade and check against a fixed 0.3 threshold.
    
    Args:
        data_file: Path to HDF5 data file
        strategy: CompositeSignalStrategy instance
        **kwargs: Additional parameters:
            - confidence_threshold: Minimum confidence to enter trade (default: 0.2)
            - use_latency_simulation: Enable latency simulation (default: False)
            - execution_latency_ms: Base execution latency in ms (default: 100)
            - latency_jitter_ms: Random jitter +/- in ms (default: 50)
            - preloaded_data: Dict from load_backtest_data() to skip H5 re-read
    """
    import random
    import time as _time
    _t0_run = _time.perf_counter()
    
    # Use preloaded data if provided (optimization mode), otherwise load from disk
    preloaded = kwargs.pop('preloaded_data', None)
    if preloaded is not None:
        trades_df = preloaded['trades_df']
        ob_df = preloaded['ob_df']
        ob_timestamps = preloaded['ob_timestamps']
        print(f"\n  Using preloaded data: {len(trades_df):,} trades, {len(ob_df):,} OB snapshots")
    else:
        import h5py
        print(f"\nLoading: {data_file}")
        loaded = load_backtest_data(data_file)
        trades_df = loaded['trades_df']
        ob_df = loaded['ob_df']
        ob_timestamps = loaded['ob_timestamps']
        print(f"  Trades: {len(trades_df):,}, Orderbook snapshots: {len(ob_df):,}")
    
    # Reset strategy
    strategy.reset()
    
    # Pre-extract numpy arrays for fast iteration (avoid iterrows overhead)
    _timestamps = trades_df['timestamp'].values
    _prices = trades_df['price'].values
    _quantities = trades_df['quantity'].values
    _sides = trades_df['side'].values
    _n_trades = len(trades_df)
    
    # Pre-extract orderbook bids/asks as Python lists for fast indexed access
    _ob_bids = ob_df['bids'].values  # array of list-of-tuples
    _ob_asks = ob_df['asks'].values
    
    # ========================================================================
    # PRE-WARM PHASE: Build up volume bars before trading
    # Ensures 10+ 1-minute bars and 3+ 5-minute bars exist before trading
    # ========================================================================
    print("  Pre-warming VolumeAnalyzer...")
    warmup_trades = 0
    current_ob_idx = 0
    _prev_ob_idx_warmup = -1
    
    for _i in range(_n_trades):
        timestamp = float(_timestamps[_i])
        price = float(_prices[_i])
        quantity = float(_quantities[_i])
        side = str(_sides[_i])
        warmup_trades += 1
        
        # Add trade to volume analyzer (no trading during warmup)
        strategy.volume_analyzer.add_trade(timestamp, side, price, quantity)
        
        # Also feed to OrderBookDynamics during warmup
        while current_ob_idx < len(ob_timestamps) - 1 and ob_timestamps[current_ob_idx + 1] <= timestamp:
            current_ob_idx += 1
        
        # Only parse and feed OB data when snapshot changes
        if current_ob_idx != _prev_ob_idx_warmup:
            _prev_ob_idx_warmup = current_ob_idx
            bids = _ob_bids[current_ob_idx]
            asks = _ob_asks[current_ob_idx]
            
            if len(bids) > 0:
                first_bid = bids[0]
                if isinstance(first_bid, (tuple, list, np.ndarray)) and len(first_bid) >= 2:
                    bid_depths = [[float(b[0]), float(b[1])] for b in bids[:20]]
                    ask_depths = [[float(a[0]), float(a[1])] for a in asks[:20]]
                else:
                    bid_depths = [[float(bids[i]), float(bids[i + 1])] for i in range(0, min(len(bids), 40), 2)]
                    ask_depths = [[float(asks[i]), float(asks[i + 1])] for i in range(0, min(len(asks), 40), 2)]
                
                if bid_depths and ask_depths:
                    bid_prices = [d[0] for d in bid_depths]
                    bid_volumes = [d[1] for d in bid_depths]
                    ask_prices = [d[0] for d in ask_depths]
                    ask_volumes = [d[1] for d in ask_depths]
                    strategy.orderbook_dynamics.add_orderbook_snapshot(
                        timestamp, bid_prices, bid_volumes, ask_prices, ask_volumes
                    )
            
            # Always feed trades to OB dynamics
            strategy.orderbook_dynamics.add_trade(timestamp, price, quantity, side)
        else:
            # OB unchanged but still feed individual trades to dynamics
            strategy.orderbook_dynamics.add_trade(timestamp, price, quantity, side)
        
        # Check if we have enough bars (use warmup config from kwargs)
        min_1m_bars = kwargs.get('min_1m_bars', 10)
        min_5m_bars = kwargs.get('min_5m_bars', 3)
        bars_1m = len(strategy.volume_analyzer.volume_bars[60])
        bars_5m = len(strategy.volume_analyzer.volume_bars[300])
        
        if bars_1m >= min_1m_bars and bars_5m >= min_5m_bars:
            break
    
    print(f"  Warmup complete: {warmup_trades:,} trades, {bars_1m} 1m-bars, {bars_5m} 5m-bars")
    
    # Get the index where warmup ended
    warmup_end_idx = warmup_trades
    
    # ========================================================================
    # TRADING PHASE: Normal backtest with signal generation and trading
    # ========================================================================
    
    # Track detailed trade info
    detailed_trades = []
    trade_number = 0
    trades_processed = 0
    
    # Track last orderbook index used for entry - prevents re-entry on same OB snapshot
    # Since orderbook snapshots are 1 second apart, this ensures minimum ~1 second between trades
    last_entry_ob_idx = -1
    
    # Confidence threshold only - strength threshold is handled internally by strategy
    # via calculate_dynamic_threshold() which adjusts based on volatility (0.5x to 2.0x base)
    # This matches live trading behavior in composite_signal_bot.py
    # Note: confidence_threshold is now passed as a parameter to run_backtest()
    confidence_threshold = kwargs.get('confidence_threshold', 0.2)
    
    # ==========================================================================
    # LATENCY SIMULATION SETUP
    # ==========================================================================
    # Simulates realistic execution delay between signal and fill
    use_latency_simulation = kwargs.get('use_latency_simulation', False)
    execution_latency_ms = kwargs.get('execution_latency_ms', 100)
    latency_jitter_ms = kwargs.get('latency_jitter_ms', 50)
    
    # Pending orders queue: list of (fill_timestamp, signal_data, entry_price_at_signal)
    pending_orders = []
    latency_stats = {'total_orders': 0, 'avg_slippage_pct': 0.0, 'slippage_list': []}
    
    # Pre-index trades by timestamp for efficient lookback during latency fill
    # Reuse pre-extracted arrays
    all_timestamps = _timestamps
    all_prices = _prices
    
    def get_fill_price_after_latency(signal_timestamp: float, latency_seconds: float, 
                                      signal_side: str, signal_price: float) -> tuple:
        """
        Find the fill price after latency delay.
        
        For buy orders: fill at first ask price after latency
        For sell orders: fill at first bid price after latency
        
        Returns: (fill_price, actual_fill_timestamp, slippage_pct)
        """
        target_time = signal_timestamp + latency_seconds
        
        # Find the first trade at or after target_time
        # Use binary search for efficiency
        fill_idx = np.searchsorted(all_timestamps, target_time, side='left')
        
        if fill_idx >= len(all_timestamps):
            # No trades after target time, use last available price
            fill_idx = len(all_timestamps) - 1
        
        fill_price = all_prices[fill_idx]
        fill_timestamp = all_timestamps[fill_idx]
        
        # Calculate slippage (negative = favorable, positive = unfavorable)
        if signal_side == 'buy':
            # For buys, slippage is positive if we pay more than signal price
            slippage_pct = (fill_price - signal_price) / signal_price
        else:
            # For sells, slippage is positive if we receive less than signal price
            slippage_pct = (signal_price - fill_price) / signal_price
        
        return fill_price, fill_timestamp, slippage_pct
    
    # Process remaining trades (after warmup)
    # Reset orderbook index for trading phase
    current_ob_idx = 0
    
    # ── Pre-parse ALL orderbook snapshots once (avoids per-tick list comprehensions) ──
    import time as _time_mod
    print(f"  Pre-parsing {len(ob_timestamps)} OB snapshots...", flush=True)
    _t_ob_parse_start = _time_mod.perf_counter()
    _n_ob = len(ob_timestamps)
    _parsed_bid_depths = [None] * _n_ob
    _parsed_ask_depths = [None] * _n_ob
    _parsed_best_bids = np.empty(_n_ob, dtype=np.float64)
    _parsed_best_asks = np.empty(_n_ob, dtype=np.float64)
    _parsed_bid_prices = [None] * _n_ob
    _parsed_bid_volumes = [None] * _n_ob
    _parsed_ask_prices = [None] * _n_ob
    _parsed_ask_volumes = [None] * _n_ob
    
    for _ob_i in range(_n_ob):
        _bids = _ob_bids[_ob_i]
        _asks = _ob_asks[_ob_i]
        if len(_bids) > 0:
            _first = _bids[0]
            if isinstance(_first, (tuple, list, np.ndarray)) and len(_first) >= 2:
                _bd = [[float(b[0]), float(b[1])] for b in _bids[:20]]
                _ad = [[float(a[0]), float(a[1])] for a in _asks[:20]]
            else:
                _bd = [[float(_bids[j]), float(_bids[j + 1])] for j in range(0, min(len(_bids), 40), 2)]
                _ad = [[float(_asks[j]), float(_asks[j + 1])] for j in range(0, min(len(_asks), 40), 2)]
        else:
            _bd = []
            _ad = []
        _parsed_bid_depths[_ob_i] = _bd
        _parsed_ask_depths[_ob_i] = _ad
        _parsed_best_bids[_ob_i] = _bd[0][0] if _bd else 0.0
        _parsed_best_asks[_ob_i] = _ad[0][0] if _ad else 0.0
        if _bd and _ad:
            _parsed_bid_prices[_ob_i] = [d[0] for d in _bd]
            _parsed_bid_volumes[_ob_i] = [d[1] for d in _bd]
            _parsed_ask_prices[_ob_i] = [d[0] for d in _ad]
            _parsed_ask_volumes[_ob_i] = [d[1] for d in _ad]
    
    _prev_ob_idx = -1  # Track when OB snapshot changes
    _t_ob_parse_end = _time_mod.perf_counter()
    print(f"  OB pre-parsing done in {_t_ob_parse_end - _t_ob_parse_start:.2f}s", flush=True)
    print(f"  Starting trading loop with {_n_trades - warmup_end_idx:,} trades...", flush=True)
    
    for _i in range(warmup_end_idx, _n_trades):
        timestamp = float(_timestamps[_i])
        price = float(_prices[_i])
        quantity = float(_quantities[_i])
        side = str(_sides[_i])
        trades_processed += 1
        
        # Progress indicator
        if trades_processed % 10000 == 0:
            print(f"  Processed {trades_processed:,} trades... ({_time_mod.perf_counter() - _t_ob_parse_end:.1f}s)", flush=True)
        
        # Find matching orderbook snapshot
        while current_ob_idx < len(ob_timestamps) - 1 and ob_timestamps[current_ob_idx + 1] <= timestamp:
            current_ob_idx += 1
        
        # Use pre-parsed depths (no per-tick list comprehensions)
        bid_depths = _parsed_bid_depths[current_ob_idx]
        ask_depths = _parsed_ask_depths[current_ob_idx]
        best_bid = _parsed_best_bids[current_ob_idx] if _parsed_best_bids[current_ob_idx] > 0 else price * 0.9999
        best_ask = _parsed_best_asks[current_ob_idx] if _parsed_best_asks[current_ob_idx] > 0 else price * 1.0001
        
        # Feed to OrderBookDynamics only when OB snapshot changes (not every tick)
        if current_ob_idx != _prev_ob_idx:
            _prev_ob_idx = current_ob_idx
            if _parsed_bid_prices[current_ob_idx] is not None:
                strategy.orderbook_dynamics.add_orderbook_snapshot(
                    timestamp, _parsed_bid_prices[current_ob_idx], _parsed_bid_volumes[current_ob_idx],
                    _parsed_ask_prices[current_ob_idx], _parsed_ask_volumes[current_ob_idx]
                )
        # Always feed individual trades to OB dynamics
        if bid_depths and ask_depths:
            strategy.orderbook_dynamics.add_trade(timestamp, price, quantity, side)
        
        # Check exit conditions first if we have a position
        if strategy.current_position is not None:
            # CRITICAL: Skip exit checks until current timestamp is >= entry timestamp
            # This handles the case where latency simulation places entry_timestamp in the future
            if timestamp < strategy.entry_time:
                continue  # Skip this tick - we haven't "entered" yet from market's perspective
            
            # Minimum hold time: Since orderbook snapshots are 1 second apart,
            # we should hold for at least 1 second before checking exit conditions.
            # This matches the signal generation frequency and prevents unrealistic instant exits.
            min_hold_seconds = 1.0
            hold_time = timestamp - strategy.entry_time
            if hold_time < min_hold_seconds:
                continue  # Haven't held long enough yet
            
            strategy.hold_periods += 1
            
            # Track high/low for trailing stop
            if price > strategy.highest_price_since_entry:
                strategy.highest_price_since_entry = price
            if price < strategy.lowest_price_since_entry:
                strategy.lowest_price_since_entry = price
            
            # Use trade price for exit checking (matches Jan 30 behavior)
            exit_price = price
            exit_reason, outcome, pnl_pct = strategy.check_exit_conditions(exit_price, strategy.current_position)
            
            if exit_reason:
                # Record trade result using correct TradeResult fields
                from src.backtesting.composite_signal_strategy import TradeResult
                trade_result = TradeResult(
                    signal_record=strategy.current_signal_record if hasattr(strategy, 'current_signal_record') else None,
                    exit_price=exit_price,
                    exit_timestamp=timestamp,
                    outcome=outcome,
                    pnl_pct=pnl_pct,
                    hold_duration=strategy.hold_periods
                )
                strategy.trade_results.append(trade_result)
                
                # Update capital
                strategy.current_capital *= (1 + pnl_pct)
                if strategy.current_capital > strategy.peak_capital:
                    strategy.peak_capital = strategy.current_capital
                
                # Find the matching open trade and update it
                for t in reversed(detailed_trades):
                    if t['exit_price'] is None:
                        t['exit_price'] = exit_price  # Use realistic exit price
                        t['exit_timestamp'] = timestamp
                        t['exit_reason'] = exit_reason
                        t['pnl_pct'] = pnl_pct  # Store in decimal format (0.00175 = 0.175%)
                        t['hold_duration'] = strategy.hold_periods
                        # Calculate hold duration in seconds
                        t['hold_duration_seconds'] = timestamp - t['entry_timestamp']
                        break
                
                # Reset position
                strategy.current_position = None
                strategy.entry_price = 0.0
                strategy.hold_periods = 0
        
        # Try to enter position if not in one
        if strategy.current_position is None:
            # Orderbook-based cooldown: Don't re-enter on the same orderbook snapshot
            # Since OB snapshots are 1 second apart, this ensures minimum ~1s between trades
            if current_ob_idx <= last_entry_ob_idx:
                continue  # Still on same or earlier OB snapshot, wait for new data
            
            # Check spread first
            spread_pct = (best_ask - best_bid) / best_bid if best_bid > 0 else 0
            if spread_pct > strategy.max_spread_pct:
                continue
            
            signal = strategy.generate_signal(
                timestamp=timestamp,
                price=price,
                bid=best_bid,
                ask=best_ask,
                trade_side=side,
                trade_quantity=quantity,
                bid_depths=bid_depths,
                ask_depths=ask_depths
            )
            
            # Strategy's generate_signal() returns None if signal is too weak (via internal dynamic threshold)
            # We only check confidence threshold here, as strength filtering is already done inside the strategy
            if signal and signal['confidence'] > confidence_threshold:
                # Get OB dynamics stats
                ob_stats = strategy.orderbook_dynamics.get_stats(timestamp)
                velocity_data = strategy.orderbook_dynamics.get_velocity_direction(timestamp)
                
                # Calculate dynamic TP/SL
                dynamic_levels = strategy.set_trade_tp_sl(best_bid, best_ask, timestamp)
                
                # ==========================================================
                # LATENCY SIMULATION: Calculate realistic fill price
                # ==========================================================
                signal_side = 'long' if signal['signal_type'] == 'buy' else 'short'
                signal_price = price  # Price at signal generation
                
                if use_latency_simulation:
                    # Calculate random latency with jitter
                    actual_latency_ms = execution_latency_ms + random.uniform(-latency_jitter_ms, latency_jitter_ms)
                    actual_latency_ms = max(1, actual_latency_ms)  # Minimum 1ms
                    latency_seconds = actual_latency_ms / 1000.0
                    
                    # Get fill price after latency
                    fill_price, fill_timestamp, slippage_pct = get_fill_price_after_latency(
                        timestamp, latency_seconds, signal_side, signal_price
                    )
                    
                    # Track latency statistics
                    latency_stats['total_orders'] += 1
                    latency_stats['slippage_list'].append(slippage_pct)
                    
                    # Use fill price as entry price
                    entry_price = fill_price
                    entry_timestamp = fill_timestamp
                else:
                    # No latency simulation - use realistic fill price (bid/ask)
                    # Long: buy at ask, Short: sell at bid
                    if signal_side == 'long':
                        entry_price = best_ask  # Buy at ask
                    else:
                        entry_price = best_bid  # Sell at bid
                    entry_timestamp = timestamp
                    slippage_pct = 0.0
                
                # Enter position with (possibly adjusted) entry price
                trade_number += 1
                strategy.current_position = signal_side
                strategy.entry_price = entry_price
                strategy.entry_time = entry_timestamp
                strategy.hold_periods = 0
                strategy.highest_price_since_entry = entry_price
                strategy.lowest_price_since_entry = entry_price
                strategy.current_signal_record = signal.get('signal_record')
                
                # Record the orderbook index used for this entry
                # This prevents re-entry on the same orderbook snapshot
                last_entry_ob_idx = current_ob_idx
                
                # Record detailed trade info
                signal_record = signal.get('signal_record')
                
                # Extract 6 volume signal types from volume analyzer's recent signals
                volume_signals = strategy.volume_analyzer.recent_signals
                vol_surge_bullish = 0.0
                vol_surge_bearish = 0.0
                vol_imbalance_buy = 0.0
                vol_imbalance_sell = 0.0
                institutional_buying = 0.0
                institutional_selling = 0.0
                accumulation = 0.0
                distribution = 0.0
                vol_breakout = 0.0
                vol_exhaustion = 0.0
                
                for vs in volume_signals:
                    sig_name = vs.signal_type.value if hasattr(vs.signal_type, 'value') else str(vs.signal_type)
                    if 'bullish_volume_surge' in sig_name:
                        vol_surge_bullish = max(vol_surge_bullish, vs.strength * vs.confidence)
                    elif 'bearish_volume_surge' in sig_name:
                        vol_surge_bearish = max(vol_surge_bearish, vs.strength * vs.confidence)
                    elif 'volume_imbalance_buy' in sig_name:
                        vol_imbalance_buy = max(vol_imbalance_buy, vs.strength * vs.confidence)
                    elif 'volume_imbalance_sell' in sig_name:
                        vol_imbalance_sell = max(vol_imbalance_sell, vs.strength * vs.confidence)
                    elif 'institutional_buying' in sig_name:
                        institutional_buying = max(institutional_buying, vs.strength * vs.confidence)
                    elif 'institutional_selling' in sig_name:
                        institutional_selling = max(institutional_selling, vs.strength * vs.confidence)
                    elif 'accumulation' in sig_name:
                        accumulation = max(accumulation, vs.strength * vs.confidence)
                    elif 'distribution' in sig_name:
                        distribution = max(distribution, vs.strength * vs.confidence)
                    elif 'breakout' in sig_name:
                        vol_breakout = max(vol_breakout, vs.strength * vs.confidence)
                    elif 'exhaustion' in sig_name:
                        vol_exhaustion = max(vol_exhaustion, vs.strength * vs.confidence)
                
                # Get current volatility and dynamic threshold
                current_volatility = strategy.calculate_volatility()
                dynamic_threshold = strategy.calculate_dynamic_threshold()
                
                detailed_trades.append({
                    'trade_number': trade_number,
                    'entry_timestamp': entry_timestamp,  # Raw timestamp for duration calculation (may differ from signal time with latency)
                    'signal_timestamp': timestamp,  # Original signal generation time
                    'timestamp': datetime.fromtimestamp(entry_timestamp).strftime('%Y-%m-%d %H:%M:%S'),
                    'side': strategy.current_position,
                    'signal_price': signal_price,  # Price at signal generation
                    'entry_price': entry_price,  # Actual fill price (after latency)
                    'entry_slippage_pct': slippage_pct,  # Slippage in decimal format (0.001 = 0.1%)
                    'position_size': signal.get('position_size', 1.0) * signal['confidence'],
                    'take_profit_pct': strategy.take_profit_pct,  # Decimal format (0.00175 = 0.175%)
                    'stop_loss_pct': strategy.stop_loss_pct,  # Decimal format
                    'trailing_stop_pct': strategy.trailing_stop_pct,  # Decimal format
                    'ob_observations': ob_stats.num_observations,
                    # Signal components
                    'order_book_signal': signal_record.order_book_signal if signal_record else 0,
                    'volume_signal': signal_record.volume_signal if signal_record else 0,
                    'volume_confirmation': signal_record.volume_confirmation if signal_record else 0,
                    'combined_strength': signal_record.signal_strength if signal_record else signal['strength'],
                    'confidence': signal_record.signal_confidence if signal_record else signal['confidence'],
                    # Dynamic threshold and volatility
                    'dynamic_threshold': dynamic_threshold,
                    'volatility': current_volatility,
                    'volume_penalty': signal_record.metadata.get('volume_penalty', 1.0) if signal_record and signal_record.metadata else 1.0,
                    'spread_pct': signal_record.metadata.get('spread_pct', 0.0) if signal_record and signal_record.metadata else spread_pct,
                    'volume_signals_count': signal_record.volume_signals_count if signal_record else 0,
                    'risk_level': strategy.risk_level,
                    # 6 Volume Signal Types (strength * confidence for each)
                    'vol_surge_bullish': vol_surge_bullish,
                    'vol_surge_bearish': vol_surge_bearish,
                    'vol_imbalance_buy': vol_imbalance_buy,
                    'vol_imbalance_sell': vol_imbalance_sell,
                    'institutional_buying': institutional_buying,
                    'institutional_selling': institutional_selling,
                    'accumulation': accumulation,
                    'distribution': distribution,
                    'vol_breakout': vol_breakout,
                    'vol_exhaustion': vol_exhaustion,
                    # OB Dynamics
                    'avg_levels_filled_per_min': ob_stats.avg_levels_filled_per_minute,
                    'avg_price_per_level_pct': ob_stats.avg_price_change_per_level_pct,
                    'velocity_direction': velocity_data['direction'],
                    'velocity_ask_consumed': velocity_data['ask_consumed'],
                    'velocity_bid_consumed': velocity_data['bid_consumed'],
                    'velocity_total': velocity_data['total_consumed'],
                    # Market regime and dynamic R:R
                    'market_regime': dynamic_levels.get('market_regime', 'unknown'),
                    'dynamic_rr_ratio': dynamic_levels.get('dynamic_rr_ratio', 2.0),
                    # TP/SL source
                    'tp_sl_source': dynamic_levels.get('source', 'static'),
                    'tp_sl_confidence': dynamic_levels.get('confidence', 'low'),
                    # Exit info (filled later)
                    'exit_price': None,
                    'exit_timestamp': None,
                    'exit_reason': None,
                    'pnl_pct': None,
                    'hold_duration': None,
                    'hold_duration_seconds': None
                })
    
    _t1_run = _time.perf_counter()
    print(f"  Total trades processed: {trades_processed:,}  ({_t1_run - _t0_run:.1f}s elapsed)")
    
    # Calculate baseline PnL (buy-and-hold) based on price change during the backtest period
    # Stored in decimal format (0.01 = 1%) for consistency with other _pct fields
    first_price = trades_df['price'].iloc[0]
    last_price = trades_df['price'].iloc[-1]
    baseline_pnl_pct = (last_price - first_price) / first_price if first_price > 0 else 0.0
    print(f"  Baseline (Buy & Hold): First price={first_price:.4f}, Last price={last_price:.4f}, Return={baseline_pnl_pct:.4%}")
    
    # Print latency simulation statistics if enabled
    if use_latency_simulation and latency_stats['total_orders'] > 0:
        avg_slippage = np.mean(latency_stats['slippage_list']) if latency_stats['slippage_list'] else 0
        max_slippage = max(latency_stats['slippage_list']) if latency_stats['slippage_list'] else 0
        min_slippage = min(latency_stats['slippage_list']) if latency_stats['slippage_list'] else 0
        print(f"  Latency Simulation Stats:")
        print(f"    Orders with latency: {latency_stats['total_orders']}")
        print(f"    Avg entry slippage: {avg_slippage*100:.4f}%")
        print(f"    Max unfavorable slippage: {max_slippage*100:.4f}%")
        print(f"    Max favorable slippage: {min_slippage*100:.4f}%")
    
    # Calculate duration in hours from actual trade timestamps
    first_timestamp = trades_df['timestamp'].iloc[0]
    last_timestamp = trades_df['timestamp'].iloc[-1]
    actual_duration_hours = (last_timestamp - first_timestamp) / 3600.0
    
    # Calculate metrics (pass detailed_trades for long/short breakdown and hold duration in seconds)
    metrics = calculate_strategy_metrics(
        strategy.trade_results, 
        detailed_trades, 
        strategy.initial_capital, 
        baseline_pnl_pct,
        duration_hours=actual_duration_hours
    )
    
    return detailed_trades, metrics, strategy


def parse_args():
    """Parse command line arguments"""
    parser = argparse.ArgumentParser(
        description='Run comprehensive backtest on all datasets',
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    
    # Config file
    parser.add_argument('--config', '-c', type=str, default='config/backtest_config.json',
                        help='Path to configuration file')
    
    # Data directory
    parser.add_argument('--data-dir', '-d', type=str, default='data/backtesting_sets',
                        help='Directory containing HDF5 backtest files')
    
    # Override common parameters via command line
    parser.add_argument('--base-threshold', type=float, default=None,
                        help='Override signal base threshold')
    parser.add_argument('--confidence-threshold', type=float, default=None,
                        help='Override confidence threshold')
    parser.add_argument('--volume-surge-threshold', type=float, default=None,
                        help='Override volume surge threshold')
    parser.add_argument('--imbalance-threshold', type=float, default=None,
                        help='Override imbalance threshold')
    parser.add_argument('--no-latency', action='store_true',
                        help='Disable latency simulation')
    parser.add_argument('--latency-ms', type=int, default=None,
                        help='Override execution latency in ms')
    
    # Output options
    parser.add_argument('--output-dir', '-o', type=str, default='results',
                        help='Output directory for results')
    parser.add_argument('--quiet', '-q', action='store_true',
                        help='Reduce output verbosity')
    
    # Parallel execution
    parser.add_argument('--workers', '-w', type=int, default=1,
                        help='Number of parallel workers (default: 1 for sequential, use -1 for all CPU cores)')

    # Reproducibility
    parser.add_argument('--seed', type=int, default=None,
                        help='Random seed for deterministic latency simulation (default: None for random)')

    return parser.parse_args()


def create_strategy_from_config(config):
    """Create a fresh CompositeSignalStrategy instance from config.

    This is used by parallel workers to create independent strategy instances.
    """
    from src.backtesting.composite_signal_strategy import CompositeSignalStrategy
    return CompositeSignalStrategy.from_config(config)


def run_single_backtest_worker(args_tuple):
    """Worker function for parallel backtest execution.
    
    This function is called by ProcessPoolExecutor for each dataset.
    It creates its own strategy instance and runs the backtest independently.
    
    Args:
        args_tuple: Tuple of (data_file_path, config_path, backtest_kwargs, worker_id)
        
    Returns:
        Tuple of (filename, trades_list, metrics_dict, error_message)
    """
    data_file_path, config_path, backtest_kwargs, worker_id = args_tuple
    
    # Import inside worker to avoid pickling issues
    import os
    import sys
    from pathlib import Path
    
    # Set up paths for worker process
    script_dir = Path(__file__).resolve().parent
    project_root = script_dir.parent
    sys.path.insert(0, str(project_root))
    os.chdir(project_root)
    
    from config.backtest_config_manager import load_config
    
    filename = Path(data_file_path).name
    duration = parse_duration_from_filename(filename)
    
    try:
        # Load config in worker process
        config = load_config(config_path)
        
        # Create fresh strategy instance for this worker
        strategy = create_strategy_from_config(config)
        
        # Extract kwargs
        confidence_threshold = backtest_kwargs.get('confidence_threshold', 0.2)
        use_latency_simulation = backtest_kwargs.get('use_latency_simulation', False)
        execution_latency_ms = backtest_kwargs.get('execution_latency_ms', 100)
        latency_jitter_ms = backtest_kwargs.get('latency_jitter_ms', 50)
        min_1m_bars = backtest_kwargs.get('min_1m_bars', 10)
        min_5m_bars = backtest_kwargs.get('min_5m_bars', 3)
        quiet = backtest_kwargs.get('quiet', False)
        
        if not quiet:
            print(f"[Worker {worker_id}] Processing: {filename} ({duration}h)")
        
        # Run backtest
        trades, metrics, strat = run_backtest(
            data_file_path, 
            strategy,
            confidence_threshold=confidence_threshold,
            use_latency_simulation=use_latency_simulation,
            execution_latency_ms=execution_latency_ms,
            latency_jitter_ms=latency_jitter_ms,
            min_1m_bars=min_1m_bars,
            min_5m_bars=min_5m_bars
        )
        
        # Add dataset info to trades
        for t in trades:
            t['dataset'] = filename
            t['duration_hours'] = duration
        
        # Add dataset info to metrics
        metrics['dataset'] = filename
        metrics['duration_hours'] = duration
        
        if not quiet:
            print(f"[Worker {worker_id}] Completed: {filename} - {metrics['total_trades']} trades, "
                  f"PnL: {metrics['total_pnl_pct']:.4%}, WinRate: {metrics['win_rate']:.1%}")
        
        return (filename, trades, metrics, None)
        
    except Exception as e:
        import traceback
        error_msg = f"Error processing {filename}: {e}\n{traceback.format_exc()}"
        print(f"[Worker {worker_id}] {error_msg}")
        return (filename, [], None, error_msg)


def generate_backtest_analysis_json(
    metrics_file: Path,
    trades_file: Path,
    config: BacktestConfig,
    output_file: Path = None
) -> dict:
    """
    Generate comprehensive pre-computed analysis JSON for backtest results.
    
    This creates a JSON file containing all the analysis that would otherwise
    be computed on-the-fly by the server, enabling fast page loads.
    
    Args:
        metrics_file: Path to backtest_metrics CSV file
        trades_file: Path to backtest_trades CSV file
        config: BacktestConfig used for this backtest
        output_file: Path for output JSON (default: derived from metrics_file)
    
    Returns:
        dict: The complete analysis data structure
    """
    import json
    
    if output_file is None:
        # Derive from metrics file: backtest_metrics_... -> backtest_analysis_...
        output_file = metrics_file.parent / metrics_file.name.replace('backtest_metrics_', 'backtest_analysis_').replace('.csv', '.json')
    
    print(f"\n📊 Generating pre-computed analysis JSON...")
    
    # Helper functions
    def safe_val(val, default=0):
        try:
            if hasattr(val, 'mean'):
                val = val.mean()
            if pd.isna(val) or np.isinf(val):
                return default
            return float(val)
        except:
            return default
    
    def safe_pct(val, default=0):
        return round(safe_val(val, default) * 100, 2)
    
    # Load data
    metrics_df = pd.read_csv(metrics_file)
    metrics_df = metrics_df.replace([np.inf, -np.inf], np.nan)
    
    trades_df = pd.read_csv(trades_file) if trades_file.exists() else pd.DataFrame()
    if len(trades_df) > 0:
        trades_df = trades_df.replace([np.inf, -np.inf], np.nan)
        # Convert timestamp if needed
        if 'timestamp' in trades_df.columns:
            if trades_df['timestamp'].dtype == 'object':
                trades_df['timestamp'] = pd.to_datetime(trades_df['timestamp']).astype('int64') // 10**9
    
    # =========================================================================
    # BUILD STRATEGY PARAMETERS
    # =========================================================================
    strategy_parameters = {
        "volume_analyzer": {
            "volume_surge_threshold": config.volume_analyzer.volume_surge_threshold,
            "imbalance_threshold": config.volume_analyzer.imbalance_threshold,
            "institutional_threshold": config.volume_analyzer.institutional_threshold,
        },
        "signal_generation": {
            "base_threshold": config.signal_generation.base_threshold,
            "confidence_threshold": config.signal_generation.confidence_threshold,
            "volume_veto_threshold": config.signal_generation.volume_veto_threshold,
            "min_volume_confirmation_threshold": config.signal_generation.min_volume_confirmation_threshold,
        },
        "signal_weights": {
            "ob_weight": config.signal_generation.ob_weight,
            "volume_signal_weight": config.signal_generation.volume_signal_weight,
            "volume_confirmation_weight": config.signal_generation.volume_confirmation_weight,
            "velocity_weight": config.signal_generation.velocity_weight,
        },
        "tp_sl": {
            "use_dynamic_tp_sl": config.tp_sl.use_dynamic_tp_sl,
            "target_rr_ratio": config.tp_sl.target_rr_ratio,
            "static_stop_loss_pct": config.tp_sl.static_stop_loss_pct,
            "static_take_profit_pct": config.tp_sl.static_take_profit_pct,
            "enable_trailing_stop": getattr(config.tp_sl, 'enable_trailing_stop', False),
        },
        "market_regime_rr": {
            "trending_rr_ratio": config.orderbook_dynamics.trending_rr_ratio,
            "normal_rr_ratio": config.orderbook_dynamics.normal_rr_ratio,
            "ranging_rr_ratio": config.orderbook_dynamics.ranging_rr_ratio,
        },
        "fees": {
            "maker_fee_rate": config.fees.maker_fee_rate,
            "taker_fee_rate": config.fees.taker_fee_rate,
        },
        "latency": {
            "enabled": config.latency_simulation.enabled,
            "execution_latency_ms": config.latency_simulation.execution_latency_ms,
            "latency_jitter_ms": config.latency_simulation.latency_jitter_ms,
        },
        "capital": {
            "initial_capital": config.capital.initial_capital,
        }
    }
    
    # =========================================================================
    # BUILD AGGREGATE SUMMARY
    # =========================================================================
    total_trades = int(metrics_df['total_trades'].sum()) if 'total_trades' in metrics_df.columns else 0
    total_pnl_pct = metrics_df['total_pnl_pct'].sum() if 'total_pnl_pct' in metrics_df.columns else 0
    
    # Weighted average win rate
    if 'win_rate' in metrics_df.columns and 'total_trades' in metrics_df.columns:
        weights = metrics_df['total_trades']
        if weights.sum() > 0:
            win_rate = (metrics_df['win_rate'] * weights).sum() / weights.sum()
        else:
            win_rate = metrics_df['win_rate'].mean()
    else:
        win_rate = metrics_df['win_rate'].mean() if 'win_rate' in metrics_df.columns else 0
    
    # Weighted average for other metrics
    def weighted_avg(col):
        if col in metrics_df.columns and 'total_trades' in metrics_df.columns:
            w = metrics_df['total_trades']
            if w.sum() > 0:
                return (metrics_df[col] * w).sum() / w.sum()
        return metrics_df[col].mean() if col in metrics_df.columns else 0
    
    total_duration = metrics_df['duration_hours'].sum() if 'duration_hours' in metrics_df.columns else 0
    
    summary = {
        "total_trades": total_trades,
        "win_rate": safe_pct(win_rate),
        "total_pnl_pct": safe_pct(total_pnl_pct),
        "sharpe_ratio": round(safe_val(weighted_avg('sharpe_ratio')), 2),
        "sortino_ratio": round(safe_val(weighted_avg('sortino_ratio')), 2),
        "max_drawdown_pct": safe_pct(metrics_df['max_drawdown_pct'].max() if 'max_drawdown_pct' in metrics_df.columns else 0),
        "profit_factor": round(safe_val(weighted_avg('profit_factor')), 2),
        "avg_hold_duration": round(safe_val(weighted_avg('avg_hold_duration_seconds')), 1),
        "final_equity": round(10000 * (1 + safe_val(total_pnl_pct)), 2),
        "baseline_pnl_pct": safe_pct(metrics_df['baseline_pnl_pct'].sum() if 'baseline_pnl_pct' in metrics_df.columns else 0),
        "strategy_vs_baseline": safe_pct(metrics_df['strategy_vs_baseline'].sum() if 'strategy_vs_baseline' in metrics_df.columns else 0),
        "datasets": metrics_df['dataset'].dropna().unique().tolist() if 'dataset' in metrics_df.columns else [],
        "duration_hours": round(safe_val(total_duration), 1),
        "dataset_count": len(metrics_df),
        "profitable_datasets": int((metrics_df['total_pnl_pct'] > 0).sum()) if 'total_pnl_pct' in metrics_df.columns else 0
    }
    
    # =========================================================================
    # BUILD AGGREGATE ANALYSIS (SYMBOL BREAKDOWN)
    # =========================================================================
    aggregate_analysis = {}
    
    if 'dataset' in metrics_df.columns:
        # Extract symbol from dataset name
        metrics_df['_symbol'] = metrics_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
        
        symbol_stats = []
        for symbol in metrics_df['_symbol'].dropna().unique():
            sym_data = metrics_df[metrics_df['_symbol'] == symbol]
            sym_trades = int(sym_data['total_trades'].sum()) if 'total_trades' in sym_data.columns else 0
            sym_pnl = sym_data['total_pnl_pct'].sum() if 'total_pnl_pct' in sym_data.columns else 0
            sym_duration = sym_data['duration_hours'].sum() if 'duration_hours' in sym_data.columns else 0
            sym_datasets = len(sym_data)
            sym_profitable = int((sym_data['total_pnl_pct'] > 0).sum()) if 'total_pnl_pct' in sym_data.columns else 0
            
            if 'win_rate' in sym_data.columns and sym_trades > 0:
                sym_win_rate = (sym_data['win_rate'] * sym_data['total_trades']).sum() / sym_trades
            else:
                sym_win_rate = sym_data['win_rate'].mean() if 'win_rate' in sym_data.columns else 0
            
            symbol_stats.append({
                'symbol': symbol,
                'trades': sym_trades,
                'pnl_pct': safe_pct(sym_pnl),
                'win_rate': safe_pct(sym_win_rate),
                'duration_hours': round(safe_val(sym_duration), 1),
                'datasets': sym_datasets,
                'profitable_datasets': sym_profitable,
                'trades_per_hour': round(sym_trades / sym_duration, 2) if sym_duration > 0 else 0
            })
        
        symbol_stats.sort(key=lambda x: x['pnl_pct'], reverse=True)
        aggregate_analysis['by_symbol'] = symbol_stats
        
        if symbol_stats:
            aggregate_analysis['best_symbol'] = symbol_stats[0]
            aggregate_analysis['worst_symbol'] = symbol_stats[-1]
    
    # Long vs Short Summary (from metrics)
    if 'long_pnl_pct' in metrics_df.columns and 'short_pnl_pct' in metrics_df.columns:
        total_long_pnl = metrics_df['long_pnl_pct'].sum()
        total_short_pnl = metrics_df['short_pnl_pct'].sum()
        total_long_trades = int(metrics_df['long_count'].sum()) if 'long_count' in metrics_df.columns else 0
        total_short_trades = int(metrics_df['short_count'].sum()) if 'short_count' in metrics_df.columns else 0
        
        aggregate_analysis['long_short_summary'] = {
            'long_pnl_pct': safe_pct(total_long_pnl),
            'short_pnl_pct': safe_pct(total_short_pnl),
            'long_trades': total_long_trades,
            'short_trades': total_short_trades,
            'long_win_rate': safe_pct((metrics_df['long_win_rate'] * metrics_df['long_count']).sum() / total_long_trades) if total_long_trades > 0 else 0,
            'short_win_rate': safe_pct((metrics_df['short_win_rate'] * metrics_df['short_count']).sum() / total_short_trades) if total_short_trades > 0 else 0
        }
    
    # Top/Bottom Performers
    if 'total_pnl_pct' in metrics_df.columns:
        top5 = metrics_df.nlargest(5, 'total_pnl_pct')
        bottom5 = metrics_df.nsmallest(5, 'total_pnl_pct')
        
        aggregate_analysis['top_performers'] = [
            {
                'dataset': row['dataset'],
                'pnl_pct': safe_pct(row['total_pnl_pct']),
                'trades': int(row.get('total_trades', 0)),
                'win_rate': safe_pct(row.get('win_rate', 0))
            }
            for _, row in top5.iterrows()
        ]
        
        aggregate_analysis['bottom_performers'] = [
            {
                'dataset': row['dataset'],
                'pnl_pct': safe_pct(row['total_pnl_pct']),
                'trades': int(row.get('total_trades', 0)),
                'win_rate': safe_pct(row.get('win_rate', 0))
            }
            for _, row in bottom5.iterrows()
        ]
    
    # Duration breakdown
    if 'duration_hours' in metrics_df.columns and 'total_pnl_pct' in metrics_df.columns:
        short_runs = metrics_df[metrics_df['duration_hours'] < 10]
        medium_runs = metrics_df[(metrics_df['duration_hours'] >= 10) & (metrics_df['duration_hours'] < 50)]
        long_runs = metrics_df[metrics_df['duration_hours'] >= 50]
        
        aggregate_analysis['by_duration'] = {
            'short': {
                'count': len(short_runs),
                'total_pnl': safe_pct(short_runs['total_pnl_pct'].sum()),
                'avg_pnl': safe_pct(short_runs['total_pnl_pct'].mean()) if len(short_runs) > 0 else 0,
                'total_trades': int(short_runs['total_trades'].sum()) if 'total_trades' in short_runs.columns else 0
            },
            'medium': {
                'count': len(medium_runs),
                'total_pnl': safe_pct(medium_runs['total_pnl_pct'].sum()),
                'avg_pnl': safe_pct(medium_runs['total_pnl_pct'].mean()) if len(medium_runs) > 0 else 0,
                'total_trades': int(medium_runs['total_trades'].sum()) if 'total_trades' in medium_runs.columns else 0
            },
            'long': {
                'count': len(long_runs),
                'total_pnl': safe_pct(long_runs['total_pnl_pct'].sum()),
                'avg_pnl': safe_pct(long_runs['total_pnl_pct'].mean()) if len(long_runs) > 0 else 0,
                'total_trades': int(long_runs['total_trades'].sum()) if 'total_trades' in long_runs.columns else 0
            }
        }
    
    # =========================================================================
    # BUILD DEEP ANALYSIS (FROM TRADES)
    # =========================================================================
    deep_analysis = {}
    
    if len(trades_df) > 0 and 'pnl_pct' in trades_df.columns:
        # --- Long vs Short Direction Comparison ---
        if 'side' in trades_df.columns:
            try:
                direction_stats = {}
                for direction in ['long', 'short']:
                    dir_trades = trades_df[trades_df['side'] == direction]
                    if len(dir_trades) > 0:
                        wins = dir_trades[dir_trades['pnl_pct'] > 0]
                        losses = dir_trades[dir_trades['pnl_pct'] <= 0]
                        total_win_pnl = wins['pnl_pct'].sum() if len(wins) > 0 else 0
                        total_loss_pnl = abs(losses['pnl_pct'].sum()) if len(losses) > 0 else 0
                        profit_factor = round(total_win_pnl / total_loss_pnl, 2) if total_loss_pnl > 0 else 0
                        direction_stats[direction] = {
                            'trades': len(dir_trades),
                            'win_rate': safe_pct(len(wins) / len(dir_trades)),
                            'total_pnl': safe_pct(dir_trades['pnl_pct'].sum()),
                            'avg_pnl': safe_pct(dir_trades['pnl_pct'].mean()),
                            'avg_win': safe_pct(wins['pnl_pct'].mean()) if len(wins) > 0 else 0,
                            'avg_loss': safe_pct(losses['pnl_pct'].mean()) if len(losses) > 0 else 0,
                            'profit_factor': profit_factor
                        }
                    else:
                        direction_stats[direction] = {
                            'trades': 0, 'win_rate': 0, 'total_pnl': 0, 'avg_pnl': 0,
                            'avg_win': 0, 'avg_loss': 0, 'profit_factor': 0
                        }
                deep_analysis['by_direction'] = direction_stats
            except Exception as e:
                print(f"  Warning: Direction analysis failed: {e}")
        
        # --- Per-Symbol Direction Analysis ---
        if 'side' in trades_df.columns and 'dataset' in trades_df.columns:
            try:
                trades_df['_symbol'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                symbol_dir_stats = []
                for symbol in sorted(trades_df['_symbol'].dropna().unique()):
                    sym_trades = trades_df[trades_df['_symbol'] == symbol]
                    long_t = sym_trades[sym_trades['side'] == 'long']
                    short_t = sym_trades[sym_trades['side'] == 'short']
                    
                    long_wins = long_t[long_t['pnl_pct'] > 0] if len(long_t) > 0 else pd.DataFrame()
                    long_losses = long_t[long_t['pnl_pct'] <= 0] if len(long_t) > 0 else pd.DataFrame()
                    short_wins = short_t[short_t['pnl_pct'] > 0] if len(short_t) > 0 else pd.DataFrame()
                    short_losses = short_t[short_t['pnl_pct'] <= 0] if len(short_t) > 0 else pd.DataFrame()
                    
                    long_win_pnl = long_wins['pnl_pct'].sum() if len(long_wins) > 0 else 0
                    long_loss_pnl = abs(long_losses['pnl_pct'].sum()) if len(long_losses) > 0 else 0
                    short_win_pnl = short_wins['pnl_pct'].sum() if len(short_wins) > 0 else 0
                    short_loss_pnl = abs(short_losses['pnl_pct'].sum()) if len(short_losses) > 0 else 0
                    
                    symbol_dir_stats.append({
                        'symbol': symbol,
                        'long_trades': len(long_t),
                        'long_win_rate': safe_pct(len(long_wins) / len(long_t)) if len(long_t) > 0 else 0,
                        'long_pnl': safe_pct(long_t['pnl_pct'].sum()) if len(long_t) > 0 else 0,
                        'long_avg_pnl': safe_pct(long_t['pnl_pct'].mean()) if len(long_t) > 0 else 0,
                        'long_profit_factor': round(long_win_pnl / long_loss_pnl, 2) if long_loss_pnl > 0 else 0,
                        'short_trades': len(short_t),
                        'short_win_rate': safe_pct(len(short_wins) / len(short_t)) if len(short_t) > 0 else 0,
                        'short_pnl': safe_pct(short_t['pnl_pct'].sum()) if len(short_t) > 0 else 0,
                        'short_avg_pnl': safe_pct(short_t['pnl_pct'].mean()) if len(short_t) > 0 else 0,
                        'short_profit_factor': round(short_win_pnl / short_loss_pnl, 2) if short_loss_pnl > 0 else 0
                    })
                deep_analysis['by_symbol_direction'] = symbol_dir_stats
            except Exception as e:
                print(f"  Warning: Per-symbol direction analysis failed: {e}")
        
        # --- Per-Symbol Market Regime Analysis ---
        if 'dataset' in trades_df.columns and 'market_regime' in trades_df.columns:
            try:
                if '_symbol' not in trades_df.columns:
                    trades_df['_symbol'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                symbol_regime_stats = []
                for symbol in sorted(trades_df['_symbol'].dropna().unique()):
                    sym_trades = trades_df[trades_df['_symbol'] == symbol]
                    regimes = {}
                    for regime in sym_trades['market_regime'].dropna().unique():
                        r_trades = sym_trades[sym_trades['market_regime'] == regime]
                        if len(r_trades) > 0:
                            wins = r_trades[r_trades['pnl_pct'] > 0]
                            regimes[str(regime)] = {
                                'trades': len(r_trades),
                                'win_rate': safe_pct(len(wins) / len(r_trades)),
                                'total_pnl': safe_pct(r_trades['pnl_pct'].sum()),
                                'avg_pnl': safe_pct(r_trades['pnl_pct'].mean())
                            }
                    symbol_regime_stats.append({'symbol': symbol, 'regimes': regimes})
                deep_analysis['by_symbol_regime'] = symbol_regime_stats
            except Exception as e:
                print(f"  Warning: Per-symbol regime analysis failed: {e}")
        
        # --- Per-Symbol Volatility Analysis ---
        if 'dataset' in trades_df.columns and 'volatility' in trades_df.columns:
            try:
                if '_symbol' not in trades_df.columns:
                    trades_df['_symbol'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                symbol_vol_stats = []
                for symbol in sorted(trades_df['_symbol'].dropna().unique()):
                    sym_trades = trades_df[trades_df['_symbol'] == symbol]
                    vol_median = sym_trades['volatility'].median()
                    low_vol = sym_trades[sym_trades['volatility'] <= vol_median]
                    high_vol = sym_trades[sym_trades['volatility'] > vol_median]
                    low_wins = low_vol[low_vol['pnl_pct'] > 0] if len(low_vol) > 0 else pd.DataFrame()
                    high_wins = high_vol[high_vol['pnl_pct'] > 0] if len(high_vol) > 0 else pd.DataFrame()
                    symbol_vol_stats.append({
                        'symbol': symbol,
                        'low_trades': len(low_vol),
                        'low_win_rate': safe_pct(len(low_wins) / len(low_vol)) if len(low_vol) > 0 else 0,
                        'low_pnl': safe_pct(low_vol['pnl_pct'].sum()) if len(low_vol) > 0 else 0,
                        'high_trades': len(high_vol),
                        'high_win_rate': safe_pct(len(high_wins) / len(high_vol)) if len(high_vol) > 0 else 0,
                        'high_pnl': safe_pct(high_vol['pnl_pct'].sum()) if len(high_vol) > 0 else 0
                    })
                deep_analysis['by_symbol_volatility'] = symbol_vol_stats
            except Exception as e:
                print(f"  Warning: Per-symbol volatility analysis failed: {e}")
        
        # --- Per-Symbol Signal Strength Analysis ---
        if 'dataset' in trades_df.columns and 'combined_strength' in trades_df.columns:
            try:
                if '_symbol' not in trades_df.columns:
                    trades_df['_symbol'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                symbol_signal_stats = []
                for symbol in sorted(trades_df['_symbol'].dropna().unique()):
                    sym_trades = trades_df[trades_df['_symbol'] == symbol]
                    sig_median = sym_trades['combined_strength'].median()
                    low_sig = sym_trades[sym_trades['combined_strength'] <= sig_median]
                    high_sig = sym_trades[sym_trades['combined_strength'] > sig_median]
                    low_wins = low_sig[low_sig['pnl_pct'] > 0] if len(low_sig) > 0 else pd.DataFrame()
                    high_wins = high_sig[high_sig['pnl_pct'] > 0] if len(high_sig) > 0 else pd.DataFrame()
                    corr_val = sym_trades[['combined_strength', 'pnl_pct']].dropna().corr().iloc[0, 1] if len(sym_trades) > 10 else 0
                    symbol_signal_stats.append({
                        'symbol': symbol,
                        'low_trades': len(low_sig),
                        'low_win_rate': safe_pct(len(low_wins) / len(low_sig)) if len(low_sig) > 0 else 0,
                        'low_pnl': safe_pct(low_sig['pnl_pct'].sum()) if len(low_sig) > 0 else 0,
                        'high_trades': len(high_sig),
                        'high_win_rate': safe_pct(len(high_wins) / len(high_sig)) if len(high_sig) > 0 else 0,
                        'high_pnl': safe_pct(high_sig['pnl_pct'].sum()) if len(high_sig) > 0 else 0,
                        'correlation': round(safe_val(corr_val), 4)
                    })
                deep_analysis['by_symbol_signal'] = symbol_signal_stats
            except Exception as e:
                print(f"  Warning: Per-symbol signal analysis failed: {e}")
        
        # --- Per-Symbol Confidence Analysis ---
        if 'dataset' in trades_df.columns and 'confidence' in trades_df.columns:
            try:
                if '_symbol' not in trades_df.columns:
                    trades_df['_symbol'] = trades_df['dataset'].str.extract(r'^([a-z]+fdusd)', expand=False).str.upper()
                symbol_conf_stats = []
                for symbol in sorted(trades_df['_symbol'].dropna().unique()):
                    sym_trades = trades_df[trades_df['_symbol'] == symbol]
                    conf_median = sym_trades['confidence'].median()
                    low_conf = sym_trades[sym_trades['confidence'] <= conf_median]
                    high_conf = sym_trades[sym_trades['confidence'] > conf_median]
                    low_wins = low_conf[low_conf['pnl_pct'] > 0] if len(low_conf) > 0 else pd.DataFrame()
                    high_wins = high_conf[high_conf['pnl_pct'] > 0] if len(high_conf) > 0 else pd.DataFrame()
                    corr_val = sym_trades[['confidence', 'pnl_pct']].dropna().corr().iloc[0, 1] if len(sym_trades) > 10 else 0
                    symbol_conf_stats.append({
                        'symbol': symbol,
                        'low_trades': len(low_conf),
                        'low_win_rate': safe_pct(len(low_wins) / len(low_conf)) if len(low_conf) > 0 else 0,
                        'low_pnl': safe_pct(low_conf['pnl_pct'].sum()) if len(low_conf) > 0 else 0,
                        'high_trades': len(high_conf),
                        'high_win_rate': safe_pct(len(high_wins) / len(high_conf)) if len(high_conf) > 0 else 0,
                        'high_pnl': safe_pct(high_conf['pnl_pct'].sum()) if len(high_conf) > 0 else 0,
                        'correlation': round(safe_val(corr_val), 4)
                    })
                deep_analysis['by_symbol_confidence'] = symbol_conf_stats
            except Exception as e:
                print(f"  Warning: Per-symbol confidence analysis failed: {e}")
        
        # --- Hour of Day Analysis ---
        if 'timestamp' in trades_df.columns:
            try:
                trades_df['_hour'] = pd.to_datetime(trades_df['timestamp'], unit='s', errors='coerce').dt.hour
                hour_stats = []
                for hour in range(24):
                    hour_trades = trades_df[trades_df['_hour'] == hour]
                    if len(hour_trades) > 0:
                        hour_stats.append({
                            'hour': hour,
                            'trades': len(hour_trades),
                            'total_pnl': safe_pct(hour_trades['pnl_pct'].sum()),
                            'avg_pnl': safe_pct(hour_trades['pnl_pct'].mean()),
                            'win_rate': safe_pct(len(hour_trades[hour_trades['pnl_pct'] > 0]) / len(hour_trades))
                        })
                hour_stats.sort(key=lambda x: x['total_pnl'], reverse=True)
                deep_analysis['by_hour'] = hour_stats
                
                if hour_stats:
                    deep_analysis['best_hour'] = hour_stats[0]
                    deep_analysis['worst_hour'] = hour_stats[-1]
                    profitable_hours = len([h for h in hour_stats if h['total_pnl'] > 0])
                    deep_analysis['profitable_hours'] = profitable_hours
                    deep_analysis['losing_hours'] = len(hour_stats) - profitable_hours
            except Exception as e:
                print(f"  Warning: Hour analysis failed: {e}")
        
        # --- Day of Week Analysis ---
        if 'timestamp' in trades_df.columns:
            try:
                trades_df['_dow'] = pd.to_datetime(trades_df['timestamp'], unit='s', errors='coerce').dt.dayofweek
                day_names = ['Monday', 'Tuesday', 'Wednesday', 'Thursday', 'Friday', 'Saturday', 'Sunday']
                dow_stats = []
                for dow in range(7):
                    dow_trades = trades_df[trades_df['_dow'] == dow]
                    if len(dow_trades) > 0:
                        dow_stats.append({
                            'day': day_names[dow],
                            'day_num': dow,
                            'trades': len(dow_trades),
                            'total_pnl': safe_pct(dow_trades['pnl_pct'].sum()),
                            'avg_pnl': safe_pct(dow_trades['pnl_pct'].mean()),
                            'win_rate': safe_pct(len(dow_trades[dow_trades['pnl_pct'] > 0]) / len(dow_trades))
                        })
                dow_stats.sort(key=lambda x: x['total_pnl'], reverse=True)
                deep_analysis['by_day_of_week'] = dow_stats
                
                if dow_stats:
                    deep_analysis['best_day'] = dow_stats[0]
                    deep_analysis['worst_day'] = dow_stats[-1]
            except Exception as e:
                print(f"  Warning: Day of week analysis failed: {e}")
        
        # --- Market Regime Analysis ---
        if 'market_regime' in trades_df.columns:
            try:
                regime_stats = []
                for regime in trades_df['market_regime'].dropna().unique():
                    regime_trades = trades_df[trades_df['market_regime'] == regime]
                    if len(regime_trades) > 0:
                        regime_stats.append({
                            'regime': str(regime),
                            'trades': len(regime_trades),
                            'total_pnl': safe_pct(regime_trades['pnl_pct'].sum()),
                            'avg_pnl': safe_pct(regime_trades['pnl_pct'].mean()),
                            'win_rate': safe_pct(len(regime_trades[regime_trades['pnl_pct'] > 0]) / len(regime_trades))
                        })
                regime_stats.sort(key=lambda x: x['total_pnl'], reverse=True)
                deep_analysis['by_market_regime'] = regime_stats
                
                if regime_stats:
                    deep_analysis['best_regime'] = regime_stats[0]
                    deep_analysis['worst_regime'] = regime_stats[-1]
            except Exception as e:
                print(f"  Warning: Market regime analysis failed: {e}")
        
        # --- Signal Strength Quartile Analysis ---
        if 'combined_strength' in trades_df.columns:
            try:
                trades_df['_strength_q'] = pd.qcut(trades_df['combined_strength'], q=4, labels=['Q1 (Low)', 'Q2', 'Q3', 'Q4 (High)'], duplicates='drop')
                strength_stats = []
                for q in trades_df['_strength_q'].dropna().unique():
                    q_trades = trades_df[trades_df['_strength_q'] == q]
                    if len(q_trades) > 0:
                        strength_stats.append({
                            'quartile': str(q),
                            'trades': len(q_trades),
                            'total_pnl': safe_pct(q_trades['pnl_pct'].sum()),
                            'avg_pnl': safe_pct(q_trades['pnl_pct'].mean()),
                            'win_rate': safe_pct(len(q_trades[q_trades['pnl_pct'] > 0]) / len(q_trades))
                        })
                deep_analysis['by_signal_strength'] = strength_stats
                
                # Correlation
                valid_df = trades_df[['combined_strength', 'pnl_pct']].dropna()
                if len(valid_df) > 10:
                    corr = valid_df['combined_strength'].corr(valid_df['pnl_pct'])
                    deep_analysis['signal_pnl_correlation'] = round(corr, 4) if not pd.isna(corr) else 0
            except Exception as e:
                print(f"  Warning: Signal strength analysis failed: {e}")
        
        # --- Confidence Analysis ---
        if 'confidence' in trades_df.columns:
            try:
                trades_df['_conf_q'] = pd.qcut(trades_df['confidence'], q=4, labels=['Q1 (Low)', 'Q2', 'Q3', 'Q4 (High)'], duplicates='drop')
                conf_stats = []
                for q in trades_df['_conf_q'].dropna().unique():
                    q_trades = trades_df[trades_df['_conf_q'] == q]
                    if len(q_trades) > 0:
                        conf_stats.append({
                            'quartile': str(q),
                            'trades': len(q_trades),
                            'total_pnl': safe_pct(q_trades['pnl_pct'].sum()),
                            'avg_pnl': safe_pct(q_trades['pnl_pct'].mean()),
                            'win_rate': safe_pct(len(q_trades[q_trades['pnl_pct'] > 0]) / len(q_trades))
                        })
                deep_analysis['by_confidence'] = conf_stats
                
                # Correlation
                valid_df = trades_df[['confidence', 'pnl_pct']].dropna()
                if len(valid_df) > 10:
                    corr = valid_df['confidence'].corr(valid_df['pnl_pct'])
                    deep_analysis['confidence_pnl_correlation'] = round(corr, 4) if not pd.isna(corr) else 0
            except Exception as e:
                print(f"  Warning: Confidence analysis failed: {e}")
        
        # --- Hold Duration Analysis ---
        if 'hold_duration' in trades_df.columns:
            try:
                duration_bins = [0, 60, 300, 900, 1800, float('inf')]
                duration_labels = ['<1min', '1-5min', '5-15min', '15-30min', '>30min']
                trades_df['_duration_bin'] = pd.cut(trades_df['hold_duration'], bins=duration_bins, labels=duration_labels)
                duration_stats = []
                for label in duration_labels:
                    bin_trades = trades_df[trades_df['_duration_bin'] == label]
                    if len(bin_trades) > 0:
                        duration_stats.append({
                            'duration_bin': label,
                            'trades': len(bin_trades),
                            'total_pnl': safe_pct(bin_trades['pnl_pct'].sum()),
                            'avg_pnl': safe_pct(bin_trades['pnl_pct'].mean()),
                            'win_rate': safe_pct(len(bin_trades[bin_trades['pnl_pct'] > 0]) / len(bin_trades))
                        })
                deep_analysis['by_hold_duration'] = duration_stats
                
                # Correlation
                valid_df = trades_df[['hold_duration', 'pnl_pct']].dropna()
                if len(valid_df) > 10:
                    corr = valid_df['hold_duration'].corr(valid_df['pnl_pct'])
                    deep_analysis['duration_pnl_correlation'] = round(corr, 4) if not pd.isna(corr) else 0
            except Exception as e:
                print(f"  Warning: Hold duration analysis failed: {e}")
        
        # --- Volatility Analysis ---
        if 'volatility' in trades_df.columns:
            try:
                vol_median = trades_df['volatility'].median()
                low_vol = trades_df[trades_df['volatility'] <= vol_median]
                high_vol = trades_df[trades_df['volatility'] > vol_median]
                
                deep_analysis['by_volatility'] = {
                    'low': {
                        'trades': len(low_vol),
                        'total_pnl': safe_pct(low_vol['pnl_pct'].sum()),
                        'avg_pnl': safe_pct(low_vol['pnl_pct'].mean()) if len(low_vol) > 0 else 0,
                        'win_rate': safe_pct(len(low_vol[low_vol['pnl_pct'] > 0]) / len(low_vol)) if len(low_vol) > 0 else 0
                    },
                    'high': {
                        'trades': len(high_vol),
                        'total_pnl': safe_pct(high_vol['pnl_pct'].sum()),
                        'avg_pnl': safe_pct(high_vol['pnl_pct'].mean()) if len(high_vol) > 0 else 0,
                        'win_rate': safe_pct(len(high_vol[high_vol['pnl_pct'] > 0]) / len(high_vol)) if len(high_vol) > 0 else 0
                    }
                }
            except Exception as e:
                print(f"  Warning: Volatility analysis failed: {e}")
        
        # --- Generate Insights ---
        insights = []
        
        # Check for regime issues
        if 'by_market_regime' in deep_analysis:
            for regime in deep_analysis['by_market_regime']:
                if regime['total_pnl'] < -10 and regime['trades'] > 100:
                    insights.append({
                        'type': 'critical',
                        'category': 'regime',
                        'message': f"{regime['regime']} regime is highly unprofitable ({regime['total_pnl']:.2f}%) with {regime['trades']} trades"
                    })
        
        # Check for signal paradox
        if 'signal_pnl_correlation' in deep_analysis and deep_analysis['signal_pnl_correlation'] < -0.001:
            insights.append({
                'type': 'critical',
                'category': 'signals',
                'message': f"Signal strength is INVERSELY correlated with PnL (r={deep_analysis['signal_pnl_correlation']:.4f}) - signals may need recalibration"
            })
        
        if 'confidence_pnl_correlation' in deep_analysis and deep_analysis['confidence_pnl_correlation'] < -0.001:
            insights.append({
                'type': 'critical',
                'category': 'signals',
                'message': f"Confidence is INVERSELY correlated with PnL (r={deep_analysis['confidence_pnl_correlation']:.4f}) - higher confidence = worse results"
            })
        
        # Check for day of week issues
        if 'worst_day' in deep_analysis and deep_analysis['worst_day']['total_pnl'] < -5:
            d = deep_analysis['worst_day']
            insights.append({
                'type': 'warning',
                'category': 'time',
                'message': f"{d['day']} is highly unprofitable ({d['total_pnl']:.2f}%) - consider avoiding"
            })
        
        deep_analysis['insights'] = insights
    
    aggregate_analysis['deep_analysis'] = deep_analysis
    
    # =========================================================================
    # BUILD EQUITY CURVE
    # =========================================================================
    equity_curve = []
    if len(trades_df) > 0 and 'pnl_pct' in trades_df.columns and 'timestamp' in trades_df.columns:
        try:
            sorted_trades = trades_df.sort_values('timestamp')
            initial_capital = config.capital.initial_capital
            
            # Calculate cumulative equity using non-compounding returns
            sorted_trades_copy = sorted_trades.copy()
            sorted_trades_copy['cumulative_pnl'] = initial_capital * (1 + sorted_trades_copy['pnl_pct'].cumsum())
            
            # For aggregate (multiple symbols): flat baseline
            is_multi_dataset = 'dataset' in sorted_trades_copy.columns and sorted_trades_copy['dataset'].nunique() > 1
            
            if is_multi_dataset or 'entry_price' not in sorted_trades_copy.columns:
                sorted_trades_copy['baseline'] = initial_capital
            else:
                first_price = sorted_trades_copy['entry_price'].iloc[0]
                if first_price and first_price > 0 and 'exit_price' in sorted_trades_copy.columns:
                    sorted_trades_copy['baseline'] = (sorted_trades_copy['exit_price'] / first_price) * initial_capital
                else:
                    sorted_trades_copy['baseline'] = initial_capital
            
            # Build equity curve in the format the frontend expects
            last_ts = -1
            
            # Add starting point
            first_ts = int(sorted_trades_copy['timestamp'].iloc[0]) - 1
            equity_curve.append({
                'time': first_ts,
                'strategy': initial_capital,
                'baseline': initial_capital,
                'diff': 0
            })
            last_ts = first_ts
            
            for _, trade in sorted_trades_copy.iterrows():
                ts = int(trade['timestamp'])
                if ts <= last_ts:
                    ts = last_ts + 1
                last_ts = ts
                
                strategy_val = round(float(trade['cumulative_pnl']), 4)
                baseline_val = round(float(trade['baseline']), 4)
                
                point = {
                    'time': ts,
                    'strategy': strategy_val,
                    'baseline': baseline_val,
                    'diff': round(strategy_val - baseline_val, 4)
                }
                
                # Add side for markers
                if 'side' in trade and pd.notna(trade['side']):
                    point['side'] = trade['side']
                if pd.notna(trade['pnl_pct']):
                    point['pnl'] = round(float(trade['pnl_pct'] * 100), 3)
                
                equity_curve.append(point)
                
        except Exception as e:
            print(f"  Warning: Equity curve generation failed: {e}")
    
    # =========================================================================
    # COMPILE FINAL RESULT
    # =========================================================================
    result = {
        "id": metrics_file.stem,
        "generated_at": datetime.now().isoformat(),
        "is_aggregate": True,
        "dataset_filter": None,
        "summary": summary,
        "aggregate_analysis": aggregate_analysis,
        "strategy_parameters": strategy_parameters,
        "equity_curve": equity_curve,
        "metrics": metrics_df.fillna(0).to_dict(orient='records'),
        "total_trades_in_file": len(trades_df)
    }
    
    # Save to JSON
    with open(output_file, 'w') as f:
        json.dump(result, f, indent=2, default=str)
    
    print(f"✓ Analysis JSON saved to: {output_file}")
    print(f"  - {len(metrics_df)} datasets analyzed")
    print(f"  - {len(trades_df)} trades processed")
    print(f"  - {len(deep_analysis.get('insights', []))} insights generated")
    
    return result


def main():
    # Parse command line arguments
    args = parse_args()
    
    # Load configuration from file
    config = load_config(args.config)
    
    # Apply command line overrides
    if args.base_threshold is not None:
        config.signal_generation.base_threshold = args.base_threshold
    if args.confidence_threshold is not None:
        config.signal_generation.confidence_threshold = args.confidence_threshold
    if args.volume_surge_threshold is not None:
        config.volume_analyzer.volume_surge_threshold = args.volume_surge_threshold
    if args.imbalance_threshold is not None:
        config.volume_analyzer.imbalance_threshold = args.imbalance_threshold
    if args.no_latency:
        config.latency_simulation.enabled = False
    if args.latency_ms is not None:
        config.latency_simulation.execution_latency_ms = args.latency_ms

    # Set random seed for reproducibility
    import random
    if args.seed is not None:
        random.seed(args.seed)
        np.random.seed(args.seed)
        print(f"Random seed set to {args.seed} for deterministic latency simulation")

    # Find all backtest files
    data_dir = Path(args.data_dir)
    if not data_dir.exists():
        print(f"Error: {data_dir} not found")
        return
    
    files = list(data_dir.glob("*.h5"))
    if not files:
        print(f"No .h5 files found in {data_dir}")
        return
    
    # Sort by duration (shortest first)
    files = sorted(files, key=lambda f: parse_duration_from_filename(f.name))
    
    print("=" * 80)
    print("COMPREHENSIVE BACKTEST - ALL DATASETS")
    print("=" * 80)
    print(f"Config: {args.config}")
    print(f"Found {len(files)} datasets (sorted shortest to longest):")
    for f in files:
        duration = parse_duration_from_filename(f.name)
        print(f"  - {f.name} ({duration}h)")
    
    # Print configuration summary
    config.print_summary()
    
    # =========================================================================
    # Create strategy using from_config classmethod
    strategy = CompositeSignalStrategy.from_config(config)

    # Extract key parameters still needed for logging / kwargs
    maker_fee_rate = config.fees.maker_fee_rate
    taker_fee_rate = config.fees.taker_fee_rate
    initial_capital = config.capital.initial_capital
    use_latency_simulation = config.latency_simulation.enabled
    execution_latency_ms = config.latency_simulation.execution_latency_ms
    latency_jitter_ms = config.latency_simulation.latency_jitter_ms
    min_1m_bars = config.warmup.min_1m_bars
    min_5m_bars = config.warmup.min_5m_bars
    min_trades_for_signal = config.warmup.min_trades_for_signal
    min_volume_multiplier = config.warmup.min_volume_multiplier

    # Legacy: Extract parameters from config for easy access (kept for downstream usage)
    # =========================================================================
    
    # Volume analyzer
    volume_surge_threshold = config.volume_analyzer.volume_surge_threshold
    imbalance_threshold = config.volume_analyzer.imbalance_threshold
    institutional_threshold = config.volume_analyzer.institutional_threshold
    lookback_periods = config.volume_analyzer.lookback_periods
    
    # Volume analyzer detection parameters
    volume_surge_max_confidence_ratio = config.volume_analyzer.volume_surge_max_confidence_ratio
    institutional_large_trade_ratio = config.volume_analyzer.institutional_large_trade_ratio
    institutional_buy_sell_ratio = config.volume_analyzer.institutional_buy_sell_ratio
    institutional_max_confidence_trades = config.volume_analyzer.institutional_max_confidence_trades
    institutional_recent_trades_lookback = config.volume_analyzer.institutional_recent_trades_lookback
    accumulation_min_bars = config.volume_analyzer.accumulation_min_bars
    accumulation_imbalance_threshold = config.volume_analyzer.accumulation_imbalance_threshold
    accumulation_consistency_threshold = config.volume_analyzer.accumulation_consistency_threshold
    accumulation_strength_multiplier = config.volume_analyzer.accumulation_strength_multiplier
    breakout_min_bars = config.volume_analyzer.breakout_min_bars
    breakout_recent_bars_exclude = config.volume_analyzer.breakout_recent_bars_exclude
    breakout_volume_ratio = config.volume_analyzer.breakout_volume_ratio
    breakout_price_threshold = config.volume_analyzer.breakout_price_threshold
    exhaustion_lookback_bars = config.volume_analyzer.exhaustion_lookback_bars
    exhaustion_recent_bars = config.volume_analyzer.exhaustion_recent_bars
    exhaustion_volume_trend_threshold = config.volume_analyzer.exhaustion_volume_trend_threshold
    exhaustion_price_move_threshold = config.volume_analyzer.exhaustion_price_move_threshold
    
    # Signal generation - 4-component weights
    confidence_threshold = config.signal_generation.confidence_threshold
    min_volume_confirmation_threshold = config.signal_generation.min_volume_confirmation_threshold
    base_threshold = config.signal_generation.base_threshold
    ob_weight = config.signal_generation.ob_weight
    volume_signal_weight = config.signal_generation.volume_signal_weight
    volume_confirmation_weight = config.signal_generation.volume_confirmation_weight
    velocity_weight = config.signal_generation.velocity_weight
    volume_veto_threshold = config.signal_generation.volume_veto_threshold
    min_volume_confidence = config.signal_generation.min_volume_confidence
    volume_breakout_multiplier = config.signal_generation.volume_breakout_multiplier
    signal_combination_method = config.signal_generation.signal_combination_method
    
    # Dynamic threshold
    use_dynamic_orderbook_threshold = config.dynamic_threshold.use_dynamic_orderbook_threshold
    use_dynamic_volume_threshold = config.dynamic_threshold.use_dynamic_volume_threshold
    target_volatility = config.dynamic_threshold.target_volatility
    min_vol_adjustment = config.dynamic_threshold.min_vol_adjustment
    max_vol_adjustment = config.dynamic_threshold.max_vol_adjustment
    volatility_lookback = config.dynamic_threshold.volatility_lookback
    
    # TP/SL
    use_dynamic_tp_sl = config.tp_sl.use_dynamic_tp_sl
    use_dynamic_rr_ratio = config.tp_sl.use_dynamic_rr_ratio
    target_rr_ratio = config.tp_sl.target_rr_ratio
    enable_trailing_stop = getattr(config.tp_sl, 'enable_trailing_stop', False)
    trailing_stop_ratio = config.tp_sl.trailing_stop_ratio
    min_edge_pct = config.tp_sl.min_edge_pct
    static_stop_loss_pct = config.tp_sl.static_stop_loss_pct
    static_take_profit_pct = config.tp_sl.static_take_profit_pct
    static_trailing_stop_pct = config.tp_sl.static_trailing_stop_pct
    min_stop_loss_pct = config.tp_sl.min_stop_loss_pct
    max_stop_loss_pct = config.tp_sl.max_stop_loss_pct
    min_take_profit_pct = config.tp_sl.min_take_profit_pct
    max_take_profit_pct = config.tp_sl.max_take_profit_pct
    
    # Orderbook dynamics
    ob_lookback_seconds = config.orderbook_dynamics.lookback_seconds
    ob_num_levels = config.orderbook_dynamics.num_levels
    ob_min_observations = config.orderbook_dynamics.min_observations
    ob_time_window = config.orderbook_dynamics.time_window_seconds
    ob_confidence_factor = config.orderbook_dynamics.confidence_factor
    trending_velocity_threshold = config.orderbook_dynamics.trending_velocity_threshold
    ranging_velocity_threshold = config.orderbook_dynamics.ranging_velocity_threshold
    trending_rr_ratio = config.orderbook_dynamics.trending_rr_ratio
    normal_rr_ratio = config.orderbook_dynamics.normal_rr_ratio
    ranging_rr_ratio = config.orderbook_dynamics.ranging_rr_ratio
    
    # Risk management
    circuit_breaker_loss_pct = config.risk_management.circuit_breaker_loss_pct
    circuit_breaker_duration = config.risk_management.circuit_breaker_duration
    max_position_size_pct = config.risk_management.max_position_size_pct
    max_total_exposure_pct = config.risk_management.max_total_exposure_pct
    max_daily_loss_pct = config.risk_management.max_daily_loss_pct
    max_drawdown_pct = config.risk_management.max_drawdown_pct
    min_volatility = config.risk_management.min_volatility
    max_volatility = config.risk_management.max_volatility
    max_hold_periods = config.risk_management.max_hold_periods
    
    # Fees
    maker_fee_rate = config.fees.maker_fee_rate
    taker_fee_rate = config.fees.taker_fee_rate
    max_spread_pct = config.fees.max_spread_pct
    
    # Latency simulation
    use_latency_simulation = config.latency_simulation.enabled
    execution_latency_ms = config.latency_simulation.execution_latency_ms
    latency_jitter_ms = config.latency_simulation.latency_jitter_ms
    
    # Warmup
    min_1m_bars = config.warmup.min_1m_bars
    min_5m_bars = config.warmup.min_5m_bars
    min_trades_for_signal = config.warmup.min_trades_for_signal
    min_volume_multiplier = config.warmup.min_volume_multiplier
    
    # Capital
    initial_capital = config.capital.initial_capital
    
    # Expected value
    ev_base_probability = config.expected_value.ev_base_probability
    ev_strength_multiplier = config.expected_value.ev_strength_multiplier
    ev_confidence_multiplier = config.expected_value.ev_confidence_multiplier
    ev_confirmation_multiplier = config.expected_value.ev_confirmation_multiplier
    min_expected_value = config.expected_value.min_expected_value
    
    # Signal type weights
    signal_type_weights = config.signal_type_weights.to_dict()
    
    # Strategy already created above via CompositeSignalStrategy.from_config(config)

    # Store all results
    all_trades = []
    all_metrics = []
    
    # Determine number of workers
    num_workers = args.workers
    if num_workers == -1:
        num_workers = multiprocessing.cpu_count()
    elif num_workers <= 0:
        num_workers = 1
    
    # Prepare backtest kwargs
    backtest_kwargs = {
        'confidence_threshold': confidence_threshold,
        'use_latency_simulation': use_latency_simulation,
        'execution_latency_ms': execution_latency_ms,
        'latency_jitter_ms': latency_jitter_ms,
        'min_1m_bars': min_1m_bars,
        'min_5m_bars': min_5m_bars,
        'quiet': args.quiet or num_workers > 1,  # Auto-quiet in parallel mode
    }
    
    # =========================================================================
    # INCREMENTAL SAVE SETUP
    # =========================================================================
    output_dir = Path(args.output_dir)
    output_dir.mkdir(exist_ok=True)
    
    timestamp_str = datetime.now().strftime("%Y%m%d_%H%M%S")
    trades_file = output_dir / f"backtest_trades_{timestamp_str}.csv"
    metrics_file = output_dir / f"backtest_metrics_{timestamp_str}.csv"
    
    # Track if headers have been written
    trades_header_written = False
    metrics_header_written = False
    
    def save_results_incrementally(trades_list, metrics_dict):
        """Append results to CSV files immediately after each dataset completes."""
        nonlocal trades_header_written, metrics_header_written
        
        # Save trades
        if trades_list:
            trades_df = pd.DataFrame(trades_list)
            trades_df.to_csv(
                trades_file, 
                mode='a',  # Append mode
                header=not trades_header_written,  # Write header only once
                index=False
            )
            trades_header_written = True
        
        # Save metrics
        if metrics_dict:
            metrics_df = pd.DataFrame([metrics_dict])
            metrics_df.to_csv(
                metrics_file,
                mode='a',  # Append mode
                header=not metrics_header_written,  # Write header only once
                index=False
            )
            metrics_header_written = True
    
    print(f"\n📁 Results will be saved incrementally to:")
    print(f"   Trades: {trades_file}")
    print(f"   Metrics: {metrics_file}")
    
    # =========================================================================
    # PARALLEL EXECUTION MODE
    # =========================================================================
    if num_workers > 1:
        print(f"\n🚀 PARALLEL MODE: Using {num_workers} workers")
        print("=" * 80)
        
        # Prepare tasks
        tasks = [
            (str(data_file), args.config, backtest_kwargs, i % num_workers)
            for i, data_file in enumerate(files)
        ]
        
        start_time = datetime.now()
        completed = 0
        errors = []
        
        # Use ProcessPoolExecutor for true parallelism
        with ProcessPoolExecutor(max_workers=num_workers) as executor:
            # Submit all tasks
            future_to_file = {
                executor.submit(run_single_backtest_worker, task): task[0]
                for task in tasks
            }
            
            # Collect results as they complete
            for future in as_completed(future_to_file):
                filename = Path(future_to_file[future]).name
                completed += 1
                
                try:
                    result_filename, trades, metrics, error = future.result()
                    
                    if error:
                        errors.append(error)
                    elif metrics:
                        all_trades.extend(trades)
                        all_metrics.append(metrics)
                        
                        # Save incrementally after each dataset completes
                        save_results_incrementally(trades, metrics)
                        
                        elapsed = (datetime.now() - start_time).total_seconds()
                        rate = completed / elapsed if elapsed > 0 else 0
                        remaining = (len(files) - completed) / rate if rate > 0 else 0
                        
                        print(f"[{completed}/{len(files)}] ✓ {result_filename}: "
                              f"{metrics['total_trades']} trades, PnL: {metrics['total_pnl_pct']:.4%} "
                              f"(ETA: {remaining:.0f}s) [saved]")
                        
                except Exception as e:
                    errors.append(f"Future error for {filename}: {e}")
                    print(f"[{completed}/{len(files)}] ✗ {filename}: {e}")
        
        elapsed = (datetime.now() - start_time).total_seconds()
        print(f"\n⏱ Parallel execution completed in {elapsed:.1f}s ({len(files)/elapsed:.1f} datasets/s)")
        
        if errors:
            print(f"\n⚠ {len(errors)} errors occurred:")
            for err in errors[:5]:
                print(f"  - {err[:200]}...")
    
    # =========================================================================
    # SEQUENTIAL EXECUTION MODE (original behavior)
    # =========================================================================
    else:
        print(f"\n📝 SEQUENTIAL MODE: Processing {len(files)} datasets one by one")
        print("=" * 80)
        
        for data_file in files:
            filename = data_file.name
            duration = parse_duration_from_filename(filename)
            
            print("\n" + "=" * 80)
            print(f"DATASET: {filename} ({duration}h)")
            print("=" * 80)
            
            try:
                trades, metrics, strat = run_backtest(
                    str(data_file), 
                    strategy,
                    confidence_threshold=confidence_threshold,
                    use_latency_simulation=use_latency_simulation,
                    execution_latency_ms=execution_latency_ms,
                    latency_jitter_ms=latency_jitter_ms,
                    min_1m_bars=min_1m_bars,
                    min_5m_bars=min_5m_bars
                )
                
                # Add dataset info to trades
                for t in trades:
                    t['dataset'] = filename
                    t['duration_hours'] = duration
                
                all_trades.extend(trades)
                
                # Add dataset info to metrics
                metrics['dataset'] = filename
                metrics['duration_hours'] = duration
                all_metrics.append(metrics)
                
                # Save incrementally after each dataset completes
                save_results_incrementally(trades, metrics)
                
                # Print summary
                # Note: All _pct values are in decimal format (0.00175 = 0.175%)
                print(f"\n--- RESULTS for {filename} ---")
                print(f"Total Trades: {metrics['total_trades']} (Long: {metrics['long_count']}, Short: {metrics['short_count']})")
                print(f"Win Rate: {metrics['win_rate']:.1%} (Long: {metrics['long_win_rate']:.1%}, Short: {metrics['short_win_rate']:.1%})")
                print(f"Total PnL: {metrics['total_pnl_pct']:.4%} (Long: {metrics['long_pnl_pct']:.4%}, Short: {metrics['short_pnl_pct']:.4%})")
                print(f"Baseline (Buy & Hold): {metrics['baseline_pnl_pct']:.4%}, Strategy vs Baseline: {metrics['strategy_vs_baseline']:+.4%}")
                print(f"Sharpe Ratio: {metrics['sharpe_ratio']:.2f}")
                print(f"Sortino Ratio: {metrics['sortino_ratio']:.2f}")
                print(f"Max Drawdown: {metrics['max_drawdown_pct']:.2%}")
                print(f"Profit Factor: {metrics['profit_factor']:.2f}")
                print(f"Avg Win: {metrics['avg_win_pct']:.4%}, Avg Loss: {metrics['avg_loss_pct']:.4%}")
                print(f"Avg Hold Duration: {metrics['avg_hold_duration_seconds']:.1f} seconds")
                print(f"Volatility: avg={metrics['avg_volatility']:.4f}, min={metrics['min_volatility']:.4f}, max={metrics['max_volatility']:.4f}")
                print(f"Avg Dynamic Threshold: {metrics['avg_dynamic_threshold']:.4f}")
                
                # Show first 5 trades with details
                if trades and not args.quiet:
                    print(f"\n--- SAMPLE TRADES (first 5) ---")
                    for t in trades[:5]:
                        if t['exit_price'] is not None:
                            print(f"  #{t['trade_number']}: {t['side']} @ {t['entry_price']:.4f} -> {t['exit_price']:.4f}")
                            print(f"       OB Signal: {t['order_book_signal']:.3f}, Vol Signal: {t['volume_signal']:.3f}, "
                                  f"Vol Confirm: {t['volume_confirmation']:.3f}")
                            print(f"       Combined: {t['combined_strength']:.3f}, Confidence: {t['confidence']:.3f}")
                            print(f"       Velocity Dir: {t['velocity_direction']:.3f} (ask:{t['velocity_ask_consumed']}, bid:{t['velocity_bid_consumed']})")
                            print(f"       TP: {t['take_profit_pct']:.3%}, SL: {t['stop_loss_pct']:.3%} (source: {t.get('tp_sl_source', 'N/A')}, obs: {t.get('ob_observations', 0)})")
                            print(f"       Exit: {t['exit_reason']}, PnL: {t['pnl_pct']:.4%}, Hold: {t['hold_duration']:.1f} bars")
                            
            except Exception as e:
                print(f"Error processing {filename}: {e}")
                import traceback
                traceback.print_exc()
                continue
    
    # =========================================================================
    # FINAL SUMMARY (files already saved incrementally)
    # =========================================================================
    print("\n" + "=" * 80)
    print("BACKTEST COMPLETE")
    print("=" * 80)
    
    if all_trades:
        print(f"\n✓ Saved {len(all_trades)} trades to: {trades_file}")
    
    if all_metrics:
        print(f"✓ Saved metrics for {len(all_metrics)} datasets to: {metrics_file}")
    
    # Print overall summary
    print("\n" + "=" * 80)
    print("OVERALL SUMMARY")
    print("=" * 80)
    
    if all_metrics:
        metrics_df = pd.DataFrame(all_metrics)
        print(f"\nTotal Datasets: {len(all_metrics)}")
        print(f"Total Trades: {metrics_df['total_trades'].sum()}")
        print(f"Average Win Rate: {metrics_df['win_rate'].mean():.1%}")
        print(f"Average Sharpe: {metrics_df['sharpe_ratio'].mean():.2f}")
        print(f"Average Max Drawdown: {metrics_df['max_drawdown_pct'].mean():.2%}")
        
        print("\n--- Per Dataset Summary ---")
        summary_cols = ['dataset', 'duration_hours', 'total_trades', 'win_rate', 
                       'total_pnl_pct', 'baseline_pnl_pct', 'strategy_vs_baseline', 'sharpe_ratio', 'max_drawdown_pct', 'profit_factor']
        print(metrics_df[summary_cols].to_string(index=False))
    
    # =========================================================================
    # GENERATE PRE-COMPUTED ANALYSIS JSON
    # =========================================================================
    if all_trades and all_metrics:
        print("\n" + "=" * 80)
        print("GENERATING PRE-COMPUTED ANALYSIS")
        print("=" * 80)
        analysis_file = generate_backtest_analysis_json(all_trades, all_metrics, config, trades_file, metrics_file)
        if analysis_file:
            print(f"✓ Analysis JSON saved to: {analysis_file}")
        else:
            print("✗ Failed to generate analysis JSON")


if __name__ == "__main__":
    # Required for Windows multiprocessing support
    multiprocessing.freeze_support()
    main()
