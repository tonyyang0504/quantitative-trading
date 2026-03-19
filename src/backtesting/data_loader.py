"""
Historical Data Loader

Efficient loading of historical trade, order book, and market data from HDF5 files.
Supports streaming for memory-efficient processing of large datasets.
"""

import h5py
import numpy as np
import pandas as pd
import logging
from pathlib import Path
from typing import Dict, List, Optional, Iterator, Tuple, Union
from dataclasses import dataclass
from datetime import datetime


logger = logging.getLogger(__name__)


@dataclass
class TradeData:
    """Container for trade data"""
    timestamps: np.ndarray
    prices: np.ndarray
    quantities: np.ndarray
    sides: np.ndarray  # 'buy' or 'sell'
    trade_ids: np.ndarray
    
    def __len__(self):
        return len(self.timestamps)
    
    def to_dataframe(self) -> pd.DataFrame:
        """Convert to pandas DataFrame"""
        return pd.DataFrame({
            'timestamp': pd.to_datetime(self.timestamps, unit='s'),
            'price': self.prices,
            'quantity': self.quantities,
            'side': self.sides,
            'trade_id': self.trade_ids,
            'notional': self.prices * self.quantities
        })
    
    def get_time_range(self) -> Tuple[datetime, datetime]:
        """Get the time range of the data"""
        start = datetime.fromtimestamp(self.timestamps[0])
        end = datetime.fromtimestamp(self.timestamps[-1])
        return start, end


@dataclass
class OrderBookSnapshot:
    """Container for order book snapshot"""
    timestamp: float
    bids: np.ndarray  # Shape: (levels, 2) - [price, quantity]
    asks: np.ndarray  # Shape: (levels, 2) - [price, quantity]
    
    @property
    def mid_price(self) -> float:
        """Calculate mid price"""
        if len(self.bids) > 0 and len(self.asks) > 0:
            return (self.bids[0, 0] + self.asks[0, 0]) / 2
        return 0.0
    
    @property
    def spread(self) -> float:
        """Calculate bid-ask spread"""
        if len(self.bids) > 0 and len(self.asks) > 0:
            return self.asks[0, 0] - self.bids[0, 0]
        return 0.0
    
    @property
    def spread_bps(self) -> float:
        """Calculate spread in basis points"""
        mid = self.mid_price
        if mid > 0:
            return (self.spread / mid) * 10000
        return 0.0


