"""
Collect Historical Trade Data from Binance REST API

This script collects historical trade data using Binance REST API to fill gaps in data.
Uses the aggTrades endpoint which provides aggregate trade data for the last year.

Binance aggTrades API:
- Endpoint: GET /fapi/v1/aggTrades (Futures) or /api/v3/aggTrades (Spot)
- Data retention: Up to 1 year
- Window limit: 1 hour max between startTime and endTime
- Rate limit: 20 weight per request
- Max trades per request: 1000

Usage:
    # Collect last 24 hours
    python scripts/collect_historical_trades.py --symbol BTCUSDT --market futures --hours 24
    
    # Collect specific time range
    python scripts/collect_historical_trades.py --symbol BTCUSDT --market futures --start "2025-11-28 00:00:00" --end "2025-11-28 23:59:59"
    
    # Collect for multiple symbols
    python scripts/collect_historical_trades.py --symbols BTCUSDT ETHUSDT SOLUSDT --market futures --hours 48
"""

import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).parent.parent
sys.path.insert(0, str(project_root))

import asyncio
import aiohttp
from aiohttp_socks import ProxyConnector
import argparse
import gc
import h5py
import json
import numpy as np
import logging
import os
import signal
import time
import traceback
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional, Union

from src.data.data_completeness_verifier import DataCompletenessVerifier
from src.utils.log_cleanup import cleanup_all_log_dirs

# Configure logging with file output
project_root = Path(__file__).parent.parent
log_dir = project_root / 'logs' / 'historical_trades'
log_dir.mkdir(parents=True, exist_ok=True)

log_filename = f"historical_trades_{datetime.now().strftime('%Y%m%d_%H')}.log"

# Create logger for this module
logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

# Remove any existing handlers to avoid duplicates
logger.handlers.clear()

# Create formatters and handlers
formatter = logging.Formatter('%(asctime)s - %(levelname)s - %(message)s')

# File handler
file_handler = logging.FileHandler(log_dir / log_filename)
file_handler.setLevel(logging.INFO)
file_handler.setFormatter(formatter)

# Console handler
console_handler = logging.StreamHandler()
console_handler.setLevel(logging.INFO)
console_handler.setFormatter(formatter)

# Add handlers to logger
logger.addHandler(file_handler)
logger.addHandler(console_handler)

# Prevent propagation to root logger (avoids duplicate logs)
logger.propagate = False

# Clean up old log files on startup (max 7 days, max 20 files per folder)
cleanup_all_log_dirs(project_root / 'logs', max_age_days=7, max_files=20)


# =============================================================================
# Proxy Configuration Helper
# =============================================================================

def normalize_proxy_url(proxy_value: str, default_scheme: str = 'http') -> str:
    """
    Normalize proxy input to standard URL format.
    
    Supports multiple input formats:
    - Standard URL: http://user:pass@host:port (returned as-is)
    - Standard URL: socks5://user:pass@host:port (returned as-is)
    - Compact format: host:port:user:pass (converted to URL)
    - Simple format: host:port (converted to URL without auth)
    
    Args:
        proxy_value: Proxy string in any supported format
        default_scheme: Default scheme to use if not specified (http, https, socks5)
    
    Returns:
        Normalized proxy URL or empty string if input is empty
    """
    if not proxy_value:
        return ''
    
    proxy_value = proxy_value.strip()
    
    # Already in URL format (has scheme)
    if '://' in proxy_value:
        return proxy_value
    
    parts = proxy_value.split(':')
    
    if len(parts) == 4:
        # Format: host:port:user:pass
        host, port, user, password = parts
        return f"{default_scheme}://{user}:{password}@{host}:{port}"
    elif len(parts) == 2:
        # Format: host:port (no auth)
        host, port = parts
        return f"{default_scheme}://{host}:{port}"
    else:
        # Unknown format, return as-is with scheme
        logger.warning(f"Unknown proxy format: {proxy_value}, using as-is")
        return f"{default_scheme}://{proxy_value}" if not proxy_value.startswith(default_scheme) else proxy_value


def parse_proxy_config(config: dict) -> dict:
    """
    Parse proxy configuration from config dict or environment variables.
    
    Supports proxy formats:
    - Standard URL: http://user:pass@host:port
    - Compact format: host:port:user:pass (auto-converted)
    
    Returns:
        dict with enabled, http_proxy, https_proxy, socks_proxy keys
    """
    proxy_config = config.get('proxy', {})
    
    enabled = proxy_config.get('enabled', False)
    
    # Get raw values
    raw_http = proxy_config.get('http_proxy', '') or os.environ.get('HTTP_PROXY', '') or os.environ.get('http_proxy', '')
    raw_https = proxy_config.get('https_proxy', '') or os.environ.get('HTTPS_PROXY', '') or os.environ.get('https_proxy', '')
    raw_socks = proxy_config.get('socks_proxy', '') or os.environ.get('SOCKS_PROXY', '') or os.environ.get('socks_proxy', '')
    
    # Normalize to URL format
    http_proxy = normalize_proxy_url(raw_http, 'http')
    https_proxy = normalize_proxy_url(raw_https, 'http') or http_proxy
    socks_proxy = normalize_proxy_url(raw_socks, 'socks5')
    
    return {
        'enabled': enabled,
        'http_proxy': http_proxy,
        'https_proxy': https_proxy,
        'socks_proxy': socks_proxy
    }


def create_http_session(proxy_config: dict) -> aiohttp.ClientSession:
    """
    Create an aiohttp ClientSession with optional proxy support.
    Uses aiohttp_socks ProxyConnector for both HTTP and SOCKS proxies.
    """
    if proxy_config.get('enabled') and proxy_config.get('http_proxy'):
        proxy_url = proxy_config['http_proxy']
        display_url = proxy_url.split('@')[-1] if '@' in proxy_url else proxy_url
        logger.info(f"Using HTTP proxy: {display_url}")
        
        # Use ProxyConnector for all proxy types (supports http, https, socks4, socks5)
        connector = ProxyConnector.from_url(proxy_url)
        return aiohttp.ClientSession(connector=connector)
    else:
        return aiohttp.ClientSession()


