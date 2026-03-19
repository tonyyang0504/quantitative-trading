"""
Order Book to Depth Percentage Converter

Converts real-time order book data (price levels) to percentage-based depth format
compatible with BookDepthAnalyzer.

The live trading system and fetch_realtime_orderbook.py collect order book snapshots with:
- bid_prices[N], bid_volumes[N], ask_prices[N], ask_volumes[N]
- These are absolute price levels with quantities at each level

BookDepthAnalyzer expects:
- timestamp, percentage, depth, notional
- percentage: distance from mid-price (-5% to +5%)
- depth: CUMULATIVE quantity within that percentage range
- notional: CUMULATIVE notional value within that percentage range

This module provides conversion functions between these formats.
"""

import numpy as np
import pandas as pd
import h5py
import logging
from typing import Dict, List, Optional, Tuple, Union
from dataclasses import dataclass
from pathlib import Path

logger = logging.getLogger(__name__)


@dataclass
class DepthPercentageRow:
    """Single row in depth percentage format"""
    timestamp: float
    percentage: int  # -5 to +5 (excluding 0)
    depth: float     # Cumulative quantity
    notional: float  # Cumulative notional value


class OrderBookToDepthConverter:
    """
    Converts order book snapshots to percentage-based depth format.
    
    This allows real-time collected order book data to be analyzed using
    the same BookDepthAnalyzer used for Binance Vision historical data.
    """
    
    def __init__(
        self,
        pct_levels: List[int] = None,
        max_price_levels: int = 20
    ):
        """
        Initialize converter.
        
        Args:
            pct_levels: Percentage levels to calculate (default: 1-5%)
            max_price_levels: Maximum price levels to consider
        """
        self.pct_levels = pct_levels or [1, 2, 3, 4, 5]
        self.max_price_levels = max_price_levels
    
    def convert_snapshot(
        self,
        timestamp: float,
        bid_prices: np.ndarray,
        bid_volumes: np.ndarray,
        ask_prices: np.ndarray,
        ask_volumes: np.ndarray
    ) -> List[DepthPercentageRow]:
        """
        Convert a single order book snapshot to depth percentage format.
        
        Args:
            timestamp: Unix timestamp
            bid_prices: Array of bid prices (descending, best first)
            bid_volumes: Array of bid volumes
            ask_prices: Array of ask prices (ascending, best first)
            ask_volumes: Array of ask volumes
            
        Returns:
            List of DepthPercentageRow for each percentage level
        """
        rows = []
        
        # Calculate mid-price
        best_bid = bid_prices[0] if len(bid_prices) > 0 and bid_prices[0] > 0 else 0
        best_ask = ask_prices[0] if len(ask_prices) > 0 and ask_prices[0] > 0 else 0
        
        if best_bid == 0 or best_ask == 0:
            logger.warning(f"Invalid prices at {timestamp}: bid={best_bid}, ask={best_ask}")
            return rows
        
        mid_price = (best_bid + best_ask) / 2
        
        # Calculate depth at each percentage level for bid side
        for pct in self.pct_levels:
            # Price threshold for this percentage level (below mid-price)
            price_threshold = mid_price * (1 - pct / 100)
            
            # Cumulative depth and notional for bids at or above the threshold
            cumulative_depth = 0.0
            cumulative_notional = 0.0
            
            for price, volume in zip(bid_prices, bid_volumes):
                if price <= 0 or volume <= 0:
                    continue
                if price >= price_threshold:
                    cumulative_depth += volume
                    cumulative_notional += price * volume
            
            rows.append(DepthPercentageRow(
                timestamp=timestamp,
                percentage=-pct,  # Negative for bid side
                depth=cumulative_depth,
                notional=cumulative_notional
            ))
        
        # Calculate depth at each percentage level for ask side
        for pct in self.pct_levels:
            # Price threshold for this percentage level (above mid-price)
            price_threshold = mid_price * (1 + pct / 100)
            
            # Cumulative depth and notional for asks at or below the threshold
            cumulative_depth = 0.0
            cumulative_notional = 0.0
            
            for price, volume in zip(ask_prices, ask_volumes):
                if price <= 0 or volume <= 0:
                    continue
                if price <= price_threshold:
                    cumulative_depth += volume
                    cumulative_notional += price * volume
            
            rows.append(DepthPercentageRow(
                timestamp=timestamp,
                percentage=pct,  # Positive for ask side
                depth=cumulative_depth,
                notional=cumulative_notional
            ))
        
        return rows
    
    def convert_hdf5_file(
        self,
        input_path: str,
        output_path: str = None,
        group_name: str = None
    ) -> pd.DataFrame:
        """
        Convert an HDF5 order book file to depth percentage format.
        
        Args:
            input_path: Path to input HDF5 file (from fetch_realtime_orderbook.py)
            output_path: Path to output HDF5 file (optional, saves if provided)
            group_name: Group name in HDF5 file (auto-detected if None)
            
        Returns:
            DataFrame in depth percentage format
        """
        logger.info(f"Converting {input_path} to depth percentage format...")
        
        with h5py.File(input_path, 'r') as f:
            # Auto-detect group name
            if group_name is None:
                groups = list(f.keys())
                if not groups:
                    raise ValueError("No groups found in HDF5 file")
                group_name = groups[0]
                logger.info(f"Using group: {group_name}")
            
            grp = f[group_name]
            
            # Read data
            timestamps = grp['timestamp'][:]
            bid_prices = grp['bid_prices'][:]
            bid_volumes = grp['bid_volumes'][:]
            ask_prices = grp['ask_prices'][:]
            ask_volumes = grp['ask_volumes'][:]
        
        logger.info(f"Processing {len(timestamps)} snapshots...")
        
        # Convert each snapshot
        all_rows = []
        for i in range(len(timestamps)):
            rows = self.convert_snapshot(
                timestamp=timestamps[i],
                bid_prices=bid_prices[i],
                bid_volumes=bid_volumes[i],
                ask_prices=ask_prices[i],
                ask_volumes=ask_volumes[i]
            )
            all_rows.extend(rows)
            
            if (i + 1) % 10000 == 0:
                logger.info(f"Processed {i + 1}/{len(timestamps)} snapshots")
        
        # Create DataFrame
        df = pd.DataFrame([
            {
                'timestamp': row.timestamp,
                'percentage': row.percentage,
                'depth': row.depth,
                'notional': row.notional
            }
            for row in all_rows
        ])
        
        logger.info(f"Created {len(df)} depth percentage rows")
        
        # Save if output path provided
        if output_path:
            self._save_to_hdf5(df, output_path, group_name)
        
        return df
    
    def _save_to_hdf5(self, df: pd.DataFrame, output_path: str, group_name: str):
        """Save depth percentage data to HDF5"""
        with h5py.File(output_path, 'w') as f:
            grp = f.create_group(group_name)
            
            grp.create_dataset('timestamp', data=df['timestamp'].values, 
                             compression='gzip', chunks=True)
            grp.create_dataset('percentage', data=df['percentage'].values.astype(np.int8),
                             compression='gzip', chunks=True)
            grp.create_dataset('depth', data=df['depth'].values,
                             compression='gzip', chunks=True)
            grp.create_dataset('notional', data=df['notional'].values,
                             compression='gzip', chunks=True)
            
            # Store metadata
            grp.attrs['format'] = 'depth_percentage'
            grp.attrs['pct_levels'] = self.pct_levels
            grp.attrs['rows'] = len(df)
            grp.attrs['unique_timestamps'] = df['timestamp'].nunique()
        
        logger.info(f"Saved to {output_path}")
    
    def convert_live_orderbook(
        self,
        order_book: Dict
    ) -> List[DepthPercentageRow]:
        """
        Convert a live order book dictionary to depth percentage format.
        
        Works with the format from live trading bots:
        {
            'bids': [[price, qty], [price, qty], ...],
            'asks': [[price, qty], [price, qty], ...],
            'timestamp': float
        }
        
        Args:
            order_book: Order book dictionary from WebSocket
            
        Returns:
            List of DepthPercentageRow
        """
        bids = order_book.get('bids', order_book.get('b', []))
        asks = order_book.get('asks', order_book.get('a', []))
        timestamp = order_book.get('timestamp', order_book.get('E', 0))
        
        # Convert to arrays
        if bids:
            bid_prices = np.array([float(b[0]) for b in bids[:self.max_price_levels]])
            bid_volumes = np.array([float(b[1]) for b in bids[:self.max_price_levels]])
        else:
            bid_prices = np.array([])
            bid_volumes = np.array([])
        
        if asks:
            ask_prices = np.array([float(a[0]) for a in asks[:self.max_price_levels]])
            ask_volumes = np.array([float(a[1]) for a in asks[:self.max_price_levels]])
        else:
            ask_prices = np.array([])
            ask_volumes = np.array([])
        
        return self.convert_snapshot(timestamp, bid_prices, bid_volumes, ask_prices, ask_volumes)