class HistoricalDataLoader:
    """
    Efficient loader for historical trading data from HDF5 files.
    
    Supports:
    - Trade data loading with filtering
    - Order book snapshot loading
    - Streaming for large datasets
    - Time-based slicing
    - Multi-symbol loading
    """
    
    def __init__(self, data_dir: str = "data"):
        """
        Initialize data loader.
        
        Args:
            data_dir: Directory containing HDF5 data files
        """
        self.data_dir = Path(data_dir)
        if not self.data_dir.exists():
            raise ValueError(f"Data directory not found: {data_dir}")
        
        self._file_cache: Dict[str, h5py.File] = {}
        self._symbol_files: Dict[str, Path] = {}
        self._scan_data_files()
    
    def _scan_data_files(self):
        """Scan data directory for available files"""
        for filepath in self.data_dir.glob("*.h5"):
            filename = filepath.name
            # Parse filename: {exchange}_{market}_{datatype}_{symbol}[_rest].h5
            parts = filename.replace('.h5', '').replace('_rest', '').split('_')
            if len(parts) >= 4:
                symbol = parts[3]
                data_type = parts[2]
                key = f"{symbol}_{data_type}"
                self._symbol_files[key] = filepath
                logger.debug(f"Found data file: {key} -> {filepath}")
    
    def get_available_symbols(self, data_type: str = 'trades') -> List[str]:
        """Get list of available symbols for a data type"""
        symbols = []
        for key in self._symbol_files:
            if key.endswith(f'_{data_type}'):
                symbol = key.replace(f'_{data_type}', '')
                symbols.append(symbol)
        return sorted(symbols)
    
    def get_data_info(self, symbol: str, data_type: str = 'trades') -> Dict:
        """Get information about available data for a symbol"""
        key = f"{symbol}_{data_type}"
        if key not in self._symbol_files:
            return {'error': f'No {data_type} data found for {symbol}'}
        
        filepath = self._symbol_files[key]
        
        with h5py.File(filepath, 'r') as f:
            if data_type not in f:
                return {'error': f'No {data_type} dataset in file'}
            
            dataset = f[data_type]
            total_records = len(dataset)
            
            if total_records == 0:
                return {
                    'symbol': symbol,
                    'data_type': data_type,
                    'total_records': 0
                }
            
            timestamps = dataset['timestamp']
            first_ts = timestamps[0]
            last_ts = timestamps[-1]
            
            return {
                'symbol': symbol,
                'data_type': data_type,
                'filepath': str(filepath),
                'total_records': total_records,
                'start_time': datetime.fromtimestamp(first_ts).isoformat(),
                'end_time': datetime.fromtimestamp(last_ts).isoformat(),
                'duration_hours': (last_ts - first_ts) / 3600,
                'file_size_mb': filepath.stat().st_size / (1024 * 1024)
            }
    
    def load_trades(
        self,
        symbol: str,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        limit: Optional[int] = None
    ) -> TradeData:
        """
        Load trade data for a symbol.
        
        Args:
            symbol: Trading symbol (e.g., 'BTCUSDT')
            start_time: Start time filter (optional)
            end_time: End time filter (optional)
            limit: Maximum number of trades to load (optional)
            
        Returns:
            TradeData object containing trade records
        """
        key = f"{symbol}_trades"
        if key not in self._symbol_files:
            raise ValueError(f"No trade data found for {symbol}")
        
        filepath = self._symbol_files[key]
        
        with h5py.File(filepath, 'r') as f:
            if 'trades' not in f:
                raise ValueError(f"No trades dataset in file for {symbol}")
            
            trades = f['trades']
            timestamps = trades['timestamp'][:]
            
            # Apply time filters
            mask = np.ones(len(timestamps), dtype=bool)
            
            if start_time is not None:
                start_ts = start_time.timestamp()
                mask &= (timestamps >= start_ts)
            
            if end_time is not None:
                end_ts = end_time.timestamp()
                mask &= (timestamps <= end_ts)
            
            indices = np.where(mask)[0]
            
            if limit is not None and len(indices) > limit:
                indices = indices[:limit]
            
            # Load filtered data
            return TradeData(
                timestamps=timestamps[indices],
                prices=trades['price'][indices],
                quantities=trades['quantity'][indices],
                sides=trades['side'][indices].astype(str),
                trade_ids=trades['order_id'][indices]
            )
    
    def stream_trades(
        self,
        symbol: str,
        chunk_size: int = 100000,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> Iterator[TradeData]:
        """
        Stream trade data in chunks for memory-efficient processing.
        
        Args:
            symbol: Trading symbol
            chunk_size: Number of trades per chunk
            start_time: Start time filter
            end_time: End time filter
            
        Yields:
            TradeData chunks
        """
        key = f"{symbol}_trades"
        if key not in self._symbol_files:
            raise ValueError(f"No trade data found for {symbol}")
        
        filepath = self._symbol_files[key]
        
        with h5py.File(filepath, 'r') as f:
            if 'trades' not in f:
                raise ValueError(f"No trades dataset in file for {symbol}")
            
            trades = f['trades']
            total = len(trades)
            
            start_idx = 0
            end_idx = total
            
            # Find start/end indices based on time
            if start_time is not None or end_time is not None:
                timestamps = trades['timestamp'][:]
                
                if start_time is not None:
                    start_ts = start_time.timestamp()
                    start_idx = np.searchsorted(timestamps, start_ts)
                
                if end_time is not None:
                    end_ts = end_time.timestamp()
                    end_idx = np.searchsorted(timestamps, end_ts, side='right')
            
            # Stream in chunks
            for i in range(start_idx, end_idx, chunk_size):
                chunk_end = min(i + chunk_size, end_idx)
                
                yield TradeData(
                    timestamps=trades['timestamp'][i:chunk_end],
                    prices=trades['price'][i:chunk_end],
                    quantities=trades['quantity'][i:chunk_end],
                    sides=trades['side'][i:chunk_end].astype(str),
                    trade_ids=trades['order_id'][i:chunk_end]
                )
    
    def load_trades_as_dataframe(
        self,
        symbol: str,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        resample: Optional[str] = None
    ) -> pd.DataFrame:
        """
        Load trade data as a pandas DataFrame.
        
        Args:
            symbol: Trading symbol
            start_time: Start time filter
            end_time: End time filter
            resample: Resample frequency (e.g., '1min', '5min', '1H')
            
        Returns:
            DataFrame with trade data
        """
        trades = self.load_trades(symbol, start_time, end_time)
        df = trades.to_dataframe()
        df.set_index('timestamp', inplace=True)
        
        if resample:
            # Aggregate into OHLCV bars
            ohlcv = df.groupby(pd.Grouper(freq=resample)).agg({
                'price': ['first', 'max', 'min', 'last'],
                'quantity': 'sum',
                'notional': 'sum',
                'trade_id': 'count'
            })
            ohlcv.columns = ['open', 'high', 'low', 'close', 'volume', 'notional', 'trade_count']
            
            # Add buy/sell volume
            buy_vol = df[df['side'] == 'buy'].groupby(pd.Grouper(freq=resample))['quantity'].sum()
            sell_vol = df[df['side'] == 'sell'].groupby(pd.Grouper(freq=resample))['quantity'].sum()
            
            ohlcv['buy_volume'] = buy_vol
            ohlcv['sell_volume'] = sell_vol
            ohlcv['volume_imbalance'] = (ohlcv['buy_volume'] - ohlcv['sell_volume']) / ohlcv['volume'].replace(0, 1)
            
            return ohlcv.dropna()
        
        return df
    
    def load_multi_symbol(
        self,
        symbols: List[str],
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        data_type: str = 'trades'
    ) -> Dict[str, Union[TradeData, pd.DataFrame]]:
        """
        Load data for multiple symbols.
        
        Args:
            symbols: List of trading symbols
            start_time: Start time filter
            end_time: End time filter
            data_type: Type of data to load ('trades')
            
        Returns:
            Dictionary mapping symbol to data
        """
        result = {}
        for symbol in symbols:
            try:
                if data_type == 'trades':
                    result[symbol] = self.load_trades(symbol, start_time, end_time)
                logger.info(f"Loaded {len(result[symbol])} records for {symbol}")
            except Exception as e:
                logger.warning(f"Failed to load {data_type} for {symbol}: {e}")
        
        return result
    
    def close(self):
        """Close any cached file handles"""
        for f in self._file_cache.values():
            try:
                f.close()
            except:
                pass
        self._file_cache.clear()
    
    def __enter__(self):
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        self.close()


def create_volume_bars(
    trades: TradeData,
    bar_size: float = 1000.0,
    bar_type: str = 'volume'
) -> pd.DataFrame:
    """
    Create volume bars from trade data.
    
    Args:
        trades: Trade data
        bar_size: Size of each bar (volume or notional)
        bar_type: 'volume' or 'notional'
        
    Returns:
        DataFrame with volume bars
    """
    df = trades.to_dataframe()
    
    if bar_type == 'volume':
        cumsum = df['quantity'].cumsum()
    else:  # notional
        cumsum = df['notional'].cumsum()
    
    # Assign bar index
    df['bar_idx'] = (cumsum / bar_size).astype(int)
    
    # Aggregate by bar
    bars = df.groupby('bar_idx').agg({
        'timestamp': 'first',
        'price': ['first', 'max', 'min', 'last'],
        'quantity': 'sum',
        'notional': 'sum',
        'trade_id': 'count'
    })
    
    bars.columns = ['timestamp', 'open', 'high', 'low', 'close', 'volume', 'notional', 'trade_count']
    bars.set_index('timestamp', inplace=True)
    
    return bars


def create_tick_bars(trades: TradeData, ticks_per_bar: int = 100) -> pd.DataFrame:
    """
    Create tick bars (fixed number of trades per bar).
    
    Args:
        trades: Trade data
        ticks_per_bar: Number of trades per bar
        
    Returns:
        DataFrame with tick bars
    """
    df = trades.to_dataframe()
    df['bar_idx'] = np.arange(len(df)) // ticks_per_bar
    
    bars = df.groupby('bar_idx').agg({
        'timestamp': 'first',
        'price': ['first', 'max', 'min', 'last'],
        'quantity': 'sum',
        'notional': 'sum'
    })
    
    bars.columns = ['timestamp', 'open', 'high', 'low', 'close', 'volume', 'notional']
    bars['trade_count'] = ticks_per_bar
    bars.set_index('timestamp', inplace=True)
    
    return bars


@dataclass
class BookDepthData:
    """Container for book depth data"""
    timestamps: np.ndarray      # Unix timestamps
    percentages: np.ndarray     # Percentage levels (-5 to +5)
    depths: np.ndarray          # Cumulative depth at each level
    notionals: np.ndarray       # Cumulative notional at each level
    
    def __len__(self):
        return len(self.timestamps)
    
    def to_dataframe(self) -> pd.DataFrame:
        """Convert to pandas DataFrame"""
        return pd.DataFrame({
            'timestamp': pd.to_datetime(self.timestamps, unit='s'),
            'percentage': self.percentages,
            'depth': self.depths,
            'notional': self.notionals
        })
    
    def get_unique_timestamps(self) -> np.ndarray:
        """Get unique timestamps (snapshot times)"""
        return np.unique(self.timestamps)
    
    def get_snapshot_count(self) -> int:
        """Get number of unique snapshots"""
        return len(self.get_unique_timestamps())
    
    def get_time_range(self) -> Tuple[datetime, datetime]:
        """Get the time range of the data"""
        start = datetime.fromtimestamp(self.timestamps.min())
        end = datetime.fromtimestamp(self.timestamps.max())
        return start, end


class BookDepthLoader:
    """
    Loader for book depth data from HDF5 files.
    
    Book depth data contains percentage-based depth snapshots:
    - timestamp: When snapshot was taken
    - percentage: Distance from mid-price (-5 to +5, excluding 0)
    - depth: Cumulative quantity at that percentage level
    - notional: Cumulative notional value at that level
    """
    
    def __init__(self, data_dir: str = "data"):
        """
        Initialize book depth loader.
        
        Args:
            data_dir: Directory containing HDF5 data files
        """
        self.data_dir = Path(data_dir)
        if not self.data_dir.exists():
            raise ValueError(f"Data directory not found: {data_dir}")
        
        self._symbol_files: Dict[str, Path] = {}
        self._scan_data_files()
    
    def _scan_data_files(self):
        """Scan data directory for book depth files"""
        # Pattern: binance_{market}_bookdepth_{symbol}.h5
        for filepath in self.data_dir.glob("*bookdepth*.h5"):
            filename = filepath.name
            # Extract symbol from filename
            parts = filename.replace('.h5', '').split('_')
            if len(parts) >= 4:
                symbol = parts[-1].upper()
                market = parts[1]
                key = f"{symbol}_{market}"
                self._symbol_files[key] = filepath
                logger.debug(f"Found book depth file: {key} -> {filepath}")
    
    def get_available_symbols(self, market: str = 'futures') -> List[str]:
        """Get list of available symbols"""
        symbols = []
        for key in self._symbol_files:
            if key.endswith(f'_{market}'):
                symbol = key.replace(f'_{market}', '')
                symbols.append(symbol)
        return sorted(symbols)
    
    def get_data_info(self, symbol: str, market: str = 'futures') -> Dict:
        """Get information about available book depth data"""
        key = f"{symbol.upper()}_{market}"
        if key not in self._symbol_files:
            return {'error': f'No book depth data found for {symbol} ({market})'}
        
        filepath = self._symbol_files[key]
        
        with h5py.File(filepath, 'r') as f:
            if 'book_depth' not in f:
                return {'error': 'No book_depth dataset in file'}
            
            ds = f['book_depth']
            total_rows = len(ds)
            
            if total_rows == 0:
                return {
                    'symbol': symbol,
                    'market': market,
                    'total_rows': 0
                }
            
            # Get metadata
            attrs = dict(ds.attrs)
            
            return {
                'symbol': symbol,
                'market': market,
                'filepath': str(filepath),
                'total_rows': total_rows,
                'total_snapshots': attrs.get('total_snapshots', 0),
                'start_time': datetime.fromtimestamp(attrs.get('start_timestamp', 0)).isoformat(),
                'end_time': datetime.fromtimestamp(attrs.get('end_timestamp', 0)).isoformat(),
                'file_size_mb': filepath.stat().st_size / (1024 * 1024)
            }
    
    def load_book_depth(
        self,
        symbol: str,
        market: str = 'futures',
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> BookDepthData:
        """
        Load book depth data for a symbol.
        
        Args:
            symbol: Trading symbol (e.g., 'BTCUSDT')
            market: Market type ('futures' or 'spot')
            start_time: Start time filter (optional)
            end_time: End time filter (optional)
            
        Returns:
            BookDepthData object
        """
        key = f"{symbol.upper()}_{market}"
        if key not in self._symbol_files:
            raise ValueError(f"No book depth data found for {symbol} ({market})")
        
        filepath = self._symbol_files[key]
        
        with h5py.File(filepath, 'r') as f:
            if 'book_depth' not in f:
                raise ValueError(f"No book_depth dataset in file for {symbol}")
            
            ds = f['book_depth']
            
            # Load all data first
            data = ds[:]
            timestamps = data['timestamp']
            
            # Apply time filters
            mask = np.ones(len(timestamps), dtype=bool)
            
            if start_time is not None:
                start_ts = int(start_time.timestamp())
                mask &= (timestamps >= start_ts)
            
            if end_time is not None:
                end_ts = int(end_time.timestamp())
                mask &= (timestamps <= end_ts)
            
            # Filter data
            filtered = data[mask]
            
            return BookDepthData(
                timestamps=filtered['timestamp'],
                percentages=filtered['percentage'],
                depths=filtered['depth'],
                notionals=filtered['notional']
            )
    
    def stream_book_depth(
        self,
        symbol: str,
        market: str = 'futures',
        chunk_size: int = 100000,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> Iterator[BookDepthData]:
        """
        Stream book depth data in chunks.
        
        Args:
            symbol: Trading symbol
            market: Market type
            chunk_size: Number of rows per chunk
            start_time: Start time filter
            end_time: End time filter
            
        Yields:
            BookDepthData chunks
        """
        key = f"{symbol.upper()}_{market}"
        if key not in self._symbol_files:
            raise ValueError(f"No book depth data found for {symbol} ({market})")
        
        filepath = self._symbol_files[key]
        
        with h5py.File(filepath, 'r') as f:
            if 'book_depth' not in f:
                raise ValueError(f"No book_depth dataset in file for {symbol}")
            
            ds = f['book_depth']
            total = len(ds)
            
            start_idx = 0
            end_idx = total
            
            # Find start/end indices based on time
            if start_time is not None or end_time is not None:
                timestamps = ds['timestamp'][:]
                
                if start_time is not None:
                    start_ts = int(start_time.timestamp())
                    start_idx = np.searchsorted(timestamps, start_ts)
                
                if end_time is not None:
                    end_ts = int(end_time.timestamp())
                    end_idx = np.searchsorted(timestamps, end_ts, side='right')
            
            # Stream in chunks
            for i in range(start_idx, end_idx, chunk_size):
                chunk_end = min(i + chunk_size, end_idx)
                chunk = ds[i:chunk_end]
                
                yield BookDepthData(
                    timestamps=chunk['timestamp'],
                    percentages=chunk['percentage'],
                    depths=chunk['depth'],
                    notionals=chunk['notional']
                )
    
    def load_as_dataframe(
        self,
        symbol: str,
        market: str = 'futures',
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> pd.DataFrame:
        """
        Load book depth data as pandas DataFrame.
        
        Args:
            symbol: Trading symbol
            market: Market type
            start_time: Start time filter
            end_time: End time filter
            
        Returns:
            DataFrame with book depth data
        """
        data = self.load_book_depth(symbol, market, start_time, end_time)
        return data.to_dataframe()
    
    def load_pivoted(
        self,
        symbol: str,
        market: str = 'futures',
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None
    ) -> pd.DataFrame:
        """
        Load book depth data pivoted by percentage level.
        
        Returns DataFrame with columns:
        - timestamp (index)
        - depth_-5, depth_-4, ..., depth_4, depth_5
        - notional_-5, notional_-4, ..., notional_4, notional_5
        
        This format is more convenient for analysis.
        """
        df = self.load_as_dataframe(symbol, market, start_time, end_time)
        
        # Pivot depth
        depth_pivot = df.pivot(
            index='timestamp',
            columns='percentage',
            values='depth'
        )
        depth_pivot.columns = [f'depth_{int(c)}' for c in depth_pivot.columns]
        
        # Pivot notional
        notional_pivot = df.pivot(
            index='timestamp',
            columns='percentage',
            values='notional'
        )
        notional_pivot.columns = [f'notional_{int(c)}' for c in notional_pivot.columns]
        
        # Combine
        result = pd.concat([depth_pivot, notional_pivot], axis=1)
        
        return result


@dataclass
class BookTickerData:
    """Container for book ticker data (best bid/ask)"""
    timestamps: np.ndarray      # Unix timestamps
    update_ids: np.ndarray      # Update IDs
    best_bid_prices: np.ndarray
    best_bid_qtys: np.ndarray
    best_ask_prices: np.ndarray
    best_ask_qtys: np.ndarray
    
    def __len__(self):
        return len(self.timestamps)
    
    def to_dataframe(self) -> pd.DataFrame:
        """Convert to pandas DataFrame"""
        df = pd.DataFrame({
            'timestamp': pd.to_datetime(self.timestamps, unit='s'),
            'update_id': self.update_ids,
            'best_bid_price': self.best_bid_prices,
            'best_bid_qty': self.best_bid_qtys,
            'best_ask_price': self.best_ask_prices,
            'best_ask_qty': self.best_ask_qtys
        })
        
        # Add derived columns
        df['mid_price'] = (df['best_bid_price'] + df['best_ask_price']) / 2
        df['spread'] = df['best_ask_price'] - df['best_bid_price']
        df['spread_bps'] = (df['spread'] / df['mid_price'].replace(0, np.nan)).fillna(0) * 10000
        
        return df
    
    def get_time_range(self) -> Tuple[datetime, datetime]:
        """Get the time range of the data"""
        start = datetime.fromtimestamp(self.timestamps.min())
        end = datetime.fromtimestamp(self.timestamps.max())
        return start, end


class BookTickerLoader:
    """
    Loader for book ticker data (best bid/ask) from HDF5 files.
    
    Book ticker data contains:
    - timestamp: When snapshot was taken
    - update_id: Sequence ID
    - best_bid_price, best_bid_qty: Best bid
    - best_ask_price, best_ask_qty: Best ask
    """
    
    def __init__(self, data_dir: str = "data"):
        """
        Initialize book ticker loader.
        
        Args:
            data_dir: Directory containing HDF5 data files
        """
        self.data_dir = Path(data_dir)
        if not self.data_dir.exists():
            raise ValueError(f"Data directory not found: {data_dir}")
        
        self._symbol_files: Dict[str, Path] = {}
        self._scan_data_files()
    
    def _scan_data_files(self):
        """Scan data directory for book ticker files"""
        # Pattern: binance_{market}_bookticker_{symbol}.h5
        for filepath in self.data_dir.glob("*bookticker*.h5"):
            filename = filepath.name
            parts = filename.replace('.h5', '').split('_')
            if len(parts) >= 4:
                symbol = parts[-1].upper()
                market = parts[1]
                key = f"{symbol}_{market}"
                self._symbol_files[key] = filepath
                logger.debug(f"Found book ticker file: {key} -> {filepath}")
    
    def get_available_symbols(self, market: str = 'futures') -> List[str]:
        """Get list of available symbols"""
        symbols = []
        for key in self._symbol_files:
            if key.endswith(f'_{market}'):
                symbol = key.replace(f'_{market}', '')
                symbols.append(symbol)
        return sorted(symbols)
    
    def get_data_info(self, symbol: str, market: str = 'futures') -> Dict:
        """Get information about available book ticker data"""
        key = f"{symbol.upper()}_{market}"
        if key not in self._symbol_files:
            return {'error': f'No book ticker data found for {symbol} ({market})'}
        
        filepath = self._symbol_files[key]
        
        with h5py.File(filepath, 'r') as f:
            if 'book_ticker' not in f:
                return {'error': 'No book_ticker dataset in file'}
            
            ds = f['book_ticker']
            total_rows = len(ds)
            
            if total_rows == 0:
                return {
                    'symbol': symbol,
                    'market': market,
                    'total_rows': 0
                }
            
            attrs = dict(ds.attrs)
            
            return {
                'symbol': symbol,
                'market': market,
                'filepath': str(filepath),
                'total_rows': total_rows,
                'start_time': datetime.fromtimestamp(attrs.get('start_timestamp', 0)).isoformat(),
                'end_time': datetime.fromtimestamp(attrs.get('end_timestamp', 0)).isoformat(),
                'file_size_mb': filepath.stat().st_size / (1024 * 1024)
            }
    
    def load_book_ticker(
        self,
        symbol: str,
        market: str = 'futures',
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        downsample: Optional[int] = None
    ) -> BookTickerData:
        """
        Load book ticker data for a symbol.
        
        Args:
            symbol: Trading symbol (e.g., 'BTCUSDT')
            market: Market type ('futures' or 'spot')
            start_time: Start time filter (optional)
            end_time: End time filter (optional)
            downsample: Keep every Nth record (for large datasets)
            
        Returns:
            BookTickerData object
        """
        key = f"{symbol.upper()}_{market}"
        if key not in self._symbol_files:
            raise ValueError(f"No book ticker data found for {symbol} ({market})")
        
        filepath = self._symbol_files[key]
        
        with h5py.File(filepath, 'r') as f:
            if 'book_ticker' not in f:
                raise ValueError(f"No book_ticker dataset in file for {symbol}")
            
            ds = f['book_ticker']
            data = ds[:]
            timestamps = data['timestamp']
            
            # Apply time filters
            mask = np.ones(len(timestamps), dtype=bool)
            
            if start_time is not None:
                start_ts = int(start_time.timestamp())
                mask &= (timestamps >= start_ts)
            
            if end_time is not None:
                end_ts = int(end_time.timestamp())
                mask &= (timestamps <= end_ts)
            
            filtered = data[mask]
            
            # Optional downsampling for large datasets
            if downsample and downsample > 1:
                filtered = filtered[::downsample]
            
            return BookTickerData(
                timestamps=filtered['timestamp'],
                update_ids=filtered['update_id'],
                best_bid_prices=filtered['best_bid_price'],
                best_bid_qtys=filtered['best_bid_qty'],
                best_ask_prices=filtered['best_ask_price'],
                best_ask_qtys=filtered['best_ask_qty']
            )
    
    def load_as_dataframe(
        self,
        symbol: str,
        market: str = 'futures',
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        downsample: Optional[int] = None
    ) -> pd.DataFrame:
        """Load book ticker data as pandas DataFrame."""
        data = self.load_book_ticker(symbol, market, start_time, end_time, downsample)
        return data.to_dataframe()


class CombinedOrderBookLoader:
    """
    Combined loader for both bookDepth and bookTicker data.
    
    Provides synchronized access to both data types for a symbol.
    """
    
    def __init__(self, data_dir: str = "data"):
        """Initialize combined loader."""
        self.data_dir = Path(data_dir)
        self.depth_loader = BookDepthLoader(data_dir)
        self.ticker_loader = BookTickerLoader(data_dir)
    
    def get_available_symbols(self, market: str = 'futures') -> Dict[str, List[str]]:
        """
        Get available symbols for each data type.
        
        Returns:
            Dict with 'depth', 'ticker', and 'both' keys
        """
        depth_symbols = set(self.depth_loader.get_available_symbols(market))
        ticker_symbols = set(self.ticker_loader.get_available_symbols(market))
        
        return {
            'depth': sorted(depth_symbols),
            'ticker': sorted(ticker_symbols),
            'both': sorted(depth_symbols & ticker_symbols)
        }
    
    def get_data_info(self, symbol: str, market: str = 'futures') -> Dict:
        """Get info for both data types."""
        return {
            'depth': self.depth_loader.get_data_info(symbol, market),
            'ticker': self.ticker_loader.get_data_info(symbol, market)
        }
    
    def load_combined(
        self,
        symbol: str,
        market: str = 'futures',
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        ticker_downsample: Optional[int] = 100  # Ticker has many more records
    ) -> Tuple[Optional[BookDepthData], Optional[BookTickerData]]:
        """
        Load both data types for a symbol.
        
        Args:
            symbol: Trading symbol
            market: Market type
            start_time: Start time filter
            end_time: End time filter
            ticker_downsample: Downsample ticker data (default: every 100th record)
            
        Returns:
            Tuple of (BookDepthData, BookTickerData) - either can be None
        """
        depth_data = None
        ticker_data = None
        
        try:
            depth_data = self.depth_loader.load_book_depth(symbol, market, start_time, end_time)
        except ValueError as e:
            logger.warning(f"Could not load depth data: {e}")
        
        try:
            ticker_data = self.ticker_loader.load_book_ticker(
                symbol, market, start_time, end_time, ticker_downsample
            )
        except ValueError as e:
            logger.warning(f"Could not load ticker data: {e}")
        
        return depth_data, ticker_data