class BinanceHistoricalTradeCollector:
    """
    Collect historical trade data from Binance REST API
    
    Features:
    - 1-hour window strategy for complete data retrieval
    - Full pagination support (>1000 trades per window)
    - File rotation support (daily/weekly/monthly/yearly/none)
    - Resume from existing data
    - Automatic deduplication and verification
    - Gap detection and filling
    """
    
    def __init__(
        self, 
        market: str = 'futures',
        rotation: str = 'none',
        exchange: str = 'binance',
        proxy_config: Optional[dict] = None,
        shutdown_event: Optional[asyncio.Event] = None
    ):
        """
        Initialize the historical fetcher.
        
        Args:
            market: 'futures' or 'spot'
            rotation: File rotation strategy ('daily', 'weekly', 'monthly', 'yearly', 'none')
            exchange: Exchange name for file naming (default: 'binance')
            proxy_config: Proxy configuration dict with enabled, http_proxy, socks_proxy keys
            shutdown_event: Optional asyncio.Event for graceful shutdown
        """
        self.market = market
        self.rotation = rotation
        self.exchange = exchange
        self.proxy_config = proxy_config or {'enabled': False, 'http_proxy': '', 'https_proxy': '', 'socks_proxy': ''}
        self.shutdown_event = shutdown_event
        
        if market == 'futures':
            self.base_url = 'https://fapi.binance.com'
            self.trades_endpoint = '/fapi/v1/aggTrades'
        else:  # spot
            self.base_url = 'https://api.binance.com'
            self.trades_endpoint = '/api/v3/aggTrades'
        
        self.rate_limit_delay = 0.1  # 100ms between requests
        
        # Current rotation key (for file rotation tracking)
        self.current_rotation_key: Optional[str] = None
        
        # Data completeness verifier
        self.verifier = DataCompletenessVerifier()
        
        # Statistics tracking
        self.stats = {
            'trades_fetched': 0,
            'trades_saved': 0,
            'windows_processed': 0,
            'duplicates_removed': 0,
            'errors': 0,
            'gaps_filled': 0
        }
    
    # =========================================================================
    # File Rotation Methods
    # =========================================================================
    
    def _get_rotation_key(self, timestamp: Optional[float] = None) -> str:
        """
        Get the rotation key for the given timestamp.
        
        Args:
            timestamp: Unix timestamp (uses current time if None)
            
        Returns:
            Rotation key string (e.g., '2025-12-08' for daily)
        """
        if timestamp is None:
            timestamp = time.time()
        
        # Use UTC timezone for consistent file naming across different timezones
        dt = datetime.fromtimestamp(timestamp, tz=timezone.utc)
        
        if self.rotation == 'none':
            return 'all'
        elif self.rotation == 'daily':
            return dt.strftime('%Y-%m-%d')
        elif self.rotation == 'weekly':
            return dt.strftime('%Y-W%W')
        elif self.rotation == 'monthly':
            return dt.strftime('%Y-%m')
        elif self.rotation == 'yearly':
            return dt.strftime('%Y')
        else:
            return 'all'
    
    def _get_output_file_path(self, symbol: str, rotation_key: str) -> str:
        """
        Generate the output file path based on rotation settings.
        
        Structure: data/trades/{rotation}/{exchange}/{market}/{year}/{exchange}_{market}_trades_{symbol}_{rotation_key}.h5
        
        Args:
            symbol: Trading symbol
            rotation_key: The rotation key (date, week, month, year)
            
        Returns:
            Full path to the output file
        """
        symbol_lower = symbol.lower()
        
        if self.rotation == 'none':
            # Original behavior: single file in data folder
            data_dir = project_root / 'data'
            data_dir.mkdir(exist_ok=True)
            return str(data_dir / f'{self.exchange}_{self.market}_trades_{symbol_lower}_rest.h5')
        
        # Extract year from rotation key
        year = rotation_key[:4]
        
        # Build directory path: data/trades/{rotation}/{exchange}/{market}/{year}/
        data_dir = project_root / 'data' / 'trades' / self.rotation / self.exchange / self.market / year
        data_dir.mkdir(parents=True, exist_ok=True)
        
        # Filename: {exchange}_{market}_trades_{symbol}_{rotation_key}.h5
        filename = f'{self.exchange}_{self.market}_trades_{symbol_lower}_{rotation_key}.h5'
        
        return str(data_dir / filename)
    
    def _get_output_file_for_timestamp(self, symbol: str, timestamp: float) -> str:
        """
        Get the output file path for a specific timestamp.
        
        Args:
            symbol: Trading symbol
            timestamp: Unix timestamp in seconds
            
        Returns:
            Full path to the output file
        """
        rotation_key = self._get_rotation_key(timestamp)
        return self._get_output_file_path(symbol, rotation_key)
    
    # =========================================================================
    # REST API Methods
    # =========================================================================
        
    async def fetch_trades_page(
        self,
        session: aiohttp.ClientSession,
        symbol: str,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        from_id: Optional[int] = None
    ) -> List[Dict]:
        """
        Fetch one page of aggregate trades (max 1000)
        
        Args:
            session: aiohttp session
            symbol: Trading pair symbol
            start_time: Start timestamp in milliseconds (optional)
            end_time: End timestamp in milliseconds (optional)
            from_id: Trade ID to start from (optional, for pagination)
            
        Returns:
            List of trade dictionaries (max 1000)
        """
        url = f"{self.base_url}{self.trades_endpoint}"
        params = {'symbol': symbol, 'limit': 1000}
        
        # Use fromId for pagination (more reliable than time-based)
        if from_id is not None:
            params['fromId'] = from_id
        elif start_time is not None and end_time is not None:
            params['startTime'] = start_time
            params['endTime'] = end_time
        
        # Retry with exponential backoff
        for attempt in range(3):
            try:
                async with session.get(url, params=params, timeout=aiohttp.ClientTimeout(total=30)) as response:
                    if response.status == 200:
                        trades = await response.json()
                        return trades
                    elif response.status == 429:  # Rate limit
                        wait_time = min(60, 2 ** attempt * 10)
                        logger.warning(f"[{symbol}] Rate limit hit, waiting {wait_time}s (attempt {attempt + 1}/3)...")
                        await asyncio.sleep(wait_time)
                        continue
                    else:
                        logger.error(f"[{symbol}] Error fetching trades: HTTP {response.status}")
                        text = await response.text()
                        logger.error(f"[{symbol}] Response: {text}")
                        return []
            except asyncio.TimeoutError:
                logger.warning(f"[{symbol}] Timeout on attempt {attempt + 1}/3")
                await asyncio.sleep(2 ** attempt)
            except Exception as e:
                logger.error(f"[{symbol}] Exception fetching trades: {e}")
                self.stats['errors'] += 1
                await asyncio.sleep(1)
        
        logger.error(f"[{symbol}] Failed to fetch trades after 3 attempts")
        return []
    
    async def fetch_trades_complete(
        self,
        session: aiohttp.ClientSession,
        symbol: str,
        start_time: int,
        end_time: int
    ) -> List[Dict]:
        """
        Fetch ALL trades in a time window using pagination (handles >1000 trades)
        
        Args:
            session: aiohttp session
            symbol: Trading pair symbol
            start_time: Start timestamp in milliseconds
            end_time: End timestamp in milliseconds
            
        Returns:
            Complete list of all trades in the range
        """
        all_trades = []
        
        # First request with time range
        trades = await self.fetch_trades_page(session, symbol, start_time, end_time)
        
        if not trades:
            return all_trades
        
        all_trades.extend(trades)
        
        # Continue fetching if we hit the 1000 limit
        while len(trades) == 1000:
            # Check for shutdown signal
            if self.shutdown_event and self.shutdown_event.is_set():
                logger.warning(f"[{symbol}] Shutdown requested during pagination, returning partial data")
                return all_trades
            
            # Get last trade ID and timestamp
            last_trade = trades[-1]
            last_trade_id = last_trade['a']  # Aggregate trade ID
            last_timestamp = last_trade['T']  # Timestamp
            
            # Stop if we've passed the end time
            if last_timestamp >= end_time:
                # Filter out trades beyond end_time
                all_trades = [t for t in all_trades if t['T'] <= end_time]
                break
            
            # Fetch next page starting from last trade ID + 1
            await asyncio.sleep(self.rate_limit_delay)
            trades = await self.fetch_trades_page(session, symbol, from_id=last_trade_id + 1)
            
            if not trades:
                break
            
            # Filter trades within time range
            trades = [t for t in trades if t['T'] <= end_time]
            all_trades.extend(trades)
            
            if trades and trades[-1]['T'] >= end_time:
                break
        
        return all_trades
    
    async def fetch_trades_range(
        self,
        symbol: str,
        start_time: datetime,
        end_time: datetime,
        output_file: Optional[str] = None,
        save_immediately: bool = True,
        resume_from_id: Optional[int] = None
    ) -> List[Dict]:
        """
        Fetch ALL trades in a time range using pagination (complete data, no limit)
        
        Strategy:
        - Split into 1-hour windows (API restriction)
        - Use fromId pagination within each window to get ALL trades
        - Save immediately after each window to prevent data loss
        - Handles high-volume symbols with >1000 trades/hour
        - Supports resume from specific trade ID
        
        Args:
            symbol: Trading pair symbol
            start_time: Start datetime
            end_time: End datetime
            output_file: Output HDF5 file path (optional)
            save_immediately: Save after each window (default: True)
            resume_from_id: If provided, start fetching from this trade ID + 1
            
        Returns:
            Complete list of all trades in the range (no 1000-trade limit)
        """
        all_trades = []
        current_start = start_time
        total_windows = 0
        
        async with create_http_session(self.proxy_config) as session:
            # If resuming from trade ID, fetch from that ID first to skip to the right point
            if resume_from_id is not None:
                logger.info(f"[{symbol}] [RESUME] Starting from trade ID {resume_from_id + 1:,}")
                
                # Fetch from the resume ID to get trades after it
                initial_trades = await self.fetch_trades_page(session, symbol, from_id=resume_from_id + 1)
                
                if initial_trades:
                    # Filter to only include trades within our time range
                    end_ms = int(end_time.timestamp() * 1000)
                    initial_trades = [t for t in initial_trades if t['T'] <= end_ms]
                    
                    if initial_trades:
                        all_trades.extend(initial_trades)
                        self.stats['trades_fetched'] += len(initial_trades)
                        logger.info(f"[{symbol}] [RESUME] Retrieved {len(initial_trades)} trades from resume point")
                        
                        # Continue pagination if we hit 1000 limit
                        while len(initial_trades) == 1000:
                            # Check for shutdown signal
                            if self.shutdown_event and self.shutdown_event.is_set():
                                logger.warning(f"[{symbol}] Shutdown requested during resume pagination")
                                # Save what we have so far
                                if save_immediately and output_file and all_trades:
                                    self._save_trades_incremental(all_trades, symbol, start_time, end_time, output_file, "resume_interrupted")
                                return all_trades
                            
                            last_trade_id = initial_trades[-1]['a']
                            last_timestamp = initial_trades[-1]['T']
                            
                            if last_timestamp >= end_ms:
                                break
                            
                            await asyncio.sleep(self.rate_limit_delay)
                            initial_trades = await self.fetch_trades_page(session, symbol, from_id=last_trade_id + 1)
                            
                            if not initial_trades:
                                break
                            
                            initial_trades = [t for t in initial_trades if t['T'] <= end_ms]
                            all_trades.extend(initial_trades)
                            self.stats['trades_fetched'] += len(initial_trades)
                            
                            if initial_trades and initial_trades[-1]['T'] >= end_ms:
                                break
                        
                        # Save the resumed trades
                        if save_immediately and output_file and all_trades:
                            self._save_trades_incremental(all_trades, symbol, start_time, end_time, output_file, "resume")
                        
                        logger.info(f"[{symbol}] [RESUME] Total from resume: {len(all_trades):,} trades")
                        return all_trades
                    else:
                        logger.info(f"[{symbol}] [RESUME] No new trades after resume point within time range")
                        return all_trades
                else:
                    logger.info(f"[{symbol}] [RESUME] No trades found after resume ID, collection complete")
                    return all_trades
            
            # Normal time-window based fetching (no resume or fresh start)
            while current_start < end_time:
                # Check for shutdown signal
                if self.shutdown_event and self.shutdown_event.is_set():
                    logger.warning(f"[{symbol}] Shutdown requested, stopping fetch at window {total_windows}")
                    break
                
                # Calculate window end (max 1 hour for startTime/endTime)
                window_end = min(current_start + timedelta(hours=1), end_time)
                
                start_ms = int(current_start.timestamp() * 1000)
                end_ms = int(window_end.timestamp() * 1000)
                
                total_windows += 1
                logger.info(f"[{symbol}] Window {total_windows}: Fetching from {current_start.strftime('%H:%M:%S')} to {window_end.strftime('%H:%M:%S')}")
                
                # Fetch ALL trades in this window (handles >1000 with pagination)
                trades = await self.fetch_trades_complete(session, symbol, start_ms, end_ms)
                
                if trades:
                    all_trades.extend(trades)
                    self.stats['trades_fetched'] += len(trades)
                    self.stats['windows_processed'] += 1
                    logger.info(f"[{symbol}] [OK] Fetched {len(trades)} trades (total: {len(all_trades)})")
                    
                    # Warn if hitting 1000 limit suggests pagination worked
                    if len(trades) > 1000:
                        logger.info(f"[{symbol}] [PAGINATED] Retrieved {len(trades)} trades (>1000 limit)")
                    
                    # SAVE IMMEDIATELY after each window to prevent data loss
                    if save_immediately and output_file:
                        self._save_trades_incremental(trades, symbol, current_start, window_end, output_file, total_windows)
                else:
                    self.stats['windows_processed'] += 1
                    logger.info(f"[{symbol}] [EMPTY] No trades in this window")
                
                current_start = window_end
                await asyncio.sleep(self.rate_limit_delay)
        
        logger.info(f"[{symbol}] Total trades fetched: {len(all_trades)}")
        return all_trades
    
    def _save_trades_incremental(
        self,
        trades: List[Dict],
        symbol: str,
        start_time: datetime,
        end_time: datetime,
        output_file: str,
        window_number: Union[int, str]  # Can be int or string (e.g., "gap_1")
    ):
        """
        Save trades immediately after fetching each window.
        
        For daily/weekly/monthly rotation, trades are automatically split
        and saved to the correct file based on each trade's timestamp.
        
        Memory-efficient implementation:
        - Only loads a small overlap region for deduplication (not entire file)
        - Uses HDF5 resizable datasets to append without reloading
        - Handles files with millions of trades without memory issues
        """
        if not trades:
            return
        
        # For rotation modes other than 'none', we need to split trades by their rotation key
        if self.rotation != 'none':
            # Group trades by rotation key based on trade timestamp
            trades_by_key: Dict[str, List[Dict]] = {}
            for trade in trades:
                trade_ts = trade['T'] / 1000.0  # Convert ms to seconds
                rotation_key = self._get_rotation_key(trade_ts)
                if rotation_key not in trades_by_key:
                    trades_by_key[rotation_key] = []
                trades_by_key[rotation_key].append(trade)
            
            # Save each group to its corresponding file
            for rotation_key, grouped_trades in trades_by_key.items():
                target_file = self._get_output_file_path(symbol, rotation_key)
                self._save_trades_to_file(grouped_trades, symbol, target_file, f"{window_number}_{rotation_key}")
        else:
            # No rotation - save all to the single output file
            self._save_trades_to_file(trades, symbol, output_file, window_number)
    
    def _save_trades_to_file(
        self,
        trades: List[Dict],
        symbol: str,
        output_file: str,
        window_number: Union[int, str]
    ):
        """
        Save trades to a specific HDF5 file.
        
        This is the actual file writing logic, separated from the routing logic.
        """
        if not trades:
            return
        
        # Convert to array
        trade_array = self.convert_trades_to_array(trades)
        trade_array = np.sort(trade_array, order='timestamp')
        
        # Convert to HDF5 format
        dtype_for_hdf5 = [
            ('timestamp', 'f8'),
            ('order_id', 'i8'),
            ('price', 'f8'),
            ('quantity', 'f8'),
            ('side', 'S4'),
            ('fee', 'f8')
        ]
        
        trade_array_hdf5 = np.empty(len(trade_array), dtype=dtype_for_hdf5)
        trade_array_hdf5['timestamp'] = trade_array['timestamp']
        trade_array_hdf5['order_id'] = trade_array['order_id']
        trade_array_hdf5['price'] = trade_array['price']
        trade_array_hdf5['quantity'] = trade_array['quantity']
        trade_array_hdf5['side'] = trade_array['side'].astype('S4')
        trade_array_hdf5['fee'] = trade_array['fee']
        
        # Append or create
        mode = 'a' if Path(output_file).exists() else 'w'
        
        try:
            with h5py.File(output_file, mode) as f:
                if 'trades' in f:
                    dataset = f['trades']
                    existing_count = dataset.shape[0]
                    
                    # Check if dataset is resizable (has maxshape set)
                    is_resizable = dataset.maxshape[0] is None
                    
                    if not is_resizable:
                        # Legacy file - need to migrate to resizable format
                        # Read only the tail for deduplication (memory efficient)
                        logger.info(f"[{symbol}] [MIGRATE] Converting to resizable dataset format...")
                        
                        # Read tail for dedup check
                        overlap_check_size = min(existing_count, len(trade_array_hdf5) * 2, 200000)
                        if overlap_check_size > 0:
                            existing_tail = dataset[existing_count - overlap_check_size:]
                            existing_order_ids = set(existing_tail['order_id'])
                            new_order_ids = trade_array_hdf5['order_id']
                            mask = ~np.isin(new_order_ids, list(existing_order_ids))
                            unique_new_trades = trade_array_hdf5[mask]
                            duplicates_removed = len(trade_array_hdf5) - len(unique_new_trades)
                        else:
                            unique_new_trades = trade_array_hdf5
                            duplicates_removed = 0
                        
                        if len(unique_new_trades) > 0:
                            # Create new resizable dataset with existing data + new data
                            # Process in chunks to avoid memory issues
                            chunk_size = 5_000_000  # Process 5M trades at a time
                            
                            # Create temp dataset name
                            temp_name = 'trades_new'
                            new_total = existing_count + len(unique_new_trades)
                            
                            # Create new resizable dataset
                            f.create_dataset(
                                temp_name,
                                shape=(new_total,),
                                dtype=dataset.dtype,
                                compression='gzip',
                                maxshape=(None,),
                                chunks=(min(100000, max(1000, new_total)),)  # Min chunk size 1000
                            )
                            
                            # Copy existing data in chunks
                            for start_idx in range(0, existing_count, chunk_size):
                                end_idx = min(start_idx + chunk_size, existing_count)
                                f[temp_name][start_idx:end_idx] = dataset[start_idx:end_idx]
                            
                            # Append new trades
                            f[temp_name][existing_count:] = unique_new_trades
                            
                            # Swap datasets
                            del f['trades']
                            f.move(temp_name, 'trades')
                            
                            logger.info(f"[{symbol}] [SAVED] Window {window_number} migrated & appended. Removed {duplicates_removed:,} duplicates. Total: {new_total:,} trades")
                        else:
                            logger.info(f"[{symbol}] [SAVED] Window {window_number}: All {len(trade_array_hdf5):,} trades were duplicates, skipped")
                    else:
                        # Normal path - dataset is already resizable
                        # Memory-efficient deduplication:
                        # Only check overlap region (last N trades) instead of entire file
                        # This handles edge cases where windows might overlap slightly
                        overlap_check_size = min(existing_count, len(trade_array_hdf5) * 2, 200000)
                        
                        if overlap_check_size > 0:
                            # Read only the tail of existing data for dedup check
                            existing_tail = dataset[existing_count - overlap_check_size:]  # type: ignore[index]
                            existing_order_ids = set(existing_tail['order_id'])
                            
                            # Filter out duplicates from new trades
                            new_order_ids = trade_array_hdf5['order_id']
                            mask = ~np.isin(new_order_ids, list(existing_order_ids))
                            unique_new_trades = trade_array_hdf5[mask]
                            duplicates_removed = len(trade_array_hdf5) - len(unique_new_trades)
                        else:
                            unique_new_trades = trade_array_hdf5
                            duplicates_removed = 0
                        
                        if len(unique_new_trades) > 0:
                            # Resize dataset and append new trades
                            new_total = existing_count + len(unique_new_trades)
                            dataset.resize((new_total,))
                            dataset[existing_count:] = unique_new_trades
                            
                            # Update stats
                            self.stats['trades_saved'] += len(unique_new_trades)
                            
                            if duplicates_removed > 0:
                                logger.info(f"[{symbol}] [SAVED] Window {window_number} appended. Removed {duplicates_removed:,} duplicates. Total in file: {new_total:,} trades")
                            else:
                                logger.info(f"[{symbol}] [SAVED] Window {window_number} appended. Total in file: {new_total:,} trades")
                        else:
                            logger.info(f"[{symbol}] [SAVED] Window {window_number}: All {len(trade_array_hdf5):,} trades were duplicates, skipped")
                else:
                    # Create new resizable dataset (maxshape=None allows unlimited growth)
                    f.create_dataset(
                        'trades', 
                        data=trade_array_hdf5, 
                        compression='gzip',
                        maxshape=(None,),  # Allow unlimited resizing
                        chunks=(min(100000, max(1000, len(trade_array_hdf5))),)  # Min chunk size 1000
                    )
                    # Update stats
                    self.stats['trades_saved'] += len(trade_array_hdf5)
                    logger.info(f"[{symbol}] [SAVED] Window {window_number} created file with {len(trade_array_hdf5):,} trades")
                
                # Update metadata - derive time range from actual trades
                if len(trade_array_hdf5) > 0:
                    min_ts = float(np.min(trade_array_hdf5['timestamp']))
                    max_ts = float(np.max(trade_array_hdf5['timestamp']))
                    f.attrs['symbol'] = symbol
                    f.attrs['market'] = self.market
                    f.attrs['exchange'] = 'binance'
                    f.attrs['last_update'] = datetime.now().isoformat()
                    f.attrs['trade_count'] = len(f['trades'])  # type: ignore[arg-type]
                    f.attrs['source'] = 'REST API aggTrades'
                    f.attrs['window_count'] = str(window_number)  # Store as string to handle both int and 'gap_X'
                    # Store time range from actual data
                    f.attrs['data_start'] = datetime.fromtimestamp(min_ts, tz=timezone.utc).isoformat()
                    f.attrs['data_end'] = datetime.fromtimestamp(max_ts, tz=timezone.utc).isoformat()
                
        except Exception as e:
            logger.error(f"[{symbol}] [SAVE] Error saving trades for window {window_number}: {e}")
            self.stats['errors'] += 1
            traceback.print_exc()
    
    def convert_trades_to_array(self, trades: List[Dict]) -> np.ndarray:
        """
        Convert API trades to numpy structured array
        
        Binance aggTrades format:
        {
            "a": 26129,           // Aggregate tradeId
            "p": "0.01633102",    // Price
            "q": "4.70443515",    // Quantity
            "f": 27781,           // First tradeId
            "l": 27781,           // Last tradeId
            "T": 1498793709153,   // Timestamp
            "m": true             // Was the buyer the maker?
        }
        """
        if not trades:
            return np.array([], dtype=[
                ('timestamp', 'f8'),
                ('order_id', 'i8'),
                ('price', 'f8'),
                ('quantity', 'f8'),
                ('side', 'U4'),
                ('fee', 'f8')
            ])
        
        trade_data = []
        for trade in trades:
            trade_data.append((
                trade['T'] / 1000.0,  # Convert ms to seconds
                trade['a'],  # Use aggregate trade ID
                float(trade['p']),
                float(trade['q']),
                'sell' if trade['m'] else 'buy',  # m=true means buyer is maker (so taker sold)
                0.0  # Fee not provided by API
            ))
        
        dtype = [
            ('timestamp', 'f8'),
            ('order_id', 'i8'),
            ('price', 'f8'),
            ('quantity', 'f8'),
            ('side', 'U4'),
            ('fee', 'f8')
        ]
        
        return np.array(trade_data, dtype=dtype)
    
    def get_resume_point(self, output_file: str, symbol: str = "") -> Optional[tuple]:
        """
        Get the resume point from existing HDF5 file.
        
        Returns tuple of (max_trade_id, max_timestamp) for precise resume.
        Uses trade ID for exact resume (no overlap needed) and timestamp for logging.
        
        Args:
            output_file: Path to HDF5 file
            symbol: Symbol for log messages (optional)
            
        Returns:
            Tuple of (last_trade_id, last_trade_time) or (None, None) if file doesn't exist
        """
        symbol_prefix = f"[{symbol}] " if symbol else ""
        if not Path(output_file).exists():
            return None, None
        
        try:
            with h5py.File(output_file, 'r') as f:
                if 'trades' not in f:
                    logger.info(f"{symbol_prefix}[RESUME] File exists but has no trades dataset")
                    return None, None
                
                dataset = f['trades']
                if dataset.shape[0] == 0:
                    logger.info(f"{symbol_prefix}[RESUME] File exists but trades dataset is empty")
                    return None, None
                
                # Find max order_id (trade ID) and corresponding timestamp
                # Read in chunks to avoid memory issues with large files
                chunk_size = 1_000_000
                max_trade_id = 0
                max_timestamp = 0.0
                total_trades = dataset.shape[0]
                
                for start_idx in range(0, total_trades, chunk_size):
                    end_idx = min(start_idx + chunk_size, total_trades)
                    chunk = dataset[start_idx:end_idx]
                    
                    # Find max trade ID in this chunk
                    chunk_max_id = int(np.max(chunk['order_id']))
                    if chunk_max_id > max_trade_id:
                        max_trade_id = chunk_max_id
                    
                    # Also track max timestamp for logging
                    chunk_max_ts = float(np.max(chunk['timestamp']))
                    if chunk_max_ts > max_timestamp:
                        max_timestamp = chunk_max_ts
                
                resume_time = datetime.fromtimestamp(max_timestamp, tz=timezone.utc)
                
                logger.info(f"{symbol_prefix}[RESUME] Found existing data, last trade ID: {max_trade_id:,}")
                logger.info(f"{symbol_prefix}[RESUME] Latest trade time: {resume_time}")
                logger.info(f"{symbol_prefix}[RESUME] Existing trades: {total_trades:,}")
                
                return max_trade_id, resume_time
        except Exception as e:
            logger.warning(f"{symbol_prefix}[RESUME] Could not read resume point: {e}")
            return None, None
    
    def verify_session_completeness(
        self, 
        output_file: str, 
        symbol: str, 
        start_time: datetime, 
        end_time: datetime,
        max_memory_trades: int = 5_000_000
    ) -> Optional[dict]:
        """
        Verify completeness only for trades within the current session's time range.
        
        Hybrid implementation:
        - For small sessions (<max_memory_trades): Use full DataCompletenessVerifier
          with exact sequential ID and range verification
        - For large sessions: Use streaming verification with chunked processing
        
        Args:
            output_file: HDF5 file path
            symbol: Trading symbol
            start_time: Session start time
            end_time: Session end time
            max_memory_trades: Threshold for switching to streaming mode (default 5M)
            
        Returns:
            Verification result for this session's trades only
        """
        if not Path(output_file).exists():
            return None
        
        try:
            with h5py.File(output_file, 'r') as f:
                if 'trades' not in f:
                    return None
                
                dataset = f['trades']
                start_ts = start_time.timestamp()
                end_ts = end_time.timestamp()
                
                # First pass: count session trades to decide verification strategy
                chunk_size = 1_000_000
                total = dataset.shape[0]
                session_count = 0
                
                # Collect session data indices for potential full load
                session_chunks = []
                
                for chunk_start in range(0, total, chunk_size):
                    chunk_end = min(chunk_start + chunk_size, total)
                    chunk_ts = dataset[chunk_start:chunk_end]['timestamp']
                    mask = (chunk_ts >= start_ts) & (chunk_ts <= end_ts)
                    chunk_session_count = int(np.sum(mask))
                    
                    if chunk_session_count > 0:
                        session_count += chunk_session_count
                        session_chunks.append((chunk_start, chunk_end, mask))
                    
                    # Early exit if we know it's too large for full verification
                    if session_count > max_memory_trades:
                        break
                
                if session_count < 2:
                    logger.info(f"[{symbol}] [VERIFY] Only {session_count} trades in session range")
                    return {'is_complete': True, 'session_trades': session_count}
                
                # ===== STRATEGY SELECTION =====
                if session_count <= max_memory_trades:
                    # FULL VERIFICATION: Load all session trades and use DataCompletenessVerifier
                    return self._verify_session_full(
                        f, dataset, symbol, start_time, end_time, 
                        start_ts, end_ts, session_chunks, session_count, total, chunk_size
                    )
                else:
                    # STREAMING VERIFICATION: Process in chunks for large sessions
                    logger.info(f"[{symbol}] [VERIFY] Large session ({session_count:,} trades), using streaming verification")
                    return self._verify_session_streaming(
                        f, dataset, symbol, start_time, end_time,
                        start_ts, end_ts, total, chunk_size
                    )
                
        except Exception as e:
            logger.error(f"[{symbol}] [VERIFY] Error verifying session: {e}")
            traceback.print_exc()
            return None
    
    def _verify_session_full(
        self,
        f: h5py.File,
        dataset: h5py.Dataset,
        symbol: str,
        start_time: datetime,
        end_time: datetime,
        start_ts: float,
        end_ts: float,
        session_chunks: list,
        session_count: int,
        total: int,
        chunk_size: int
    ) -> dict:
        """
        Full verification using DataCompletenessVerifier.verify_array().
        
        Loads all session trades into memory for exact verification.
        Used when session size is manageable (<5M trades).
        """
        logger.info(f"[{symbol}] [VERIFY] Full verification mode ({session_count:,} trades)")
        
        # Collect all session trades
        all_order_ids = []
        all_timestamps = []
        
        # If we have cached chunks, use them; otherwise re-scan
        if session_chunks:
            for chunk_start, chunk_end, mask in session_chunks:
                chunk_data = dataset[chunk_start:chunk_end]
                all_order_ids.append(chunk_data['order_id'][mask])
                all_timestamps.append(chunk_data['timestamp'][mask])
        
        # Continue scanning if we didn't finish (session_chunks was from early count)
        last_chunk_end = session_chunks[-1][1] if session_chunks else 0
        for chunk_start in range(last_chunk_end, total, chunk_size):
            chunk_end = min(chunk_start + chunk_size, total)
            chunk_data = dataset[chunk_start:chunk_end]
            mask = (chunk_data['timestamp'] >= start_ts) & (chunk_data['timestamp'] <= end_ts)
            if np.any(mask):
                all_order_ids.append(chunk_data['order_id'][mask])
                all_timestamps.append(chunk_data['timestamp'][mask])
        
        # Concatenate all session data
        order_ids = np.concatenate(all_order_ids)
        timestamps = np.concatenate(all_timestamps)
        
        # Use DataCompletenessVerifier for full verification
        result = self.verifier.verify_array(order_ids, timestamps, symbol)
        
        # Add session-specific info
        result['session_trades'] = len(order_ids)
        result['session_start'] = start_time.isoformat()
        result['session_end'] = end_time.isoformat()
        result['verification_mode'] = 'full'
        
        # Log results
        if result['is_complete']:
            logger.info(f"[{symbol}] [VERIFY] Session data is COMPLETE ({result['completeness_pct']:.2f}%)")
            logger.info(f"[{symbol}] [VERIFY] {result['unique_trades']:,} unique trades, IDs {result['first_id']:,} to {result['last_id']:,}")
            if result['duplicate_count'] > 0:
                logger.warning(f"[{symbol}] [VERIFY] {result['duplicate_count']:,} duplicates found")
        else:
            logger.warning(f"[{symbol}] [VERIFY] Session has GAPS: {result['missing_trades']:,} missing ({result['completeness_pct']:.2f}%)")
            logger.warning(f"[{symbol}] [VERIFY] Method 1 (sequential): {result['method1_missing']:,} missing")
            logger.warning(f"[{symbol}] [VERIFY] Method 2 (range): {result['method2_missing']:,} missing")
            if not result['methods_agree']:
                logger.error(f"[{symbol}] [VERIFY] WARNING: Verification methods disagree!")
            if result.get('time_gaps'):
                logger.warning(f"[{symbol}] [VERIFY] {len(result['time_gaps'])} time gaps detected")
                for gap in result['time_gaps'][:3]:
                    logger.warning(f"[{symbol}]   Gap: {gap['start']} to {gap['end']} ({gap['gap_seconds']:.1f}s)")
        
        return result
    
    def _verify_session_streaming(
        self,
        f: h5py.File,
        dataset: h5py.Dataset,
        symbol: str,
        start_time: datetime,
        end_time: datetime,
        start_ts: float,
        end_ts: float,
        total: int,
        chunk_size: int
    ) -> dict:
        """
        Streaming verification for large sessions with accurate cross-chunk duplicate detection.
        
        Two-phase approach:
        - Phase 1: Collect all order_ids and timestamps in chunks (only IDs, ~8 bytes each)
        - Phase 2: Use np.unique on complete ID array for exact duplicate/gap detection
        
        Memory usage: ~8 bytes per trade for IDs + ~8 bytes for timestamps = ~16 bytes/trade
        For 35M trades: ~560MB (manageable for accurate verification)
        """
        logger.info(f"[{symbol}] [VERIFY] Streaming verification with cross-chunk duplicate detection")
        
        # ===== PHASE 1: Collect all session order_ids and timestamps =====
        all_order_ids = []
        all_timestamps = []
        session_count = 0
        time_threshold = self.verifier.get_time_threshold(symbol)
        
        for chunk_start in range(0, total, chunk_size):
            chunk_end = min(chunk_start + chunk_size, total)
            
            # Read only order_id and timestamp columns
            chunk_ids = dataset[chunk_start:chunk_end]['order_id']
            chunk_ts = dataset[chunk_start:chunk_end]['timestamp']
            
            # Filter by time range
            mask = (chunk_ts >= start_ts) & (chunk_ts <= end_ts)
            
            if not np.any(mask):
                continue
            
            filtered_ids = chunk_ids[mask]
            filtered_ts = chunk_ts[mask]
            
            all_order_ids.append(filtered_ids)
            all_timestamps.append(filtered_ts)
            session_count += len(filtered_ids)
            
            if chunk_end % (chunk_size * 5) == 0 or chunk_end == total:
                logger.info(f"[{symbol}] [VERIFY] Scanned {chunk_end:,} / {total:,} rows, found {session_count:,} session trades")
        
        if session_count == 0:
            return {
                'is_complete': True,
                'symbol': symbol,
                'total_trades': 0,
                'session_trades': 0,
                'unique_trades': 0,
                'expected_trades': 0,
                'missing_trades': 0,
                'completeness_pct': 100.0,
                'methods_agree': True,
                'method1_missing': 0,
                'method2_missing': 0,
                'duplicate_count': 0,
                'first_id': None,
                'last_id': None,
                'time_gaps': [],
                'session_start': start_time.isoformat(),
                'session_end': end_time.isoformat(),
                'verification_mode': 'streaming',
                'error': None
            }
        
        # Concatenate all collected data
        order_ids = np.concatenate(all_order_ids)
        timestamps = np.concatenate(all_timestamps)
        
        # Free intermediate lists
        del all_order_ids
        del all_timestamps
        
        logger.info(f"[{symbol}] [VERIFY] Analyzing {len(order_ids):,} order_ids for duplicates and gaps...")
        
        # ===== PHASE 2: Exact duplicate and gap detection using np.unique =====
        # Get unique IDs and their counts
        unique_ids, unique_indices, unique_counts = np.unique(
            order_ids, return_index=True, return_counts=True
        )
        
        unique_count = len(unique_ids)
        duplicate_count = session_count - unique_count
        
        # ID range
        min_order_id = int(unique_ids[0])
        max_order_id = int(unique_ids[-1])
        expected_trades = max_order_id - min_order_id + 1
        
        # Timestamp range (from unique trades only to avoid duplicate timestamps)
        unique_timestamps = timestamps[unique_indices]
        min_timestamp = float(np.min(unique_timestamps))
        max_timestamp = float(np.max(unique_timestamps))
        
        # ===== METHOD 1: Sequential ID Analysis (exact) =====
        # unique_ids is already sorted by np.unique
        id_diffs = np.diff(unique_ids)
        method1_missing = int(np.sum(np.maximum(id_diffs - 1, 0)))
        
        # ===== METHOD 2: Range check (exact now with unique count) =====
        method2_missing = expected_trades - unique_count
        
        # Methods should now agree exactly (or very close)
        methods_agree = (method1_missing == method2_missing)
        
        # Use method1 as the authoritative count (sequential analysis is more precise)
        missing_trades = method1_missing
        
        completeness_pct = 100.0 * unique_count / expected_trades if expected_trades > 0 else 100.0
        is_complete = (missing_trades == 0 and duplicate_count == 0)
        
        # ===== Time gap detection =====
        time_gaps = []
        if len(unique_timestamps) > 1:
            # Sort timestamps for gap analysis
            sorted_ts_idx = np.argsort(unique_timestamps)
            sorted_ts = unique_timestamps[sorted_ts_idx]
            ts_diffs = np.diff(sorted_ts)
            
            # Find significant time gaps
            gap_mask = ts_diffs > time_threshold
            gap_indices = np.where(gap_mask)[0]
            
            for idx in gap_indices[:50]:  # Limit to 50 gaps
                time_gaps.append({
                    'gap_seconds': float(ts_diffs[idx]),
                    'start': datetime.fromtimestamp(float(sorted_ts[idx]), tz=timezone.utc).isoformat(),
                    'end': datetime.fromtimestamp(float(sorted_ts[idx + 1]), tz=timezone.utc).isoformat()
                })
        
        # Limit time_gaps for result
        time_gaps = time_gaps[:10]
        
        result = {
            'is_complete': is_complete,
            'symbol': symbol,
            'total_trades': session_count,
            'session_trades': session_count,
            'unique_trades': unique_count,
            'expected_trades': expected_trades,
            'missing_trades': missing_trades,
            'completeness_pct': completeness_pct,
            'methods_agree': methods_agree,
            'method1_missing': method1_missing,
            'method2_missing': method2_missing,
            'duplicate_count': duplicate_count,
            'first_id': min_order_id,
            'last_id': max_order_id,
            'time_gaps': time_gaps,
            'session_start': start_time.isoformat(),
            'session_end': end_time.isoformat(),
            'verification_mode': 'streaming',
            'error': None
        }
        
        if min_timestamp and max_timestamp:
            result['duration_hours'] = (max_timestamp - min_timestamp) / 3600
        
        # Log results
        if is_complete:
            logger.info(f"[{symbol}] [VERIFY] Session data is COMPLETE ({completeness_pct:.2f}%)")
            logger.info(f"[{symbol}] [VERIFY] {unique_count:,} unique trades, IDs {min_order_id:,} to {max_order_id:,}")
        else:
            logger.warning(f"[{symbol}] [VERIFY] Session has GAPS: {missing_trades:,} missing ({completeness_pct:.2f}%)")
            logger.warning(f"[{symbol}] [VERIFY] Method 1 (sequential): {method1_missing:,} missing")
            logger.warning(f"[{symbol}] [VERIFY] Method 2 (range): {method2_missing:,} missing")
            if duplicate_count > 0:
                logger.warning(f"[{symbol}] [VERIFY] {duplicate_count:,} duplicates detected")
            if not methods_agree:
                logger.error(f"[{symbol}] [VERIFY] WARNING: Verification methods disagree!")
            if time_gaps:
                logger.warning(f"[{symbol}] [VERIFY] {len(time_gaps)} time gaps detected")
                for gap in time_gaps[:3]:
                    logger.warning(f"[{symbol}]   Gap: {gap['start']} to {gap['end']} ({gap['gap_seconds']:.1f}s)")
        
        return result
    
    async def _fill_session_gaps(
        self, 
        verification_result: dict, 
        symbol: str, 
        output_file: str,
        max_retries: int = 2
    ):
        """
        Attempt to fill gaps detected in the current session.
        
        Uses time gaps to identify periods that need re-fetching.
        """
        time_gaps = verification_result.get('time_gaps', [])
        if not time_gaps:
            logger.info(f"[{symbol}] [FILL] No time gaps to fill")
            return
        
        logger.info(f"[{symbol}] [FILL] Attempting to fill {len(time_gaps)} gap(s)...")
        
        async with create_http_session(self.proxy_config) as session:
            for i, gap in enumerate(time_gaps):
                try:
                    gap_start = datetime.fromisoformat(gap['start'])
                    gap_end = datetime.fromisoformat(gap['end'])
                    
                    # Add small buffer
                    gap_start = gap_start - timedelta(seconds=1)
                    gap_end = gap_end + timedelta(seconds=1)
                    
                    start_ms = int(gap_start.timestamp() * 1000)
                    end_ms = int(gap_end.timestamp() * 1000)
                    
                    logger.info(f"[{symbol}] [FILL] Gap {i+1}: {gap_start.strftime('%H:%M:%S')} to {gap_end.strftime('%H:%M:%S')}")
                    
                    # Fetch missing trades
                    trades = await self.fetch_trades_complete(session, symbol, start_ms, end_ms)
                    
                    if trades:
                        logger.info(f"[{symbol}] [FILL] Retrieved {len(trades)} trades for gap {i+1}")
                        self.stats['gaps_filled'] += 1
                        self.stats['trades_fetched'] += len(trades)
                        self._save_trades_incremental(
                            trades, symbol, gap_start, gap_end, 
                            output_file, window_number=f"gap_{i+1}"
                        )
                    else:
                        logger.warning(f"[{symbol}] [FILL] No trades found for gap {i+1}")
                    
                    await asyncio.sleep(self.rate_limit_delay)
                    
                except Exception as e:
                    logger.error(f"[{symbol}] [FILL] Error filling gap {i+1}: {e}")
        
        logger.info(f"[{symbol}] [FILL] Gap filling complete")
    
    def deduplicate_file(
        self,
        output_file: str,
        symbol: str,
        chunk_size: int = 2_000_000,
        sort_by_id: bool = True
    ) -> dict:
        """
        Remove duplicate trades from HDF5 file and optionally sort by trade ID.
        
        Memory-efficient algorithm:
        1. First pass: Scan file in chunks, collect (order_id, row_index) pairs
        2. Sort by order_id to identify duplicates
        3. Second pass: Write unique trades to new dataset (sorted by ID if requested)
        4. Replace old dataset with deduplicated one
        
        Args:
            output_file: HDF5 file path
            symbol: Trading symbol
            chunk_size: Number of trades to process at a time
            sort_by_id: If True, output is sorted by order_id (ascending) for backtesting
            
        Returns:
            Dict with deduplication results
        """
        if not Path(output_file).exists():
            return {'error': 'File not found', 'duplicates_removed': 0}
        
        logger.info(f"\n[{symbol}] [DEDUP] Starting deduplication for {output_file}")
        if sort_by_id:
            logger.info(f"[{symbol}] [DEDUP] Will sort output by trade ID (ascending) for backtesting")
        
        try:
            with h5py.File(output_file, 'r+') as f:
                if 'trades' not in f:
                    return {'error': 'No trades dataset', 'duplicates_removed': 0}
                
                dataset = f['trades']
                total = dataset.shape[0]
                
                if total == 0:
                    return {'original_count': 0, 'unique_count': 0, 'duplicates_removed': 0}
                
                logger.info(f"[{symbol}] [DEDUP] Total trades: {total:,}")
                
                # Use unified numpy-based deduplication for all file sizes
                return self._deduplicate_numpy(f, dataset, total, chunk_size, symbol, sort_by_id)
                    
        except Exception as e:
            logger.error(f"[{symbol}] [DEDUP] Error: {e}")
            traceback.print_exc()
            return {'error': str(e), 'duplicates_removed': 0}
    
    def _deduplicate_numpy(
        self,
        f: h5py.File,
        dataset: h5py.Dataset,
        total: int,
        chunk_size: int,
        symbol: str,
        sort_by_id: bool = True
    ) -> dict:
        """
        Unified numpy-based deduplication for all file sizes.
        
        Uses numpy.unique which is highly optimized:
        1. Load all order_ids (8 bytes each)
        2. Use np.unique with return_index to find first occurrence
        3. Write unique trades to new dataset (sorted by ID if requested)
        
        Memory usage: ~40 bytes per trade (8 for IDs + sorting overhead)
        For 35M trades ≈ 1.4GB peak memory
        
        Args:
            sort_by_id: If True, output trades sorted by order_id (ascending)
                       Essential for backtesting to maintain chronological order
        """
        logger.info(f"[{symbol}] [DEDUP] Scanning {total:,} trades...")
        
        # Phase 1: Load all order_ids
        all_order_ids = np.empty(total, dtype=np.int64)
        
        for chunk_start in range(0, total, chunk_size):
            chunk_end = min(chunk_start + chunk_size, total)
            all_order_ids[chunk_start:chunk_end] = dataset[chunk_start:chunk_end]['order_id']
            
            if chunk_end % (chunk_size * 5) == 0 or chunk_end == total:
                logger.info(f"[{symbol}] [DEDUP] Loaded {chunk_end:,} / {total:,} order_ids")
        
        # Phase 2: Find unique using numpy (very fast)
        logger.info(f"[{symbol}] [DEDUP] Finding unique trades...")
        
        # np.unique returns sorted unique values and indices of first occurrences
        unique_ids, unique_indices = np.unique(all_order_ids, return_index=True)
        
        unique_count = len(unique_indices)
        duplicates = total - unique_count
        
        logger.info(f"[{symbol}] [DEDUP] Found {unique_count:,} unique, {duplicates:,} duplicates")
        
        # Determine write order
        if sort_by_id:
            # Sort by order_id (ascending) - unique_ids is already sorted
            # Create index mapping: unique_ids[i] -> unique_indices[i]
            # We want to write in order of unique_ids (ascending)
            # unique_indices tells us which row has each unique_id
            # So we iterate through unique_ids in order (already sorted by np.unique)
            write_indices = unique_indices  # These map to rows in ascending ID order
            logger.info(f"[{symbol}] [DEDUP] Output will be sorted by trade ID (ascending)")
        else:
            # Maintain original file order
            write_indices = np.sort(unique_indices)
            logger.info(f"[{symbol}] [DEDUP] Output will maintain original file order")
        
        # Free memory before write phase
        del all_order_ids
        del unique_ids
        gc.collect()  # Force garbage collection to free ~500MB-1GB before write phase
        
        # Check if file needs rewriting (duplicates exist OR needs sorting)
        needs_rewrite = duplicates > 0
        
        if sort_by_id and not needs_rewrite:
            # Check if already sorted by ID
            sample_size = min(10000, total)
            sample_ids = dataset[:sample_size]['order_id']
            is_sorted = np.all(np.diff(sample_ids) >= 0)
            
            if not is_sorted:
                logger.info(f"[{symbol}] [DEDUP] File not sorted by ID, will rewrite for backtesting")
                needs_rewrite = True
            else:
                # Check end of file too
                end_ids = dataset[-sample_size:]['order_id']
                if dataset[0]['order_id'] > dataset[-1]['order_id']:
                    logger.info(f"[{symbol}] [DEDUP] File is in reverse order, will rewrite for backtesting")
                    needs_rewrite = True
        
        if not needs_rewrite:
            logger.info(f"[{symbol}] [DEDUP] No duplicates and already sorted, file is clean")
            return {
                'original_count': total,
                'unique_count': unique_count,
                'duplicates_removed': 0,
                'sorted': True,
                'symbol': symbol
            }
        
        # Phase 3: Write unique trades to new dataset (in sorted order if requested)
        logger.info(f"[{symbol}] [DEDUP] Writing {unique_count:,} unique trades...")
        
        temp_name = 'trades_dedup'
        if temp_name in f:
            del f[temp_name]
        
        f.create_dataset(
            temp_name,
            shape=(unique_count,),
            dtype=dataset.dtype,
            compression='gzip',
            maxshape=(None,),
            chunks=(min(100000, max(1000, unique_count)),)
        )
        
        # Write in chunks
        write_pos = 0
        for idx_start in range(0, unique_count, chunk_size):
            idx_end = min(idx_start + chunk_size, unique_count)
            indices_chunk = write_indices[idx_start:idx_end]
            
            # For sorted output, indices won't be contiguous, read row by row in batches
            # Group nearby indices for more efficient reads
            sorted_chunk_indices = np.sort(indices_chunk)
            
            # Find contiguous ranges for efficient HDF5 reads
            data_dict = {}  # Map original index -> data
            i = 0
            while i < len(sorted_chunk_indices):
                range_start_i = i
                while i < len(sorted_chunk_indices) - 1 and sorted_chunk_indices[i+1] == sorted_chunk_indices[i] + 1:
                    i += 1
                
                start_idx = sorted_chunk_indices[range_start_i]
                end_idx = sorted_chunk_indices[i] + 1
                range_data = dataset[start_idx:end_idx]
                
                # Store each row by its original index
                for j, idx in enumerate(range(start_idx, end_idx)):
                    data_dict[idx] = range_data[j]
                i += 1
            
            # Reconstruct in correct order (sorted by ID or original file order)
            data_chunk = np.array([data_dict[idx] for idx in indices_chunk], dtype=dataset.dtype)
            f[temp_name][write_pos:write_pos + len(data_chunk)] = data_chunk
            write_pos += len(data_chunk)
            
            if write_pos % (chunk_size * 2) == 0 or write_pos >= unique_count - chunk_size:
                logger.info(f"[{symbol}] [DEDUP] Written {write_pos:,} / {unique_count:,}")
        
        # Phase 4: Replace old dataset
        logger.info(f"[{symbol}] [DEDUP] Replacing dataset...")
        del f['trades']
        f.move(temp_name, 'trades')
        
        # Update metadata
        f.attrs['trade_count'] = unique_count
        f.attrs['last_dedup'] = datetime.now().isoformat()
        f.attrs['duplicates_removed'] = duplicates
        f.attrs['sorted_by_id'] = sort_by_id
        
        logger.info(f"[{symbol}] [DEDUP] Complete! Removed {duplicates:,} duplicates, sorted={sort_by_id}")
        
        return {
            'original_count': total,
            'unique_count': unique_count,
            'duplicates_removed': duplicates,
            'sorted': sort_by_id,
            'symbol': symbol
        }

    async def fetch_and_save(
        self,
        symbol: str,
        start_time: datetime,
        end_time: datetime,
        output_file: Optional[str] = None,
        resume: bool = True
    ):
        """
        Fetch trades and save to HDF5 file with IMMEDIATE incremental saving
        
        Saves after EACH 1-hour window to prevent any data loss.
        Supports resuming from where it stopped if file exists.
        Supports file rotation based on self.rotation setting.
        
        Args:
            symbol: Trading pair symbol
            start_time: Start datetime
            end_time: End datetime
            output_file: Output HDF5 file path (optional, uses rotation if None)
            resume: If True, resume from last saved trade (default: True)
        """
        # Determine output file using rotation
        if output_file is None:
            # Use rotation-aware file path based on start_time
            rotation_key = self._get_rotation_key(start_time.timestamp())
            output_file = self._get_output_file_path(symbol, rotation_key)
            self.current_rotation_key = rotation_key
        
        # Check for resume point (now using trade ID for precise resume)
        resume_from_id = None
        actual_start_time = start_time
        
        if resume:
            last_trade_id, last_trade_time = self.get_resume_point(output_file, symbol)
            
            if last_trade_id is not None and last_trade_time is not None:
                # Check if we're already past the end time
                if last_trade_time >= end_time:
                    logger.info(f"[{symbol}] [RESUME] Already complete up to {last_trade_time}, nothing to fetch")
                    return
                
                # Use trade ID for precise resume (no overlap needed!)
                resume_from_id = last_trade_id
                logger.info(f"[{symbol}] [RESUME] Will resume from trade ID {last_trade_id + 1:,}")
                logger.info(f"[{symbol}] [RESUME] Last trade was at {last_trade_time}")
        
        logger.info(f"\n[{symbol}] Fetching from {actual_start_time} to {end_time}")
        logger.info(f"[{symbol}] Rotation: {self.rotation}")
        logger.info(f"[{symbol}] Data will be saved after EACH window to: {output_file}")
        
        # Fetch trades with immediate saving after each window
        trades = await self.fetch_trades_range(
            symbol, 
            actual_start_time, 
            end_time, 
            output_file=str(output_file),
            save_immediately=True,
            resume_from_id=resume_from_id
        )
        
        # Check if shutdown was requested during fetch
        was_interrupted = self.shutdown_event and self.shutdown_event.is_set()
        
        if not trades:
            if was_interrupted:
                logger.warning(f"[{symbol}] Fetch interrupted - running deduplication and verification on saved data...")
            else:
                logger.warning(f"[{symbol}] No trades fetched")
            # Still run dedup/verify and display summary if file exists (may have previous data)
            if Path(output_file).exists():
                # Run deduplication on existing data
                logger.info(f"\n[{symbol}] [DEDUP] Running deduplication on existing data...")
                dedup_result = self.deduplicate_file(output_file, symbol)
                if dedup_result.get('duplicates_removed', 0) > 0:
                    self.stats['duplicates_removed'] += dedup_result['duplicates_removed']
                    logger.info(f"[{symbol}] [DEDUP] Removed {dedup_result['duplicates_removed']:,} duplicates")
                
                self._display_summary(symbol, output_file, actual_start_time, end_time, None)
            return
        
        if was_interrupted:
            logger.warning(f"\n[{symbol}] [INTERRUPTED] Fetch was interrupted by shutdown")
            logger.warning(f"[{symbol}] [INTERRUPTED] Saved {len(trades):,} trades before interruption")
            logger.info(f"[{symbol}] [INTERRUPTED] Running deduplication and verification on saved data...")
        else:
            logger.info(f"\n[{symbol}] [COMPLETE] All data saved")
        
        # ===== DEDUPLICATION =====
        # Run full-file deduplication to ensure no duplicates
        logger.info(f"\n[{symbol}] [DEDUP] Running full-file deduplication...")
        dedup_result = self.deduplicate_file(output_file, symbol)
        
        if dedup_result.get('duplicates_removed', 0) > 0:
            self.stats['duplicates_removed'] += dedup_result['duplicates_removed']
            logger.info(f"[{symbol}] [DEDUP] Removed {dedup_result['duplicates_removed']:,} duplicates")
        
        # ===== VERIFICATION =====
        # Verify data completeness for THIS SESSION's time range only
        logger.info(f"\n[{symbol}] [VERIFYING] Checking completeness for fetched range...")
        session_result = self.verify_session_completeness(
            output_file, symbol, actual_start_time, end_time
        )
        
        # If gaps found in this session, attempt to fill them
        if session_result and not session_result.get('is_complete', True):
            await self._fill_session_gaps(session_result, symbol, output_file)
            
            # Run dedup again after gap filling (gap fill may introduce duplicates)
            logger.info(f"\n[{symbol}] [DEDUP] Re-running deduplication after gap filling...")
            dedup_result = self.deduplicate_file(output_file, symbol)
            if dedup_result.get('duplicates_removed', 0) > 0:
                self.stats['duplicates_removed'] += dedup_result['duplicates_removed']
            
            # Re-verify after filling gaps and dedup
            logger.info(f"\n[{symbol}] [RE-VERIFY] Checking completeness after gap filling...")
            session_result = self.verify_session_completeness(
                output_file, symbol, actual_start_time, end_time
            )
        
        # Display final summary (memory-efficient - uses session stats, not full file read)
        self._display_summary(symbol, output_file, actual_start_time, end_time, session_result)

    
    def _display_summary(self, symbol: str, output_file: str, start_time: datetime, end_time: datetime, verification_result: Optional[dict] = None):
        """Display summary statistics with verification results (memory-efficient)"""
        
        try:
            with h5py.File(output_file, 'r') as f:
                if 'trades' not in f:
                    logger.warning(f"[{symbol}] No trades in file")
                    return
                
                dataset = f['trades']
                total_trades = dataset.shape[0]
                
                if total_trades == 0:
                    logger.warning(f"[{symbol}] No trades in file")
                    return
                
                logger.info("\n" + "="*60)
                logger.info("FETCH SUMMARY")
                logger.info("="*60)
                logger.info(f"Symbol: {symbol}")
                logger.info(f"Market: {self.market}")
                logger.info(f"Requested range: {start_time} to {end_time}")
                logger.info(f"Total trades in file: {total_trades:,}")
                
                # Get session-specific stats from verification result
                if verification_result:
                    session_trades = verification_result.get('session_trades', 0)
                    logger.info(f"Session trades: {session_trades:,}")
                
                # Read only first and last chunks for time range (memory efficient)
                first_chunk = dataset[:min(1000, total_trades)]
                last_chunk = dataset[max(0, total_trades-1000):]
                
                # Find actual time range in file
                min_ts = np.min(first_chunk['timestamp'])
                max_ts = np.max(last_chunk['timestamp'])
                
                # Also check last chunk for min (data may not be sorted)
                min_ts = min(min_ts, np.min(last_chunk['timestamp']))
                max_ts = max(max_ts, np.max(first_chunk['timestamp']))
                
                first_trade_time = datetime.fromtimestamp(min_ts, tz=timezone.utc)
                last_trade_time = datetime.fromtimestamp(max_ts, tz=timezone.utc)
                duration_hours = (max_ts - min_ts) / 3600
                
                logger.info(f"Data time range: {first_trade_time} to {last_trade_time}")
                if duration_hours > 0:
                    logger.info(f"Duration: {duration_hours:.2f} hours")
                    logger.info(f"Avg trades per hour: {total_trades / duration_hours:.0f}")
                
                # Sample stats from chunks (approximate but memory-efficient)
                sample_prices = np.concatenate([first_chunk['price'], last_chunk['price']])
                logger.info(f"Price range (sample): {np.min(sample_prices):.2f} - {np.max(sample_prices):.2f}")
                
        except Exception as e:
            logger.error(f"[{symbol}] Error displaying summary: {e}")
            return
        
        # Data completeness verification results
        logger.info("-"*60)
        logger.info("DATA COMPLETENESS VERIFICATION (Current Session)")
        logger.info("-"*60)
        
        if verification_result:
            if verification_result.get('is_complete'):
                logger.info(f"[OK] SESSION COMPLETE: All {verification_result.get('unique_trades', 0):,} trades verified")
                logger.info(f"   ID Range: {verification_result.get('first_id', 0):,} -> {verification_result.get('last_id', 0):,}")
            else:
                logger.warning(f"[WARNING] SESSION INCOMPLETE!")
                logger.warning(f"   Expected: {verification_result.get('expected_trades', 0):,}")
                logger.warning(f"   Actual: {verification_result.get('unique_trades', 0):,}")
                logger.warning(f"   Missing: {verification_result.get('missing_trades', 0):,} trades")
                logger.warning(f"   Completeness: {verification_result.get('completeness_pct', 0):.2f}%")
                
                if not verification_result.get('methods_agree', True):
                    logger.error(f"   [ERROR] VERIFICATION ERROR: Methods disagree!")
            
            if verification_result.get('duplicate_count', 0) > 0:
                logger.warning(f"   [WARNING] Duplicates: {verification_result.get('duplicate_count', 0):,}")
        else:
            logger.warning("   Verification not performed")
        
        logger.info("="*60)
        
        # Display session stats
        if any(v > 0 for v in self.stats.values()):
            logger.info("\nSESSION STATISTICS")
            logger.info("-"*60)
            logger.info(f"   Trades fetched: {self.stats['trades_fetched']:,}")
            logger.info(f"   Duplicates removed: {self.stats['duplicates_removed']:,}")
            logger.info(f"   Gaps filled: {self.stats['gaps_filled']:,}")
            logger.info(f"   Errors: {self.stats['errors']:,}")
            logger.info("="*60)