class RealTimeDepthAnalyzer:
    """
    Real-time depth analyzer that converts order book data on-the-fly.
    
    Use this for live trading when you want to use the same depth percentage
    signals as backtesting, but with real-time order book data.
    """
    
    def __init__(
        self,
        pct_levels: List[int] = None,
        history_window: int = 100
    ):
        """
        Initialize real-time analyzer.
        
        Args:
            pct_levels: Percentage levels to calculate
            history_window: Number of snapshots to keep for moving averages
        """
        self.converter = OrderBookToDepthConverter(pct_levels=pct_levels)
        self.pct_levels = pct_levels or [1, 2, 3, 4, 5]
        self.history_window = history_window
        
        # History for each metric
        self.imbalance_history: Dict[int, List[float]] = {pct: [] for pct in self.pct_levels}
        self.depth_history: Dict[int, List[Tuple[float, float]]] = {pct: [] for pct in self.pct_levels}
    
    def update(self, order_book: Dict) -> Dict:
        """
        Process new order book snapshot and return depth metrics.
        
        Args:
            order_book: Order book dictionary from WebSocket
            
        Returns:
            Dictionary with depth signals and metrics
        """
        rows = self.converter.convert_live_orderbook(order_book)
        
        if not rows:
            return self._empty_metrics()
        
        # Organize rows by percentage
        bid_depth = {}
        ask_depth = {}
        bid_notional = {}
        ask_notional = {}
        
        for row in rows:
            if row.percentage < 0:
                bid_depth[abs(row.percentage)] = row.depth
                bid_notional[abs(row.percentage)] = row.notional
            else:
                ask_depth[row.percentage] = row.depth
                ask_notional[row.percentage] = row.notional
        
        # Calculate imbalances at each level
        imbalances = {}
        for pct in self.pct_levels:
            bid = bid_depth.get(pct, 0)
            ask = ask_depth.get(pct, 0)
            total = bid + ask
            
            if total > 0:
                imbalance = (bid - ask) / total
            else:
                imbalance = 0.0
            
            imbalances[pct] = imbalance
            
            # Update history
            self.imbalance_history[pct].append(imbalance)
            if len(self.imbalance_history[pct]) > self.history_window:
                self.imbalance_history[pct].pop(0)
            
            self.depth_history[pct].append((bid, ask))
            if len(self.depth_history[pct]) > self.history_window:
                self.depth_history[pct].pop(0)
        
        # Calculate weighted signal (same as BookDepthAnalyzer)
        signal_weights = {1: 0.35, 2: 0.30, 3: 0.20, 4: 0.10, 5: 0.05}
        weighted_signal = sum(
            imbalances.get(pct, 0) * signal_weights.get(pct, 0)
            for pct in self.pct_levels
        )
        
        # Calculate total depth
        total_bid = sum(bid_depth.values())
        total_ask = sum(ask_depth.values())
        total_bid_notional = sum(bid_notional.values())
        total_ask_notional = sum(ask_notional.values())
        
        return {
            'imbalance_1pct': imbalances.get(1, 0),
            'imbalance_2pct': imbalances.get(2, 0),
            'imbalance_3pct': imbalances.get(3, 0),
            'imbalance_5pct': imbalances.get(5, 0),
            'depth_signal': weighted_signal,
            'total_bid_depth': total_bid,
            'total_ask_depth': total_ask,
            'total_bid_notional': total_bid_notional,
            'total_ask_notional': total_ask_notional,
            'bid_depth_by_pct': bid_depth,
            'ask_depth_by_pct': ask_depth
        }
    
    def _empty_metrics(self) -> Dict:
        """Return empty metrics dictionary"""
        return {
            'imbalance_1pct': 0,
            'imbalance_2pct': 0,
            'imbalance_3pct': 0,
            'imbalance_5pct': 0,
            'depth_signal': 0,
            'total_bid_depth': 0,
            'total_ask_depth': 0,
            'total_bid_notional': 0,
            'total_ask_notional': 0,
            'bid_depth_by_pct': {},
            'ask_depth_by_pct': {}
        }
    
    def get_signal_trend(self, window: int = 10) -> float:
        """
        Get trend of depth signal over recent history.
        
        Returns:
            Positive = increasing bid pressure, Negative = increasing ask pressure
        """
        if len(self.imbalance_history.get(1, [])) < window:
            return 0.0
        
        recent = self.imbalance_history[1][-window:]
        if len(recent) < 2:
            return 0.0
        
        # Simple linear regression slope
        x = np.arange(len(recent))
        slope = np.polyfit(x, recent, 1)[0]
        
        return slope


def convert_orderbook_to_depth_cli():
    """Command-line interface for converting order book files"""
    import argparse
    
    parser = argparse.ArgumentParser(
        description='Convert order book HDF5 to depth percentage format'
    )
    parser.add_argument('input', help='Input HDF5 file (order book format)')
    parser.add_argument('--output', '-o', help='Output HDF5 file (optional)')
    parser.add_argument('--levels', '-l', type=int, nargs='+', default=[1, 2, 3, 4, 5],
                       help='Percentage levels to calculate')
    
    args = parser.parse_args()
    
    # Generate output path if not provided
    if not args.output:
        input_path = Path(args.input)
        args.output = str(input_path.parent / f"{input_path.stem}_depth_pct.h5")
    
    converter = OrderBookToDepthConverter(pct_levels=args.levels)
    df = converter.convert_hdf5_file(args.input, args.output)
    
    print(f"\nConversion complete!")
    print(f"Input: {args.input}")
    print(f"Output: {args.output}")
    print(f"Rows: {len(df)}")
    print(f"Unique timestamps: {df['timestamp'].nunique()}")
    print(f"\nSample data:")
    print(df.head(10).to_string())


if __name__ == '__main__':
    convert_orderbook_to_depth_cli()