def load_config_file(config_path: str) -> dict:
    """Load fetch configuration from JSON file"""
    with open(config_path, 'r') as f:
        return json.load(f)


async def fetch_single_symbol(
    task: dict,
    task_num: int,
    total_tasks: int,
    shutdown_event: asyncio.Event,
    global_rotation: str = 'none',
    resume: bool = True,
    proxy_config: Optional[dict] = None
):
    """
    Fetch historical data for a single symbol (used in parallel mode).
    
    Args:
        task: Task dictionary with symbol, market, time range
        task_num: Task number for logging
        total_tasks: Total number of tasks
        shutdown_event: Event to signal shutdown
        global_rotation: File rotation setting
        resume: Whether to resume from existing data
        proxy_config: Proxy configuration dict
    """
    symbol = task.get('symbol')
    market = task.get('market', 'futures')
    rotation = task.get('rotation', global_rotation)
    exchange = task.get('exchange', 'binance')
    
    if not symbol:
        logger.error(f"[Task {task_num}] Missing 'symbol' field, skipping")
        return
    
    # Determine time range for this task
    if 'hours' in task:
        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(hours=task['hours'])
    elif 'start' in task and 'end' in task:
        start_time = datetime.strptime(task['start'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
        end_time = datetime.strptime(task['end'], '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
    else:
        logger.error(f"[{symbol}] Must have 'hours' or both 'start' and 'end', skipping")
        return
    
    duration_hours = (end_time - start_time).total_seconds() / 3600
    logger.info(f"[{symbol}] Starting fetch ({market}, rotation={rotation}, {duration_hours:.1f}h)")
    
    # Pass shutdown_event to collector for graceful shutdown during fetching
    collector = BinanceHistoricalTradeCollector(
        market=market, 
        rotation=rotation, 
        exchange=exchange, 
        proxy_config=proxy_config,
        shutdown_event=shutdown_event
    )
    
    try:
        # Check for shutdown before starting
        if shutdown_event.is_set():
            logger.warning(f"[{symbol}] Shutdown requested, skipping")
            return
        
        await collector.fetch_and_save(symbol, start_time, end_time, resume=resume)
    except asyncio.CancelledError:
        logger.warning(f"[{symbol}] Cancelled")
    except Exception as e:
        logger.error(f"[{symbol}] Error: {e}")
        traceback.print_exc()
    
    logger.info(f"[{symbol}] Fetch complete")


async def process_fetch_tasks_parallel(
    tasks: List[dict],
    global_rotation: str = 'none',
    resume: bool = True,
    proxy_config: Optional[dict] = None
):
    """
    Process multiple fetch tasks in PARALLEL (all symbols simultaneously).
    
    Args:
        tasks: List of task dictionaries
        global_rotation: Default rotation for all tasks
        resume: Whether to resume from existing data
        proxy_config: Proxy configuration dict
    """
    shutdown_event = asyncio.Event()
    
    def signal_handler_parallel(signum, frame):
        logger.warning(f"\n[SHUTDOWN] Signal received, stopping all fetchers...")
        shutdown_event.set()
    
    signal.signal(signal.SIGINT, signal_handler_parallel)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal_handler_parallel)
    
    logger.info(f"\n{'='*60}")
    logger.info(f"PARALLEL HISTORICAL FETCH: {len(tasks)} symbols")
    logger.info(f"Rotation: {global_rotation}")
    if proxy_config and proxy_config.get('enabled'):
        logger.info(f"Proxy: ENABLED")
    logger.info(f"{'='*60}")
    for i, task in enumerate(tasks, 1):
        logger.info(f"  {i}. {task.get('symbol')} ({task.get('market', 'futures')})")
    logger.info(f"{'='*60}\n")
    
    # Create tasks for all symbols
    fetch_tasks = [
        fetch_single_symbol(
            task, i, len(tasks), shutdown_event, global_rotation, resume, proxy_config
        )
        for i, task in enumerate(tasks, 1)
    ]
    
    # Run all fetchers in parallel
    await asyncio.gather(*fetch_tasks, return_exceptions=True)
    
    logger.info("\n" + "="*60)
    logger.info("ALL HISTORICAL FETCHES COMPLETE")
    logger.info("="*60)


async def process_fetch_tasks(
    tasks: List[dict], 
    resume: bool = True,
    global_rotation: str = 'none',
    proxy_config: Optional[dict] = None
):
    """
    Process multiple fetch tasks SEQUENTIALLY from config.
    
    Each task should have:
        - symbol: Trading symbol (e.g., "BTCUSDT")
        - market: "futures" or "spot"
        - rotation: (optional) File rotation ('daily', 'weekly', 'monthly', 'yearly', 'none')
        - hours: (optional) Fetch last N hours
        - start: (optional) Start datetime string
        - end: (optional) End datetime string
        - proxy_config: Proxy configuration dict
    """
    # Use asyncio.Event for graceful shutdown (can be checked in async loops)
    shutdown_event = asyncio.Event()
    
    def signal_handler(signum, frame):
        shutdown_event.set()
        logger.warning(f"\n[SHUTDOWN] Received signal {signum}, stopping...")
        logger.warning("[SHUTDOWN] Data saved so far is safe. Stopping after current request.")
    
    # Register signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal_handler)
    
    total_tasks = len(tasks)
    
    for i, task in enumerate(tasks, 1):
        if shutdown_event.is_set():
            logger.warning(f"[SHUTDOWN] Skipping remaining tasks due to shutdown request")
            break
        
        symbol = task.get('symbol')
        market = task.get('market', 'futures')
        rotation = task.get('rotation', global_rotation)
        exchange = task.get('exchange', 'binance')
        
        if not symbol:
            logger.error(f"Task {i}: Missing 'symbol' field, skipping")
            continue
        
        # Determine time range for this task
        if 'hours' in task:
            end_time = datetime.now()
            start_time = end_time - timedelta(hours=task['hours'])
        elif 'start' in task and 'end' in task:
            start_time = datetime.strptime(task['start'], '%Y-%m-%d %H:%M:%S')
            end_time = datetime.strptime(task['end'], '%Y-%m-%d %H:%M:%S')
        else:
            logger.error(f"Task {i} ({symbol}): Must have 'hours' or both 'start' and 'end', skipping")
            continue
        
        logger.info(f"\n{'='*60}")
        logger.info(f"Task {i}/{total_tasks}: {symbol} ({market})")
        logger.info(f"Rotation: {rotation}")
        if proxy_config and proxy_config.get('enabled'):
            logger.info(f"Proxy: ENABLED")
        logger.info(f"Time range: {start_time} to {end_time}")
        logger.info(f"Duration: {(end_time - start_time).total_seconds() / 3600:.2f} hours")
        logger.info(f"{'='*60}")
        
        # Pass shutdown_event to collector for graceful shutdown during fetching
        collector = BinanceHistoricalTradeCollector(
            market=market, 
            rotation=rotation, 
            exchange=exchange, 
            proxy_config=proxy_config,
            shutdown_event=shutdown_event
        )
        
        try:
            await collector.fetch_and_save(symbol, start_time, end_time, resume=resume)
        except KeyboardInterrupt:
            logger.warning(f"\n[SHUTDOWN] Interrupted during {symbol}")
            shutdown_event.set()
        except Exception as e:
            logger.error(f"Error processing {symbol}: {e}")
            traceback.print_exc()
        
        # Delay between tasks to respect rate limits
        if i < total_tasks and not shutdown_event.is_set():
            await asyncio.sleep(1)
    
    logger.info(f"\n[COMPLETE] Processed {i} of {total_tasks} tasks")


async def main():
    parser = argparse.ArgumentParser(
        description='Collect historical trade data from Binance',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Collect last 24 hours for single symbol
  python scripts/collect_historical_trades.py --symbol BTCUSDT --market futures --hours 24
  
  # Collect with daily file rotation
  python scripts/collect_historical_trades.py --symbol BTCUSDT --hours 48 --rotation daily
  
  # Collect multiple symbols sequentially
  python scripts/collect_historical_trades.py --symbols BTCUSDT ETHUSDT SOLUSDT --hours 24
  
  # Collect multiple symbols in PARALLEL
  python scripts/collect_historical_trades.py --symbols BTCUSDT ETHUSDT SOLUSDT --hours 24 --parallel
  
  # Collect specific time range
  python scripts/collect_historical_trades.py --symbol BTCUSDT --start "2025-12-01 00:00:00" --end "2025-12-08 00:00:00"
  
  # Use config file with parallel mode
  python scripts/collect_historical_trades.py --config historical_tasks.json --parallel
"""
    )
    parser.add_argument('--config', type=str, help='JSON config file with fetch tasks')
    parser.add_argument('--symbol', type=str, help='Single symbol to fetch')
    parser.add_argument('--symbols', type=str, nargs='+', help='Multiple symbols to fetch')
    parser.add_argument('--market', type=str, default='futures', choices=['futures', 'spot'],
                        help='Market type (default: futures)')
    parser.add_argument('--hours', type=int, help='Fetch last N hours')
    parser.add_argument('--start', type=str, help='Start datetime (YYYY-MM-DD HH:MM:SS)')
    parser.add_argument('--end', type=str, help='End datetime (YYYY-MM-DD HH:MM:SS)')
    parser.add_argument('--rotation', type=str, default='none',
                        choices=['none', 'daily', 'weekly', 'monthly', 'yearly'],
                        help='File rotation strategy (default: none)')
    parser.add_argument('--parallel', action='store_true',
                        help='Fetch multiple symbols in parallel (simultaneously)')
    parser.add_argument('--no-resume', action='store_true', 
                        help='Do not resume from existing data, fetch from start')
    
    # Proxy arguments
    parser.add_argument('--proxy-enabled', action='store_true',
                       help='Enable proxy for connections')
    parser.add_argument('--http-proxy', type=str, default='',
                       help='HTTP/HTTPS proxy URL (e.g., http://user:pass@host:port)')
    parser.add_argument('--socks-proxy', type=str, default='',
                       help='SOCKS5 proxy URL (e.g., socks5://user:pass@host:port)')
    
    args = parser.parse_args()
    
    # Build proxy config from CLI args (normalize format)
    cli_proxy_config = {
        'enabled': args.proxy_enabled,
        'http_proxy': normalize_proxy_url(args.http_proxy, 'http'),
        'https_proxy': normalize_proxy_url(args.http_proxy, 'http'),
        'socks_proxy': normalize_proxy_url(args.socks_proxy, 'socks5')
    }
    
    # Try to load proxy from default config if CLI proxy not specified
    if not args.proxy_enabled and not args.http_proxy:
        default_config_path = project_root / 'config' / 'collect_config.json'
        if default_config_path.exists():
            try:
                with open(default_config_path, 'r') as f:
                    default_config = json.load(f)
                default_proxy = parse_proxy_config(default_config)
                if default_proxy.get('enabled'):
                    cli_proxy_config = default_proxy
                    logger.info(f"Using proxy from default config: {default_config_path.name}")
            except Exception as e:
                logger.debug(f"Could not load default proxy config: {e}")
    
    # If config file provided, use it
    if args.config:
        config_path = Path(args.config)
        if not config_path.exists():
            # Try relative to config directory
            config_path = project_root / 'config' / args.config
        
        if not config_path.exists():
            logger.error(f"Config file not found: {args.config}")
            return
        
        logger.info(f"Loading config from: {config_path}")
        config = load_config_file(str(config_path))
        
        tasks = config.get('tasks', [])
        if not tasks:
            logger.error("No 'tasks' found in config file")
            return
        
        # Get global settings from config or CLI
        global_rotation = config.get('rotation', args.rotation)
        
        # Check parallel mode from config file settings, CLI overrides
        settings = config.get('settings', {})
        use_parallel = args.parallel or settings.get('parallel', False)
        
        # Parse proxy config from config file, CLI args override
        proxy_config = parse_proxy_config(config)
        if args.proxy_enabled:
            proxy_config = cli_proxy_config
        
        logger.info(f"Found {len(tasks)} fetch task(s) in config")
        logger.info(f"Parallel mode: {use_parallel}")
        
        if use_parallel:
            await process_fetch_tasks_parallel(
                tasks, 
                global_rotation=global_rotation,
                resume=not args.no_resume,
                proxy_config=proxy_config
            )
        else:
            await process_fetch_tasks(
                tasks, 
                resume=not args.no_resume,
                global_rotation=global_rotation,
                proxy_config=proxy_config
            )
        return
    
    # Otherwise use command-line arguments
    # Determine symbols
    if args.symbols:
        symbols = args.symbols
    elif args.symbol:
        symbols = [args.symbol]
    else:
        logger.error("Must provide --config, --symbol, or --symbols")
        return
    
    # Determine time range
    if args.hours:
        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(hours=args.hours)
    elif args.start and args.end:
        start_time = datetime.strptime(args.start, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
        end_time = datetime.strptime(args.end, '%Y-%m-%d %H:%M:%S').replace(tzinfo=timezone.utc)
    else:
        logger.error("Must provide either --hours or both --start and --end")
        return
    
    logger.info(f"Fetching trade data for {len(symbols)} symbol(s)")
    logger.info(f"Time range: {start_time} to {end_time}")
    logger.info(f"Duration: {(end_time - start_time).total_seconds() / 3600:.2f} hours")
    logger.info(f"Rotation: {args.rotation}")
    if args.parallel and len(symbols) > 1:
        logger.info(f"Mode: PARALLEL")
    
    # Build tasks from command-line args
    if args.hours:
        tasks = [{'symbol': s, 'market': args.market, 'hours': args.hours, 'rotation': args.rotation}
                 for s in symbols]
    else:
        tasks = [{'symbol': s, 'market': args.market, 'start': args.start, 'end': args.end, 'rotation': args.rotation}
                 for s in symbols]
    
    if args.parallel and len(symbols) > 1:
        await process_fetch_tasks_parallel(
            tasks,
            global_rotation=args.rotation,
            resume=not args.no_resume,
            proxy_config=cli_proxy_config
        )
    else:
        await process_fetch_tasks(
            tasks, 
            resume=not args.no_resume,
            global_rotation=args.rotation,
            proxy_config=cli_proxy_config
        )


if __name__ == '__main__':
    # Fix Windows event loop policy for aiohttp
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    asyncio.run(main())
