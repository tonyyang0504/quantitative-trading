"""
Collect Real-time Trade Data from Binance

This script collects real-time trade data using WebSocket streaming.
Data is saved to HDF5 files for backtesting.

Features:
- WebSocket streaming for real-time trade collection
- Automatic dual-mode (WebSocket + REST backfill) when resuming with existing data
- Automatic deduplication (on save and post-collection)
- Completeness verification using DataCompletenessVerifier
- Automatic gap detection and filling
- Resume from existing file with automatic gap backfill
- Sort by trade ID for correct market sequence

Default Behavior (production-ready):
- resume=True: Automatically continues from last saved trade
- verify=True: Verifies data completeness after collection
- deduplicate=True: Removes duplicate trades after collection
- fill_gaps=True: Fills any gaps found during verification

Collection Modes:
- Normal Mode: WebSocket streaming (when no existing data)
- Dual Mode: WebSocket + REST backfill (automatic when resuming with existing data)
  - WebSocket collects live trades in real-time
  - REST backfills gap from last saved trade to first WebSocket trade
  - Both streams merged and deduplicated

Binance aggTrade WebSocket stream format:
{
    "e": "aggTrade",    // Event type
    "E": 1672515782136, // Event time
    "s": "BTCUSDT",     // Symbol
    "a": 164536,        // Aggregate trade ID
    "p": "16800.50",    // Price
    "q": "0.500",       // Quantity
    "f": 265234,        // First trade ID
    "l": 265235,        // Last trade ID
    "T": 1672515782136, // Trade time
    "m": true           // Is buyer maker? (true = sell, false = buy)
}

Usage:
    # Basic collection for 24 hours (all data integrity features enabled by default)
    python scripts/collect_realtime_trades.py --symbol BTCUSDT --hours 24
    
    # Continuous collection (runs until Ctrl+C)
    python scripts/collect_realtime_trades.py --symbol BTCUSDT --continuous
    
    # Start fresh, ignoring existing data
    python scripts/collect_realtime_trades.py --symbol BTCUSDT --hours 24 --no-resume
    
    # Skip post-processing (faster, but no data integrity checks)
    python scripts/collect_realtime_trades.py --symbol BTCUSDT --hours 24 --no-verify --no-deduplicate --no-fill-gaps
    
    # Spot market
    python scripts/collect_realtime_trades.py --symbol BTCFDUSD --market spot --hours 24
    
    # Using config file for multiple symbols
    python scripts/collect_realtime_trades.py --config config/collect_trades_config.json
    
    # Parallel collection of multiple symbols
    python scripts/collect_realtime_trades.py --config config/collect_trades_config.json --parallel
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
import traceback
import websockets
from websockets_proxy import Proxy, proxy_connect
import time
from datetime import datetime, timedelta, timezone
from typing import List, Dict, Optional, Callable
from dataclasses import dataclass, field

from src.data.data_completeness_verifier import DataCompletenessVerifier
from src.utils.log_cleanup import cleanup_all_log_dirs

# Configure logging with file output
# Note: Must configure AFTER imports to ensure proper setup
project_root = Path(__file__).parent.parent
log_dir = project_root / 'logs' / 'realtime_trades'
log_dir.mkdir(parents=True, exist_ok=True)

log_filename = f"realtime_trades_{datetime.now().strftime('%Y%m%d_%H')}.log"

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
    
    Config format:
    {
        "proxy": {
            "enabled": true,
            "http_proxy": "http://user:pass@host:port" or "host:port:user:pass",
            "https_proxy": "http://user:pass@host:port",  # optional, defaults to http_proxy
            "socks_proxy": "socks5://user:pass@host:port"  # optional, for WebSocket
        }
    }
    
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


async def create_websocket_connection(ws_url: str, proxy_config: dict, **kwargs):
    """
    Create a WebSocket connection with optional proxy support.
    """
    if proxy_config.get('enabled'):
        proxy_url = proxy_config.get('socks_proxy') or proxy_config.get('http_proxy')
        
        if proxy_url:
            display_url = proxy_url.split('@')[-1] if '@' in proxy_url else proxy_url
            logger.info(f"Using WebSocket proxy: {display_url}")
            
            proxy = Proxy.from_url(proxy_url)
            return proxy_connect(ws_url, proxy=proxy, **kwargs)
    
    return websockets.connect(ws_url, **kwargs)


@dataclass
class TradeBuffer:
    """Buffer for collecting trades before saving"""
    symbol: str
    trades: List[Dict] = field(default_factory=list)
    last_trade_id: int = 0
    last_save_time: float = 0.0
    total_saved: int = 0
    
    def add(self, trade: Dict):
        """Add trade to buffer"""
        self.trades.append(trade)
        trade_id = trade.get('a', 0)
        if trade_id > self.last_trade_id:
            self.last_trade_id = trade_id
    
    def clear(self):
        """Clear buffer after saving"""
        self.trades.clear()
        self.last_save_time = time.time()
    
    def size(self) -> int:
        return len(self.trades)


class BinanceRealtimeTradeCollector:
    """Collect real-time trade data using WebSocket (with REST for backfill/gap filling)"""
    
    def __init__(
        self,
        market: str = 'futures',
        rotation: str = 'daily',
        exchange: str = 'binance',
        proxy_config: Optional[dict] = None
    ):
        """
        Initialize trade collector.
        
        Args:
            market: 'futures' or 'spot'
            rotation: File rotation period - 'none', 'daily', 'weekly', 'monthly', 'yearly'
            exchange: Exchange name (default: binance)
            proxy_config: Proxy configuration dict with enabled, http_proxy, socks_proxy keys
        """
        self.market = market
        self.rotation = rotation
        self.exchange = exchange
        self.proxy_config = proxy_config or {'enabled': False, 'http_proxy': '', 'https_proxy': '', 'socks_proxy': ''}
        
        # Track current output file for rotation
        self.current_output_file: Optional[str] = None
        self.current_rotation_key: Optional[str] = None
        
        # API endpoints
        if market == 'futures':
            self.rest_base_url = 'https://fapi.binance.com'
            self.rest_trades_endpoint = '/fapi/v1/aggTrades'
            self.ws_base_url = 'wss://fstream.binance.com/ws'
        else:  # spot
            self.rest_base_url = 'https://api.binance.com'
            self.rest_trades_endpoint = '/api/v3/aggTrades'
            self.ws_base_url = 'wss://stream.binance.com:9443/ws'
        
        # State
        self.running = False
        self.trade_buffer: Optional[TradeBuffer] = None
        
        # Statistics
        self.stats = {
            'trades_collected': 0,
            'trades_saved': 0,
            'errors': 0,
            'reconnects': 0,
            'duplicates_removed': 0,
            'gaps': []
        }
        
        # Data completeness verifier (instance-level for efficiency)
        self.verifier = DataCompletenessVerifier()
        
        # Gap tracking
        self.last_trade_timestamp: Optional[float] = None
        self.expected_max_gap_seconds: float = 5.0  # Alert if no trades for 5+ seconds
    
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
            return str(data_dir / f'{self.exchange}_{self.market}_trades_{symbol_lower}_realtime.h5')
        
        # Extract year from rotation key
        year = rotation_key[:4]
        
        # Build directory path: data/trades/{rotation}/{exchange}/{market}/{year}/
        data_dir = project_root / 'data' / 'trades' / self.rotation / self.exchange / self.market / year
        data_dir.mkdir(parents=True, exist_ok=True)
        
        # Filename: {exchange}_{market}_trades_{symbol}_{rotation_key}.h5
        filename = f'{self.exchange}_{self.market}_trades_{symbol_lower}_{rotation_key}.h5'
        
        return str(data_dir / filename)
    
    def _check_rotation_needed(self, timestamp: Optional[float] = None) -> tuple:
        """
        Check if file rotation is needed based on timestamp.
        
        Args:
            timestamp: Unix timestamp to check
            
        Returns:
            Tuple of (rotation_needed, new_rotation_key)
        """
        new_key = self._get_rotation_key(timestamp)
        
        if self.current_rotation_key is None or new_key != self.current_rotation_key:
            return True, new_key
        
        return False, self.current_rotation_key
    
    # =========================================================================
    # Gap Detection Methods
    # =========================================================================
    
    def check_and_log_gap(self, current_timestamp: float, symbol: str = "") -> Optional[tuple]:
        """
        Check if there's a gap since the last trade.
        
        Args:
            current_timestamp: Current trade timestamp (in seconds)
            symbol: Trading symbol for logging
            
        Returns:
            Tuple of (gap_start, gap_end, gap_seconds) if gap detected, None otherwise
        """
        if self.last_trade_timestamp is None:
            self.last_trade_timestamp = current_timestamp
            return None
        
        actual_gap = current_timestamp - self.last_trade_timestamp
        
        if actual_gap > self.expected_max_gap_seconds:
            # Gap detected!
            gap_info = (
                self.last_trade_timestamp,
                current_timestamp,
                actual_gap
            )
            self.stats['gaps'].append(gap_info)
            
            gap_start_str = datetime.fromtimestamp(self.last_trade_timestamp).strftime('%Y-%m-%d %H:%M:%S')
            gap_end_str = datetime.fromtimestamp(current_timestamp).strftime('%Y-%m-%d %H:%M:%S')
            
            symbol_prefix = f"[{symbol}] " if symbol else ""
            logger.warning(
                f"{symbol_prefix}GAP DETECTED: {actual_gap:.2f}s of no trades "
                f"({gap_start_str} to {gap_end_str})"
            )
            
            self.last_trade_timestamp = current_timestamp
            return gap_info
        
        self.last_trade_timestamp = current_timestamp
        return None
    
    # =========================================================================
    # REST API Methods
    # =========================================================================
    
    async def fetch_rest_trades(
        self,
        session: aiohttp.ClientSession,
        symbol: str,
        from_id: Optional[int] = None,
        start_time: Optional[int] = None,
        end_time: Optional[int] = None,
        limit: int = 1000
    ) -> List[Dict]:
        """
        Fetch one page of trades via REST API (max 1000).
        
        Args:
            session: aiohttp session
            symbol: Trading pair symbol
            from_id: Trade ID to start from (for pagination)
            start_time: Start timestamp in milliseconds (optional)
            end_time: End timestamp in milliseconds (optional)
            limit: Max trades per request (default 1000)
            
        Returns:
            List of trade dictionaries (max 1000)
        """
        url = f"{self.rest_base_url}{self.rest_trades_endpoint}"
        params = {'symbol': symbol, 'limit': limit}
        
        # Use fromId for pagination (more reliable than time-based)
        if from_id is not None:
            params['fromId'] = from_id
        elif start_time is not None and end_time is not None:
            params['startTime'] = start_time
            params['endTime'] = end_time
        
        for attempt in range(3):
            try:
                async with session.get(url, params=params, timeout=10) as response:
                    if response.status == 429:  # Rate limited
                        wait_time = min(60, 2 ** attempt * 5)
                        logger.warning(f"[{symbol}] Rate limited, waiting {wait_time}s...")
                        await asyncio.sleep(wait_time)
                        continue
                    
                    if response.status != 200:
                        logger.error(f"[{symbol}] REST API error: {response.status}")
                        text = await response.text()
                        logger.error(f"[{symbol}] Response: {text}")
                        return []
                    
                    trades = await response.json()
                    return trades
                    
            except asyncio.TimeoutError:
                logger.warning(f"[{symbol}] REST timeout on attempt {attempt + 1}")
                await asyncio.sleep(1)
            except Exception as e:
                logger.error(f"[{symbol}] REST error: {e}")
                self.stats['errors'] += 1
                await asyncio.sleep(1)
        
        return []
    
    async def fetch_trades_complete(
        self,
        session: aiohttp.ClientSession,
        symbol: str,
        start_time: int,
        end_time: int
    ) -> List[Dict]:
        """
        Fetch ALL trades in a time window using pagination (handles >1000 trades).
        
        Ported from collect_historical_trades.py for robust gap filling.
        
        Args:
            session: aiohttp session
            symbol: Trading pair symbol
            start_time: Start timestamp in milliseconds
            end_time: End timestamp in milliseconds
            
        Returns:
            Complete list of all trades in the range (no 1000-trade limit)
        """
        all_trades = []
        rate_limit_delay = 0.1  # 100ms between requests
        
        # First request with time range
        trades = await self.fetch_rest_trades(session, symbol, start_time=start_time, end_time=end_time)
        
        if not trades:
            return all_trades
        
        all_trades.extend(trades)
        
        # Continue fetching if we hit the 1000 limit
        while len(trades) == 1000:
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
            await asyncio.sleep(rate_limit_delay)
            trades = await self.fetch_rest_trades(session, symbol, from_id=last_trade_id + 1)
            
            if not trades:
                break
            
            # Filter trades within time range
            trades = [t for t in trades if t['T'] <= end_time]
            all_trades.extend(trades)
            
            if trades and trades[-1]['T'] >= end_time:
                break
        
        if len(all_trades) > 1000:
            logger.info(f"  [{symbol}] Paginated fetch: {len(all_trades)} trades (>1000 limit)")
        
        return all_trades
    
    async def collect_rest(
        self,
        symbol: str,
        duration_seconds: float,
        interval_ms: int = 1000,
        output_file: Optional[str] = None,
        save_interval: int = 1000,
        on_trade: Optional[Callable] = None,
        resume_from_id: Optional[int] = None
    ) -> int:
        """
        Collect trades using REST API polling.
        
        Args:
            symbol: Trading symbol
            duration_seconds: Collection duration in seconds
            interval_ms: Polling interval in milliseconds
            output_file: HDF5 output file path
            save_interval: Number of trades to buffer before saving
            on_trade: Optional callback for each trade batch
            resume_from_id: If provided, start from this trade ID (for resuming)
            
        Returns:
            Total number of trades collected
        """
        interval_sec = interval_ms / 1000.0
        end_time = time.time() + duration_seconds
        
        logger.info(f"Starting REST trade collection for {symbol}")
        logger.info(f"  Interval: {interval_ms}ms, Duration: {duration_seconds/3600:.2f}h")
        if resume_from_id:
            logger.info(f"  Resuming from trade ID: {resume_from_id:,}")
        
        self.running = True
        self.trade_buffer = TradeBuffer(symbol=symbol)
        last_trade_id = resume_from_id if resume_from_id else 0
        
        async with create_http_session(self.proxy_config) as session:
            while self.running and time.time() < end_time:
                loop_start = time.time()
                
                # Fetch trades from last known ID
                from_id = last_trade_id + 1 if last_trade_id > 0 else None
                trades = await self.fetch_rest_trades(session, symbol, from_id=from_id)
                
                if trades:
                    # Filter out duplicates by trade ID
                    new_trades = [t for t in trades if t['a'] > last_trade_id]
                    
                    for trade in new_trades:
                        self.trade_buffer.add(trade)
                        self.stats['trades_collected'] += 1
                        
                        if on_trade:
                            on_trade(trade)
                    
                    if new_trades:
                        last_trade_id = new_trades[-1]['a']
                    
                    # Save if buffer is large enough
                    if output_file and self.trade_buffer.size() >= save_interval:
                        self._save_trades(output_file)
                
                # Wait for next interval
                elapsed = time.time() - loop_start
                sleep_time = max(0, interval_sec - elapsed)
                if sleep_time > 0:
                    await asyncio.sleep(sleep_time)
        
        # Save remaining trades
        if output_file and self.trade_buffer.size() > 0:
            self._save_trades(output_file)
        
        return self.stats['trades_collected']
    
    # =========================================================================
    # WebSocket Methods
    # =========================================================================
    
    async def collect_websocket(
        self,
        symbol: str,
        duration_seconds: float,
        output_file: Optional[str] = None,
        save_interval_seconds: float = 10.0,
        on_trade: Optional[Callable] = None
    ) -> int:
        """
        Collect trades using WebSocket stream.
        
        Args:
            symbol: Trading symbol
            duration_seconds: Collection duration in seconds
            output_file: HDF5 output file path
            save_interval_seconds: How often to save buffered trades (seconds)
            on_trade: Callback for each trade
            
        Returns:
            Total number of trades collected
        """
        symbol_lower = symbol.lower()
        
        # WebSocket aggTrade stream URL
        ws_url = f"{self.ws_base_url}/{symbol_lower}@aggTrade"
        
        infinite_mode = duration_seconds == float('inf')
        end_time = float('inf') if infinite_mode else time.time() + duration_seconds
        
        logger.info(f"Starting WebSocket trade collection for {symbol}")
        logger.info(f"  Stream: {ws_url}")
        if infinite_mode:
            logger.info(f"  Duration: CONTINUOUS (Ctrl+C to stop)")
        else:
            logger.info(f"  Duration: {duration_seconds/3600:.2f}h")
        logger.info(f"  Save interval: {save_interval_seconds}s")
        
        self.running = True
        self.trade_buffer = TradeBuffer(symbol=symbol)
        self.trade_buffer.last_save_time = time.time()
        
        while self.running and time.time() < end_time:
            try:
                async with await create_websocket_connection(ws_url, self.proxy_config, ping_interval=30, ping_timeout=10) as ws:
                    logger.info(f"  [{symbol}] WebSocket connected")
                    
                    while self.running and time.time() < end_time:
                        try:
                            msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
                            trade = json.loads(msg)
                            
                            # Check for gaps (no trades for extended period)
                            trade_timestamp = trade['T'] / 1000.0 if trade['T'] > 1e12 else trade['T']
                            self.check_and_log_gap(trade_timestamp, symbol)
                            
                            # Add to buffer
                            self.trade_buffer.add(trade)
                            self.stats['trades_collected'] += 1
                            
                            if on_trade:
                                on_trade(trade)
                            
                            # Save periodically
                            current_time = time.time()
                            if output_file and (current_time - self.trade_buffer.last_save_time) >= save_interval_seconds:
                                if self.trade_buffer.size() > 0:
                                    self._save_trades(output_file, symbol)
                                    
                                    # Log progress
                                    if infinite_mode:
                                        logger.info(
                                            f"  [{symbol}] Saved {self.stats['trades_saved']:,} trades total, "
                                            f"{self.trade_buffer.size()} buffered"
                                        )
                                    else:
                                        remaining = end_time - current_time
                                        logger.info(
                                            f"  [{symbol}] Saved {self.stats['trades_saved']:,} trades, "
                                            f"{self.trade_buffer.size()} buffered, "
                                            f"{remaining/3600:.2f}h remaining"
                                        )
                            
                        except asyncio.TimeoutError:
                            # No message received, check if we should save
                            current_time = time.time()
                            if output_file and (current_time - self.trade_buffer.last_save_time) >= save_interval_seconds:
                                if self.trade_buffer.size() > 0:
                                    self._save_trades(output_file, symbol)
                            continue
                            
                        except websockets.exceptions.ConnectionClosed:
                            logger.warning(f"[{symbol}] WebSocket connection closed")
                            break
                            
            except Exception as e:
                logger.error(f"[{symbol}] WebSocket error: {e}")
                self.stats['errors'] += 1
                self.stats['reconnects'] += 1
                
                if self.running and time.time() < end_time:
                    logger.info(f"[{symbol}] Reconnecting in 2s...")
                    await asyncio.sleep(2)
        
        # Save remaining trades
        if output_file and self.trade_buffer.size() > 0:
            self._save_trades(output_file, symbol)
        
        return self.stats['trades_collected']
    
    # =========================================================================
    # Dual Mode Collection (WebSocket + REST Backfill)
    # =========================================================================
    
    async def collect_dual_mode(
        self,
        symbol: str,
        duration_seconds: float,
        output_file: str,
        save_interval_seconds: float = 10.0,
        resume_from_id: Optional[int] = None
    ) -> int:
        """
        Dual-mode collection: WebSocket for live data + REST for backfilling.
        
        This runs both methods simultaneously:
        1. WebSocket: Collects real-time trades as they happen
        2. REST: Backfills from resume_from_id (or first WebSocket trade) forward
        
        REST stops when it catches up to the first trade received by WebSocket.
        WebSocket continues for the full duration.
        
        Args:
            symbol: Trading symbol
            duration_seconds: Collection duration in seconds
            output_file: HDF5 output file path
            save_interval_seconds: How often to save buffered trades
            resume_from_id: If provided, REST backfills from this ID forward
            
        Returns:
            Total number of trades collected
        """
        symbol_lower = symbol.lower()
        infinite_mode = duration_seconds == float('inf') or duration_seconds <= 0
        end_time = float('inf') if infinite_mode else time.time() + duration_seconds
        
        logger.info(f"\n{'='*60}")
        logger.info(f"Starting DUAL MODE collection for {symbol}")
        logger.info(f"{'='*60}")
        logger.info(f"  WebSocket: Real-time trades")
        logger.info(f"  REST: Backfill from {'last saved ID' if resume_from_id else 'first WS trade'}")
        if infinite_mode:
            logger.info(f"  Duration: CONTINUOUS (Ctrl+C to stop)")
        else:
            logger.info(f"  Duration: {duration_seconds/3600:.2f}h")
        logger.info(f"  Output: {output_file}")
        
        self.running = True
        
        # Shared state between WebSocket and REST
        ws_first_trade_id: Optional[int] = None  # First trade ID received by WebSocket
        ws_first_trade_event = asyncio.Event()   # Signal when first WS trade received
        rest_backfill_complete = asyncio.Event() # Signal when REST catches up
        
        # Separate buffers for WS and REST to avoid conflicts
        ws_trades: List[Dict] = []
        rest_trades: List[Dict] = []
        ws_lock = asyncio.Lock()
        rest_lock = asyncio.Lock()
        
        # Stats for dual mode
        dual_stats = {
            'ws_trades': 0,
            'rest_trades': 0,
            'rest_backfill_complete': False,
            'ws_first_trade_id': None,
            'rest_last_trade_id': resume_from_id or 0
        }
        
        async def websocket_collector():
            """WebSocket collector coroutine - collects real-time trades"""
            nonlocal ws_first_trade_id
            
            ws_url = f"{self.ws_base_url}/{symbol_lower}@aggTrade"
            
            while self.running and time.time() < end_time:
                try:
                    async with await create_websocket_connection(ws_url, self.proxy_config, ping_interval=30, ping_timeout=10) as ws:
                        logger.info(f"[{symbol}] [WS] Connected")
                        
                        while self.running and time.time() < end_time:
                            try:
                                msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
                                trade = json.loads(msg)
                                trade_id = trade['a']
                                
                                # Record first trade ID for REST to target
                                if ws_first_trade_id is None:
                                    ws_first_trade_id = trade_id
                                    dual_stats['ws_first_trade_id'] = trade_id
                                    ws_first_trade_event.set()
                                    logger.info(f"[{symbol}] [WS] First trade ID: {trade_id:,}")
                                
                                # Add to WS buffer
                                async with ws_lock:
                                    ws_trades.append(trade)
                                    dual_stats['ws_trades'] += 1
                                    self.stats['trades_collected'] += 1
                                
                            except asyncio.TimeoutError:
                                continue
                            except websockets.exceptions.ConnectionClosed:
                                logger.warning(f"[{symbol}] [WS] Connection closed, reconnecting...")
                                break
                                
                except Exception as e:
                    logger.error(f"[{symbol}] [WS] Error: {e}")
                    self.stats['errors'] += 1
                    self.stats['reconnects'] += 1
                    if self.running and time.time() < end_time:
                        await asyncio.sleep(2)
            
            logger.info(f"[{symbol}] [WS] Collector finished: {dual_stats['ws_trades']:,} trades")
        
        async def rest_backfiller():
            """REST backfiller coroutine - fills gap from resume point to WS start"""
            nonlocal rest_backfill_complete
            
            # Wait for first WebSocket trade (or timeout after 30s)
            if not resume_from_id:
                try:
                    await asyncio.wait_for(ws_first_trade_event.wait(), timeout=30.0)
                except asyncio.TimeoutError:
                    logger.warning(f"[{symbol}] [REST] Timeout waiting for first WS trade, skipping backfill")
                    rest_backfill_complete.set()
                    return
            
            # Determine target: fill from resume_from_id to ws_first_trade_id
            start_from_id = resume_from_id if resume_from_id else 0
            target_id = ws_first_trade_id if ws_first_trade_id else None
            
            if start_from_id == 0 and target_id is None:
                logger.info(f"[{symbol}] [REST] No backfill needed (no resume point and no WS trades yet)")
                rest_backfill_complete.set()
                return
            
            if target_id and start_from_id >= target_id:
                logger.info(f"[{symbol}] [REST] No backfill needed (resume ID {start_from_id:,} >= WS first ID {target_id:,})")
                rest_backfill_complete.set()
                dual_stats['rest_backfill_complete'] = True
                return
            
            logger.info(f"[{symbol}] [REST] Backfilling from ID {start_from_id:,} to {target_id:,}" if target_id else f"[{symbol}] [REST] Backfilling from ID {start_from_id:,}")
            
            current_from_id = start_from_id
            
            async with create_http_session(self.proxy_config) as session:
                while self.running:
                    # Check if we've caught up to WebSocket
                    if target_id and current_from_id >= target_id:
                        logger.info(f"[{symbol}] [REST] Backfill complete! Caught up to WS at ID {current_from_id:,}")
                        rest_backfill_complete.set()
                        dual_stats['rest_backfill_complete'] = True
                        break
                    
                    # Update target if WS has received trades
                    if ws_first_trade_id and (target_id is None or ws_first_trade_id > target_id):
                        target_id = ws_first_trade_id
                    
                    # Fetch trades from current position
                    trades = await self.fetch_rest_trades(
                        session, symbol,
                        from_id=current_from_id + 1 if current_from_id > 0 else None
                    )
                    
                    if not trades:
                        # No more trades available, wait and retry
                        await asyncio.sleep(0.5)
                        continue
                    
                    # Filter trades: only keep those before the WS first trade
                    if target_id:
                        trades = [t for t in trades if t['a'] < target_id]
                    
                    if trades:
                        async with rest_lock:
                            rest_trades.extend(trades)
                            dual_stats['rest_trades'] += len(trades)
                            self.stats['trades_collected'] += len(trades)
                        
                        # Update position
                        last_trade = trades[-1]
                        current_from_id = last_trade['a']
                        dual_stats['rest_last_trade_id'] = current_from_id
                        
                        # Log progress
                        if target_id:
                            progress = (current_from_id - start_from_id) / (target_id - start_from_id) * 100 if target_id > start_from_id else 100
                            logger.info(f"[{symbol}] [REST] Progress: {progress:.1f}% (ID {current_from_id:,} / {target_id:,}), {dual_stats['rest_trades']:,} trades")
                        else:
                            logger.info(f"[{symbol}] [REST] Fetched {len(trades)} trades, last ID: {current_from_id:,}")
                    
                    # Small delay to avoid rate limiting
                    await asyncio.sleep(0.1)
            
            logger.info(f"[{symbol}] [REST] Backfiller finished: {dual_stats['rest_trades']:,} trades")
        
        async def periodic_saver():
            """Periodically save buffered trades from both WS and REST"""
            last_save = time.time()
            
            while self.running and time.time() < end_time:
                await asyncio.sleep(1.0)  # Check every second
                
                current_time = time.time()
                if (current_time - last_save) >= save_interval_seconds:
                    # Collect trades from both buffers
                    all_trades = []
                    
                    async with ws_lock:
                        if ws_trades:
                            all_trades.extend(ws_trades.copy())
                            ws_trades.clear()
                    
                    async with rest_lock:
                        if rest_trades:
                            all_trades.extend(rest_trades.copy())
                            rest_trades.clear()
                    
                    if all_trades:
                        # Sort by trade ID to maintain order
                        all_trades.sort(key=lambda t: t['a'])
                        
                        # Use trade buffer for saving
                        self.trade_buffer = TradeBuffer(symbol=symbol)
                        for trade in all_trades:
                            self.trade_buffer.add(trade)
                        
                        self._save_trades(output_file, symbol)
                        
                        logger.info(
                            f"[{symbol}] [SAVE] Saved {len(all_trades):,} trades "
                            f"(WS: {dual_stats['ws_trades']:,}, REST: {dual_stats['rest_trades']:,}), "
                            f"Total saved: {self.stats['trades_saved']:,}"
                        )
                    
                    last_save = current_time
                
                # Check if both are done
                if rest_backfill_complete.is_set() and not self.running:
                    break
            
            # Final save
            all_trades = []
            async with ws_lock:
                all_trades.extend(ws_trades)
                ws_trades.clear()
            async with rest_lock:
                all_trades.extend(rest_trades)
                rest_trades.clear()
            
            if all_trades:
                all_trades.sort(key=lambda t: t['a'])
                self.trade_buffer = TradeBuffer(symbol=symbol)
                for trade in all_trades:
                    self.trade_buffer.add(trade)
                self._save_trades(output_file, symbol)
                logger.info(f"[{symbol}] [SAVE] Final save: {len(all_trades):,} trades")
        
        # Run all coroutines concurrently
        try:
            await asyncio.gather(
                websocket_collector(),
                rest_backfiller(),
                periodic_saver()
            )
        except asyncio.CancelledError:
            logger.info("  [DUAL] Collection cancelled")
        
        # Print summary
        logger.info(f"\n{'='*60}")
        logger.info(f"DUAL MODE Collection Complete: {symbol}")
        logger.info(f"{'='*60}")
        logger.info(f"  WebSocket trades: {dual_stats['ws_trades']:,}")
        logger.info(f"  REST backfill trades: {dual_stats['rest_trades']:,}")
        logger.info(f"  Total trades collected: {self.stats['trades_collected']:,}")
        logger.info(f"  Total trades saved: {self.stats['trades_saved']:,}")
        logger.info(f"  Backfill complete: {dual_stats['rest_backfill_complete']}")
        if dual_stats['ws_first_trade_id']:
            logger.info(f"  WS first trade ID: {dual_stats['ws_first_trade_id']:,}")
        if dual_stats['rest_last_trade_id']:
            logger.info(f"  REST last trade ID: {dual_stats['rest_last_trade_id']:,}")
        
        return self.stats['trades_collected']
    
    # =========================================================================
    # Data Storage Methods
    # =========================================================================
    
    def _save_trades(self, output_file: str, symbol: str = ""):
        """Save buffered trades to HDF5 file"""
        if not self.trade_buffer or self.trade_buffer.size() == 0:
            return
        
        trades = self.trade_buffer.trades
        symbol_for_log = symbol if symbol else self.trade_buffer.symbol
        
        # Convert to numpy array
        trade_array = self._convert_trades_to_array(trades)
        
        if len(trade_array) == 0:
            self.trade_buffer.clear()
            return
        
        # Sort by order_id (trade ID) - NOT timestamp!
        # Reason: Multiple trades can occur in the same millisecond.
        # Order ID is sequential and unique, preserving true market sequence.
        trade_array = np.sort(trade_array, order='order_id')
        
        # Convert to HDF5 format (fixed-length strings for compatibility)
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
        
        # Append or create file
        mode = 'a' if Path(output_file).exists() else 'w'
        
        try:
            with h5py.File(output_file, mode) as f:
                if 'trades' in f:
                    dataset = f['trades']
                    existing_count = dataset.shape[0]
                    
                    # Check if dataset is resizable
                    is_resizable = dataset.maxshape[0] is None
                    
                    if not is_resizable:
                        # Migrate to resizable format
                        self._migrate_to_resizable(f, trade_array_hdf5)
                    else:
                        # Memory-efficient deduplication using order_id
                        overlap_check_size = min(existing_count, len(trade_array_hdf5) * 2, 100000)
                        
                        if overlap_check_size > 0:
                            existing_tail = dataset[existing_count - overlap_check_size:]
                            existing_order_ids = set(existing_tail['order_id'])
                            new_order_ids = trade_array_hdf5['order_id']
                            mask = ~np.isin(new_order_ids, list(existing_order_ids))
                            unique_new_trades = trade_array_hdf5[mask]
                            duplicates_removed = len(trade_array_hdf5) - len(unique_new_trades)
                            self.stats['duplicates_removed'] += duplicates_removed
                        else:
                            unique_new_trades = trade_array_hdf5
                        
                        if len(unique_new_trades) > 0:
                            new_total = existing_count + len(unique_new_trades)
                            dataset.resize((new_total,))
                            dataset[existing_count:] = unique_new_trades
                            self.stats['trades_saved'] += len(unique_new_trades)
                else:
                    # Create new resizable dataset
                    f.create_dataset(
                        'trades',
                        data=trade_array_hdf5,
                        compression='gzip',
                        maxshape=(None,),
                        chunks=(min(100000, max(1000, len(trade_array_hdf5))),)
                    )
                    self.stats['trades_saved'] += len(trade_array_hdf5)
                
                # Update metadata
                f.attrs['symbol'] = self.trade_buffer.symbol
                f.attrs['market'] = self.market
                f.attrs['exchange'] = self.exchange
                f.attrs['last_update'] = datetime.now().isoformat()
                f.attrs['trade_count'] = f['trades'].shape[0]
                f.attrs['source'] = 'realtime_websocket'
                f.attrs['collection_method'] = 'websocket'
                
        except Exception as e:
            logger.error(f"[{symbol_for_log}] Error saving trades: {e}")
            self.stats['errors'] += 1
        
        self.trade_buffer.clear()
        gc.collect()
    
    def _migrate_to_resizable(self, f: h5py.File, new_trades: np.ndarray):
        """Migrate legacy fixed-size dataset to resizable format"""
        dataset = f['trades']
        existing_count = dataset.shape[0]
        
        # Read tail for dedup
        overlap_check_size = min(existing_count, len(new_trades) * 2, 100000)
        if overlap_check_size > 0:
            existing_tail = dataset[existing_count - overlap_check_size:]
            existing_order_ids = set(existing_tail['order_id'])
            mask = ~np.isin(new_trades['order_id'], list(existing_order_ids))
            unique_new_trades = new_trades[mask]
        else:
            unique_new_trades = new_trades
        
        if len(unique_new_trades) == 0:
            return
        
        # Create new resizable dataset
        new_total = existing_count + len(unique_new_trades)
        temp_name = 'trades_new'
        
        f.create_dataset(
            temp_name,
            shape=(new_total,),
            dtype=dataset.dtype,
            compression='gzip',
            maxshape=(None,),
            chunks=(min(100000, max(1000, new_total)),)
        )
        
        # Copy existing data in chunks
        chunk_size = 5_000_000
        for start_idx in range(0, existing_count, chunk_size):
            end_idx = min(start_idx + chunk_size, existing_count)
            f[temp_name][start_idx:end_idx] = dataset[start_idx:end_idx]
        
        # Append new trades
        f[temp_name][existing_count:] = unique_new_trades
        
        # Swap datasets
        del f['trades']
        f.move(temp_name, 'trades')
        
        self.stats['trades_saved'] += len(unique_new_trades)
        logger.info(f"  [MIGRATE] Converted to resizable format, added {len(unique_new_trades)} trades")
    
    def _convert_trades_to_array(self, trades: List[Dict]) -> np.ndarray:
        """
        Convert API trades to numpy structured array
        
        WebSocket aggTrade format:
        {
            "e": "aggTrade",
            "E": 1672515782136,  // Event time
            "s": "BTCUSDT",
            "a": 164536,        // Aggregate trade ID
            "p": "16800.50",    // Price
            "q": "0.500",       // Quantity
            "f": 27781,         // First trade ID
            "l": 27781,         // Last trade ID
            "T": 1672515782136, // Trade time
            "m": true           // Is buyer maker?
        }
        
        REST aggTrades format:
        {
            "a": 26129,
            "p": "0.01633102",
            "q": "4.70443515",
            "f": 27781,
            "l": 27781,
            "T": 1498793709153,
            "m": true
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
            # Handle both WebSocket (T in ms) and REST (T in ms) formats
            timestamp = trade['T'] / 1000.0 if trade['T'] > 1e12 else trade['T']
            
            trade_data.append((
                timestamp,
                trade['a'],  # Aggregate trade ID
                float(trade['p']),
                float(trade['q']),
                'sell' if trade['m'] else 'buy',  # m=true means buyer is maker (taker sold)
                0.0  # Fee not provided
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
    
    # =========================================================================
    # Resume, Verification, Deduplication, and Gap Filling
    # =========================================================================
    
    def get_resume_point(self, output_file: str) -> Optional[int]:
        """
        Get the last trade ID from existing HDF5 file for resuming.
        
        Returns the last aggregate trade ID, or None if file doesn't exist.
        """
        if not Path(output_file).exists():
            return None
        
        try:
            with h5py.File(output_file, 'r') as f:
                if 'trades' not in f:
                    return None
                
                dataset = f['trades']
                if dataset.shape[0] == 0:
                    return None
                
                # Find max order_id (trade ID)
                chunk_size = 1_000_000
                total_trades = dataset.shape[0]
                max_trade_id = 0
                
                for start_idx in range(0, total_trades, chunk_size):
                    end_idx = min(start_idx + chunk_size, total_trades)
                    chunk = dataset[start_idx:end_idx]
                    chunk_max = int(np.max(chunk['order_id']))
                    if chunk_max > max_trade_id:
                        max_trade_id = chunk_max
                
                logger.info(f"  [RESUME] Found existing data, last trade ID: {max_trade_id:,}")
                logger.info(f"  [RESUME] Existing trades: {total_trades:,}")
                
                return max_trade_id
        except Exception as e:
            logger.warning(f"  [RESUME] Could not read resume point: {e}")
            return None
    
    def verify_completeness(
        self,
        output_file: str,
        symbol: str,
        start_time: Optional[datetime] = None,
        end_time: Optional[datetime] = None,
        max_memory_trades: int = 5_000_000
    ) -> Optional[dict]:
        """
        Verify data completeness with hybrid full/streaming verification.
        
        Hybrid implementation (ported from collect_historical_trades.py):
        - For small sessions (<max_memory_trades): Use full DataCompletenessVerifier
          with exact sequential ID and range verification
        - For large sessions: Use memory-efficient streaming verification
        
        Args:
            output_file: HDF5 file path
            symbol: Trading symbol
            start_time: Optional start time filter
            end_time: Optional end time filter
            max_memory_trades: Threshold for switching to streaming mode (default 5M)
            
        Returns:
            Verification result dictionary
        """
        if not Path(output_file).exists():
            return None
        
        try:
            with h5py.File(output_file, 'r') as f:
                if 'trades' not in f:
                    return None
                
                dataset = f['trades']
                total = dataset.shape[0]
                
                if total == 0:
                    return {'is_complete': True, 'total_trades': 0, 'session_trades': 0}
                
                # Determine time range
                if start_time and end_time:
                    start_ts = start_time.timestamp()
                    end_ts = end_time.timestamp()
                else:
                    # Use entire file range - get min/max timestamps
                    start_ts = float('-inf')
                    end_ts = float('inf')
                
                # First pass: count session trades to decide verification strategy
                chunk_size = 1_000_000
                session_count = 0
                session_chunks = []
                
                for chunk_start in range(0, total, chunk_size):
                    chunk_end = min(chunk_start + chunk_size, total)
                    chunk_ts = dataset[chunk_start:chunk_end]['timestamp']
                    
                    if start_ts == float('-inf'):
                        # No time filter - count all
                        mask = np.ones(len(chunk_ts), dtype=bool)
                    else:
                        mask = (chunk_ts >= start_ts) & (chunk_ts <= end_ts)
                    
                    chunk_session_count = int(np.sum(mask))
                    
                    if chunk_session_count > 0:
                        session_count += chunk_session_count
                        session_chunks.append((chunk_start, chunk_end, mask))
                    
                    # Early exit if we know it's too large for full verification
                    if session_count > max_memory_trades:
                        break
                
                if session_count < 2:
                    logger.info(f"  [VERIFY] Only {session_count} trades in session range")
                    return {'is_complete': True, 'session_trades': session_count, 'total_trades': total}
                
                # ===== STRATEGY SELECTION =====
                if session_count <= max_memory_trades:
                    # FULL VERIFICATION: Load all session trades and use DataCompletenessVerifier
                    return self._verify_session_full(
                        f, dataset, symbol, start_time, end_time,
                        start_ts, end_ts, session_chunks, session_count, total, chunk_size
                    )
                else:
                    # STREAMING VERIFICATION: Process in chunks for large sessions
                    logger.info(f"  [VERIFY] Large session ({session_count:,} trades), using streaming verification")
                    return self._verify_session_streaming(
                        f, dataset, symbol, start_time, end_time,
                        start_ts, end_ts, total, chunk_size
                    )
                
        except Exception as e:
            logger.error(f"  [VERIFY] Error verifying session: {e}")
            traceback.print_exc()
            return None
    
    def _verify_session_full(
        self,
        f: h5py.File,
        dataset: h5py.Dataset,
        symbol: str,
        start_time: Optional[datetime],
        end_time: Optional[datetime],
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
        logger.info(f"  [VERIFY] Full verification mode ({session_count:,} trades)")
        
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
            
            if start_ts == float('-inf'):
                mask = np.ones(len(chunk_data), dtype=bool)
            else:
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
        result['total_trades'] = total
        if start_time:
            result['session_start'] = start_time.isoformat()
        if end_time:
            result['session_end'] = end_time.isoformat()
        result['verification_mode'] = 'full'
        
        # Log results
        if result['is_complete']:
            logger.info(f"  [VERIFY] Session data is COMPLETE ({result['completeness_pct']:.2f}%)")
            logger.info(f"  [VERIFY] {result['unique_trades']:,} unique trades, IDs {result['first_id']:,} to {result['last_id']:,}")
            if result.get('duplicate_count', 0) > 0:
                logger.warning(f"  [VERIFY] {result['duplicate_count']:,} duplicates found")
        else:
            logger.warning(f"  [VERIFY] Session has GAPS: {result['missing_trades']:,} missing ({result['completeness_pct']:.2f}%)")
            logger.warning(f"  [VERIFY] Method 1 (sequential): {result['method1_missing']:,} missing")
            logger.warning(f"  [VERIFY] Method 2 (range): {result['method2_missing']:,} missing")
            if not result.get('methods_agree', True):
                logger.error(f"  [VERIFY] WARNING: Verification methods disagree!")
            if result.get('time_gaps'):
                logger.warning(f"  [VERIFY] {len(result['time_gaps'])} time gaps detected")
                for gap in result['time_gaps'][:3]:
                    logger.warning(f"    Gap: {gap['start']} to {gap['end']} ({gap['gap_seconds']:.1f}s)")
        
        return result
    
    def _verify_session_streaming(
        self,
        f: h5py.File,
        dataset: h5py.Dataset,
        symbol: str,
        start_time: Optional[datetime],
        end_time: Optional[datetime],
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
        logger.info(f"  [VERIFY] Streaming verification with cross-chunk duplicate detection")
        
        time_threshold = self.verifier.get_time_threshold(symbol)
        
        # ===== PHASE 1: Collect all session order_ids and timestamps =====
        all_order_ids = []
        all_timestamps = []
        session_count = 0
        
        for chunk_start in range(0, total, chunk_size):
            chunk_end = min(chunk_start + chunk_size, total)
            
            # Read only order_id and timestamp columns
            chunk_ids = dataset[chunk_start:chunk_end]['order_id']
            chunk_ts = dataset[chunk_start:chunk_end]['timestamp']
            
            # Filter by time range
            if start_ts == float('-inf'):
                mask = np.ones(len(chunk_ts), dtype=bool)
            else:
                mask = (chunk_ts >= start_ts) & (chunk_ts <= end_ts)
            
            if not np.any(mask):
                continue
            
            filtered_ids = chunk_ids[mask]
            filtered_ts = chunk_ts[mask]
            
            all_order_ids.append(filtered_ids)
            all_timestamps.append(filtered_ts)
            session_count += len(filtered_ids)
            
            if chunk_end % (chunk_size * 5) == 0 or chunk_end == total:
                logger.info(f"  [VERIFY] Scanned {chunk_end:,} / {total:,} rows, found {session_count:,} session trades")
        
        if session_count == 0:
            return {
                'is_complete': True,
                'symbol': symbol,
                'total_trades': total,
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
                'verification_mode': 'streaming',
                'error': None
            }
        
        # Concatenate all collected data
        order_ids = np.concatenate(all_order_ids)
        timestamps = np.concatenate(all_timestamps)
        
        # Free intermediate lists
        del all_order_ids
        del all_timestamps
        
        logger.info(f"  [VERIFY] Analyzing {len(order_ids):,} order_ids for duplicates and gaps...")
        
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
                    'start': datetime.fromtimestamp(float(sorted_ts[idx])).isoformat(),
                    'end': datetime.fromtimestamp(float(sorted_ts[idx + 1])).isoformat()
                })
        
        # Limit time_gaps for result
        time_gaps = time_gaps[:10]
        
        result = {
            'is_complete': is_complete,
            'symbol': symbol,
            'total_trades': total,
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
            'verification_mode': 'streaming',
            'error': None
        }
        
        if start_time:
            result['session_start'] = start_time.isoformat()
        if end_time:
            result['session_end'] = end_time.isoformat()
        
        if min_timestamp and max_timestamp:
            result['duration_hours'] = (max_timestamp - min_timestamp) / 3600
        
        # Log results
        if is_complete:
            logger.info(f"  [VERIFY] Session data is COMPLETE ({completeness_pct:.2f}%)")
            logger.info(f"  [VERIFY] {unique_count:,} unique trades, IDs {min_order_id:,} to {max_order_id:,}")
        else:
            logger.warning(f"  [VERIFY] Session has GAPS: {missing_trades:,} missing ({completeness_pct:.2f}%)")
            logger.warning(f"  [VERIFY] Method 1 (sequential): {method1_missing:,} missing")
            logger.warning(f"  [VERIFY] Method 2 (range): {method2_missing:,} missing")
            if duplicate_count > 0:
                logger.warning(f"  [VERIFY] {duplicate_count:,} duplicates detected")
            if not methods_agree:
                logger.error(f"  [VERIFY] WARNING: Verification methods disagree!")
            if time_gaps:
                logger.warning(f"  [VERIFY] {len(time_gaps)} time gaps detected")
                for gap in time_gaps[:3]:
                    logger.warning(f"    Gap: {gap['start']} to {gap['end']} ({gap['gap_seconds']:.1f}s)")
        
        return result
    
    def deduplicate_file(
        self,
        output_file: str,
        symbol: str,
        sort_by_id: bool = True,
        chunk_size: int = 2_000_000
    ) -> dict:
        """
        Remove duplicate trades from HDF5 file and optionally sort by trade ID.
        
        Args:
            output_file: HDF5 file path
            symbol: Trading symbol
            sort_by_id: If True, output is sorted by order_id for backtesting
            chunk_size: Number of trades to process at a time (default 2M)
            
        Returns:
            Dict with deduplication results
        """
        if not Path(output_file).exists():
            return {'error': 'File not found', 'duplicates_removed': 0}
        
        logger.info(f"\n[DEDUP] Starting deduplication for {output_file}")
        
        try:
            with h5py.File(output_file, 'r+') as f:
                if 'trades' not in f:
                    return {'error': 'No trades dataset', 'duplicates_removed': 0}
                
                dataset = f['trades']
                total = dataset.shape[0]
                
                if total == 0:
                    return {'original_count': 0, 'unique_count': 0, 'duplicates_removed': 0}
                
                logger.info(f"  [DEDUP] Total trades: {total:,}")
                
                # Load all order_ids
                all_order_ids = np.empty(total, dtype=np.int64)
                
                for chunk_start in range(0, total, chunk_size):
                    chunk_end = min(chunk_start + chunk_size, total)
                    all_order_ids[chunk_start:chunk_end] = dataset[chunk_start:chunk_end]['order_id']
                
                # Find unique using numpy
                logger.info(f"  [DEDUP] Finding unique trades...")
                unique_ids, unique_indices = np.unique(all_order_ids, return_index=True)
                
                unique_count = len(unique_indices)
                duplicates = total - unique_count
                
                logger.info(f"  [DEDUP] Found {unique_count:,} unique, {duplicates:,} duplicates")
                
                # Determine write order
                if sort_by_id:
                    write_indices = unique_indices  # Already sorted by np.unique
                else:
                    write_indices = np.sort(unique_indices)
                
                del all_order_ids
                del unique_ids
                gc.collect()
                
                # Check if rewrite needed
                if duplicates == 0:
                    # Check if already sorted (check beginning AND end for large files)
                    sample_start = dataset[:min(10000, total)]['order_id']
                    is_sorted_start = np.all(np.diff(sample_start) >= 0)
                    
                    if total > 10000:
                        sample_end = dataset[max(0, total - 10000):]['order_id']
                        is_sorted_end = np.all(np.diff(sample_end) >= 0)
                        # Also check the transition
                        if total > 20000:
                            mid_sample = dataset[total//2 - 5000:total//2 + 5000]['order_id']
                            is_sorted_mid = np.all(np.diff(mid_sample) >= 0)
                            is_sorted = is_sorted_start and is_sorted_mid and is_sorted_end
                        else:
                            is_sorted = is_sorted_start and is_sorted_end
                    else:
                        is_sorted = is_sorted_start
                    
                    if is_sorted or not sort_by_id:
                        logger.info(f"  [DEDUP] No duplicates, file is clean")
                        return {
                            'original_count': total,
                            'unique_count': unique_count,
                            'duplicates_removed': 0,
                            'sorted': is_sorted
                        }
                
                # Write unique trades to new dataset
                logger.info(f"  [DEDUP] Writing {unique_count:,} unique trades...")
                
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
                    
                    # Group nearby indices for efficient reads
                    sorted_chunk_indices = np.sort(indices_chunk)
                    data_dict = {}
                    
                    i = 0
                    while i < len(sorted_chunk_indices):
                        range_start_i = i
                        while i < len(sorted_chunk_indices) - 1 and sorted_chunk_indices[i+1] == sorted_chunk_indices[i] + 1:
                            i += 1
                        
                        start_idx = sorted_chunk_indices[range_start_i]
                        end_idx = sorted_chunk_indices[i] + 1
                        range_data = dataset[start_idx:end_idx]
                        
                        for j, idx in enumerate(range(start_idx, end_idx)):
                            data_dict[idx] = range_data[j]
                        i += 1
                    
                    data_chunk = np.array([data_dict[idx] for idx in indices_chunk], dtype=dataset.dtype)
                    f[temp_name][write_pos:write_pos + len(data_chunk)] = data_chunk
                    write_pos += len(data_chunk)
                
                # Replace old dataset
                logger.info(f"  [DEDUP] Replacing dataset...")
                del f['trades']
                f.move(temp_name, 'trades')
                
                # Update metadata
                f.attrs['trade_count'] = unique_count
                f.attrs['last_dedup'] = datetime.now().isoformat()
                f.attrs['duplicates_removed'] = duplicates
                f.attrs['sorted_by_id'] = sort_by_id
                
                logger.info(f"  [DEDUP] Complete! Removed {duplicates:,} duplicates")
                
                return {
                    'original_count': total,
                    'unique_count': unique_count,
                    'duplicates_removed': duplicates,
                    'sorted': sort_by_id
                }
                
        except Exception as e:
            logger.error(f"  [DEDUP] Error: {e}")
            traceback.print_exc()
            return {'error': str(e), 'duplicates_removed': 0}
    
    async def fill_gaps(
        self,
        output_file: str,
        symbol: str,
        verification_result: dict,
        max_retries: int = 2
    ):
        """
        Fill gaps detected by verification using REST API with full pagination.
        
        Uses fetch_trades_complete() for robust retrieval of all trades in gap windows.
        
        Args:
            output_file: HDF5 file path
            symbol: Trading symbol
            verification_result: Result from verify_completeness()
            max_retries: Max retry attempts per gap
        """
        time_gaps = verification_result.get('time_gaps', [])
        if not time_gaps:
            logger.info(f"  [{symbol}] [FILL] No time gaps to fill")
            return
        
        logger.info(f"  [{symbol}] [FILL] Attempting to fill {len(time_gaps)} gap(s)...")
        total_filled = 0
        
        async with create_http_session(self.proxy_config) as session:
            for i, gap in enumerate(time_gaps):
                try:
                    gap_start = datetime.fromisoformat(gap['start'])
                    gap_end = datetime.fromisoformat(gap['end'])
                    
                    # Add small buffer to ensure we capture edge trades
                    gap_start = gap_start - timedelta(seconds=1)
                    gap_end = gap_end + timedelta(seconds=1)
                    
                    start_ms = int(gap_start.timestamp() * 1000)
                    end_ms = int(gap_end.timestamp() * 1000)
                    
                    gap_duration = gap.get('gap_seconds', (gap_end - gap_start).total_seconds())
                    logger.info(
                        f"  [{symbol}] [FILL] Gap {i+1}/{len(time_gaps)}: "
                        f"{gap_start.strftime('%H:%M:%S')} to {gap_end.strftime('%H:%M:%S')} "
                        f"({gap_duration:.1f}s)"
                    )
                    
                    # Use robust pagination method to fetch ALL trades in gap
                    trades = await self.fetch_trades_complete(session, symbol, start_ms, end_ms)
                    
                    if trades:
                        logger.info(f"  [{symbol}] [FILL] Retrieved {len(trades)} trades for gap {i+1}")
                        self.stats['trades_collected'] += len(trades)
                        
                        # Save gap trades using incremental save
                        self._save_trades_incremental(
                            trades, symbol, gap_start, gap_end, 
                            output_file, window_number=f"gap_{i+1}"
                        )
                        total_filled += len(trades)
                    else:
                        logger.warning(f"  [{symbol}] [FILL] No trades found for gap {i+1}")
                    
                    # Rate limit between gaps
                    await asyncio.sleep(0.2)
                    
                except Exception as e:
                    logger.error(f"  [{symbol}] [FILL] Error filling gap {i+1}: {e}")
                    traceback.print_exc()
        
        self.stats['gaps'].append({'filled': total_filled, 'count': len(time_gaps)})
        logger.info(f"  [{symbol}] [FILL] Gap filling complete. Total trades retrieved: {total_filled:,}")
    
    def _save_trades_incremental(
        self,
        trades: List[Dict],
        symbol: str,
        start_time: datetime,
        end_time: datetime,
        output_file: str,
        window_number: str = "1"
    ):
        """
        Save trades immediately after fetching (for gap filling or windowed collection).
        
        Memory-efficient implementation:
        - Only loads a small overlap region for deduplication (not entire file)
        - Uses HDF5 resizable datasets to append without reloading
        - Handles files with millions of trades without memory issues
        
        Args:
            trades: List of trade dictionaries from API
            symbol: Trading symbol
            start_time: Window start time
            end_time: Window end time
            output_file: HDF5 file path
            window_number: Identifier for logging (e.g., "1", "gap_1")
        """
        if not trades:
            return
        
        # Convert to array
        trade_array = self._convert_trades_to_array(trades)
        # Sort by order_id (trade ID) - preserves true market sequence
        trade_array = np.sort(trade_array, order='order_id')
        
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
                    
                    # Check if dataset is resizable
                    is_resizable = dataset.maxshape[0] is None
                    
                    # Memory-efficient deduplication: only check overlap region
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
                        if not is_resizable:
                            # Migrate to resizable format
                            self._migrate_to_resizable(f, unique_new_trades)
                        else:
                            # Normal append
                            new_total = existing_count + len(unique_new_trades)
                            dataset.resize((new_total,))
                            dataset[existing_count:] = unique_new_trades
                            # Update stats
                            self.stats['trades_saved'] += len(unique_new_trades)
                        
                        if duplicates_removed > 0:
                            logger.info(
                                f"  [{symbol}] [SAVED] Window {window_number}: "
                                f"+{len(unique_new_trades):,} trades, -{duplicates_removed:,} dupes, "
                                f"total: {f['trades'].shape[0]:,}"
                            )
                        else:
                            logger.info(
                                f"  [{symbol}] [SAVED] Window {window_number}: "
                                f"+{len(unique_new_trades):,} trades, total: {f['trades'].shape[0]:,}"
                            )
                    else:
                        logger.info(
                            f"  [{symbol}] [SAVED] Window {window_number}: "
                            f"All {len(trade_array_hdf5):,} trades were duplicates, skipped"
                        )
                else:
                    # Create new resizable dataset
                    f.create_dataset(
                        'trades',
                        data=trade_array_hdf5,
                        compression='gzip',
                        maxshape=(None,),
                        chunks=(min(100000, max(1000, len(trade_array_hdf5))),)
                    )
                    # Update stats
                    self.stats['trades_saved'] += len(trade_array_hdf5)
                    logger.info(
                        f"  [{symbol}] [SAVED] Window {window_number}: "
                        f"Created file with {len(trade_array_hdf5):,} trades"
                    )
                
                # Update metadata
                f.attrs['symbol'] = symbol
                f.attrs['market'] = self.market
                f.attrs['exchange'] = self.exchange
                f.attrs['last_window_start'] = start_time.isoformat()
                f.attrs['last_window_end'] = end_time.isoformat()
                f.attrs['last_update'] = datetime.now().isoformat()
                f.attrs['trade_count'] = f['trades'].shape[0]
                f.attrs['source'] = 'realtime_dual_mode'
                f.attrs['window_count'] = str(window_number)
                
        except Exception as e:
            logger.error(f"[{symbol}] [SAVE] Error saving trades: {e}")
            self.stats['errors'] += 1
            traceback.print_exc()
    
    # =========================================================================
    # Main Collection Method
    # =========================================================================
    
    async def collect(
        self,
        symbol: str,
        duration_seconds: float,
        save_interval_seconds: float = 10.0,
        output_file: Optional[str] = None,
        resume: bool = False,
        verify: bool = False,
        deduplicate: bool = False,
        fill_gaps_enabled: bool = False
    ) -> int:
        """
        Main collection method - uses WebSocket for real-time, with REST backfill on resume.
        
        Args:
            symbol: Trading symbol
            duration_seconds: How long to collect (0 or -1 for infinite/continuous)
            save_interval_seconds: How often to save buffered trades
            output_file: HDF5 output file path (overrides rotation if provided)
            resume: If True, resume from last trade ID and use dual mode to backfill
            verify: If True, verify completeness after collection
            deduplicate: If True, run deduplication after collection
            fill_gaps_enabled: If True, attempt to fill gaps after verification
            
        Returns:
            Total number of trades collected
        """
        # Convert 0 or negative to infinite
        infinite_mode = duration_seconds <= 0
        if infinite_mode:
            duration_seconds = float('inf')
        
        # Determine output file handling
        use_rotation = output_file is None and self.rotation != 'none'
        
        if output_file is not None:
            # Explicit file provided - no rotation
            self.current_output_file = output_file
            self.current_rotation_key = 'manual'
        elif use_rotation:
            # Initialize with current time's rotation
            self.current_rotation_key = self._get_rotation_key()
            self.current_output_file = self._get_output_file_path(symbol, self.current_rotation_key)
        else:
            # No rotation, single file
            data_dir = project_root / 'data'
            data_dir.mkdir(exist_ok=True)
            self.current_output_file = str(data_dir / f'{self.exchange}_{self.market}_trades_{symbol.lower()}_realtime.h5')
            self.current_rotation_key = 'none'
        
        # Check for resume point
        resume_from_id = None
        if resume:
            resume_from_id = self.get_resume_point(self.current_output_file)
            if resume_from_id:
                logger.info(f"  [RESUME] Found existing data, last trade ID: {resume_from_id:,}")
        
        # Determine collection mode:
        # - If resuming with existing data: use DUAL mode (WebSocket + REST backfill)
        # - Otherwise: use WebSocket only
        use_dual_mode = resume and resume_from_id is not None
        mode_name = "DUAL (WebSocket + REST backfill)" if use_dual_mode else "WebSocket"
        
        logger.info(f"\nCollecting {symbol} trades")
        logger.info(f"  Mode: {mode_name}")
        logger.info(f"  Rotation: {self.rotation}")
        logger.info(f"  Output: {self.current_output_file}")
        
        start_time = datetime.now()
        collection_start = start_time
        
        if use_dual_mode:
            # DUAL MODE: WebSocket for live + REST for backfilling gap
            total = await self.collect_dual_mode(
                symbol,
                duration_seconds,
                output_file=self.current_output_file,
                save_interval_seconds=save_interval_seconds,
                resume_from_id=resume_from_id
            )
        else:
            # NORMAL MODE: WebSocket only
            total = await self.collect_websocket(
                symbol,
                duration_seconds,
                output_file=self.current_output_file,
                save_interval_seconds=save_interval_seconds
            )
        
        end_time = datetime.now()
        duration = (end_time - start_time).total_seconds()
        
        # Print collection summary
        logger.info(f"\n{'='*60}")
        logger.info(f"Collection Complete: {symbol}")
        logger.info(f"{'='*60}")
        logger.info(f"  Duration: {duration/3600:.2f} hours")
        logger.info(f"  Trades collected: {self.stats['trades_collected']:,}")
        logger.info(f"  Trades saved: {self.stats['trades_saved']:,}")
        logger.info(f"  Duplicates removed: {self.stats['duplicates_removed']:,}")
        logger.info(f"  Errors: {self.stats['errors']}")
        logger.info(f"  Reconnects: {self.stats['reconnects']}")
        if self.stats['gaps']:
            logger.info(f"  Gaps detected: {len(self.stats['gaps'])}")
        if duration > 0:
            logger.info(f"  Trades/second: {self.stats['trades_collected']/duration:.1f}")
        logger.info(f"  Output: {self.current_output_file}")
        
        # Post-collection deduplication
        if deduplicate:
            logger.info(f"\n[POST] Running deduplication...")
            dedup_result = self.deduplicate_file(self.current_output_file, symbol)
            if dedup_result.get('duplicates_removed', 0) > 0:
                logger.info(f"  [POST] Removed {dedup_result['duplicates_removed']:,} duplicates")
        
        # Post-collection verification
        if verify:
            logger.info(f"\n[POST] Verifying data completeness...")
            verification_result = self.verify_completeness(
                self.current_output_file, symbol,
                start_time=collection_start,
                end_time=end_time
            )
            
            # Fill gaps if enabled and gaps found
            if fill_gaps_enabled and verification_result and not verification_result.get('is_complete', True):
                await self.fill_gaps(self.current_output_file, symbol, verification_result)
                
                # Re-run deduplication after gap filling
                if deduplicate:
                    logger.info(f"\n[POST] Re-running deduplication after gap filling...")
                    self.deduplicate_file(self.current_output_file, symbol)
                
                # Re-verify
                logger.info(f"\n[POST] Re-verifying after gap filling...")
                self.verify_completeness(self.current_output_file, symbol, start_time=collection_start, end_time=end_time)
        
        return total
    
    def stop(self):
        """Stop collection"""
        self.running = False


# =============================================================================
# Graceful Shutdown
# =============================================================================

shutdown_requested = False
current_collector: Optional[BinanceRealtimeTradeCollector] = None


def signal_handler(signum, frame):
    """Handle shutdown signals"""
    global shutdown_requested, current_collector
    if not shutdown_requested:
        shutdown_requested = True
        logger.info("\nShutdown requested. Saving data and closing...")
        if current_collector:
            current_collector.stop()


def load_config(config_path: str) -> dict:
    """Load configuration from JSON file"""
    with open(config_path, 'r') as f:
        return json.load(f)


async def collect_single_symbol(
    task: dict, 
    task_id: int, 
    total_tasks: int, 
    shutdown_event: asyncio.Event,
    global_rotation: str = 'daily',
    resume: bool = False,
    verify: bool = False,
    deduplicate: bool = False,
    fill_gaps: bool = False,
    proxy_config: Optional[dict] = None
):
    """
    Collect trades for a single symbol (used for parallel collection).
    
    Args:
        task: Task configuration dictionary
        task_id: Task number for logging
        total_tasks: Total number of tasks
        shutdown_event: Event to signal shutdown
        global_rotation: Default rotation from config
        resume: Resume from existing file
        verify: Verify completeness after collection
        deduplicate: Run deduplication after collection
        fill_gaps: Fill gaps after verification
        proxy_config: Proxy configuration dict
    """
    symbol = task.get('symbol')
    market = task.get('market', 'futures')
    save_interval_seconds = task.get('save_interval_seconds', 10.0)
    output_file = task.get('output_file')
    continuous = task.get('continuous', False)
    rotation = task.get('rotation', global_rotation)
    exchange = task.get('exchange', 'binance')
    
    # Task-level overrides for flags
    task_resume = task.get('resume', resume)
    task_verify = task.get('verify', verify)
    task_deduplicate = task.get('deduplicate', deduplicate)
    task_fill_gaps = task.get('fill_gaps', fill_gaps)
    
    # Determine duration (0 = infinite/continuous)
    if continuous:
        duration_seconds = 0
    elif 'hours' in task:
        duration_seconds = task['hours'] * 3600
    elif 'minutes' in task:
        duration_seconds = task['minutes'] * 60
    elif 'seconds' in task:
        duration_seconds = task['seconds']
    else:
        duration_seconds = 0  # Default to continuous if no duration specified
    
    mode_str = "CONTINUOUS" if duration_seconds <= 0 else f"{duration_seconds/3600:.1f}h"
    task_prefix = f"[{task_id}/{total_tasks}]"
    logger.info(f"{task_prefix} [{symbol}] Starting ({market}, WebSocket, {mode_str}, rotation={rotation})")
    
    collector = BinanceRealtimeTradeCollector(
        market=market,
        rotation=rotation,
        exchange=exchange,
        proxy_config=proxy_config
    )
    
    # Monitor shutdown event
    async def check_shutdown():
        while not shutdown_event.is_set():
            await asyncio.sleep(0.5)
        collector.stop()
    
    shutdown_task = asyncio.create_task(check_shutdown())
    
    try:
        # Convert 0 to infinite
        if duration_seconds <= 0:
            duration_seconds = float('inf')
        
        await collector.collect(
            symbol,
            duration_seconds,
            save_interval_seconds=save_interval_seconds,
            output_file=output_file,
            resume=task_resume,
            verify=task_verify,
            deduplicate=task_deduplicate,
            fill_gaps_enabled=task_fill_gaps
        )
    except Exception as e:
        logger.error(f"{task_prefix} [{symbol}] Error: {e}")
        traceback.print_exc()
    finally:
        shutdown_task.cancel()
        try:
            await shutdown_task
        except asyncio.CancelledError:
            pass
    
    logger.info(f"{task_prefix} [{symbol}] Collection finished")


async def process_tasks_parallel(
    tasks: List[dict],
    global_rotation: str = 'daily',
    resume: bool = False,
    verify: bool = False,
    deduplicate: bool = False,
    fill_gaps: bool = False,
    proxy_config: Optional[dict] = None
):
    """Process collection tasks in parallel (all symbols simultaneously)"""
    shutdown_event = asyncio.Event()
    
    def signal_handler_parallel(signum, frame):
        logger.warning(f"\n[SHUTDOWN] Signal received, stopping all collectors...")
        shutdown_event.set()
    
    signal.signal(signal.SIGINT, signal_handler_parallel)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal_handler_parallel)
    
    logger.info(f"\n{'='*60}")
    logger.info(f"PARALLEL TRADE COLLECTION: {len(tasks)} symbols")
    logger.info(f"Rotation: {global_rotation}")
    if proxy_config and proxy_config.get('enabled'):
        logger.info(f"Proxy: ENABLED")
    logger.info(f"{'='*60}")
    for i, task in enumerate(tasks, 1):
        logger.info(f"  {i}. {task.get('symbol')} ({task.get('market', 'futures')})")
    logger.info(f"{'='*60}\n")
    
    # Create tasks for all symbols
    collection_tasks = [
        collect_single_symbol(
            task, i, len(tasks), shutdown_event, global_rotation,
            resume, verify, deduplicate, fill_gaps, proxy_config
        )
        for i, task in enumerate(tasks, 1)
    ]
    
    # Run all collectors in parallel
    await asyncio.gather(*collection_tasks, return_exceptions=True)
    
    logger.info("\n" + "="*60)
    logger.info("ALL TRADE COLLECTIONS FINISHED")
    logger.info("="*60)


async def process_tasks(
    tasks: List[dict],
    resume: bool = False,
    verify: bool = False,
    deduplicate: bool = False,
    fill_gaps: bool = False,
    global_rotation: str = 'daily',
    proxy_config: Optional[dict] = None
):
    """Process multiple collection tasks sequentially"""
    global current_collector, shutdown_requested
    
    for i, task in enumerate(tasks, 1):
        if shutdown_requested:
            break
        
        symbol = task.get('symbol')
        market = task.get('market', 'futures')
        save_interval_seconds = task.get('save_interval_seconds', 10.0)
        output_file = task.get('output_file')
        continuous = task.get('continuous', False)
        rotation = task.get('rotation', global_rotation)
        exchange = task.get('exchange', 'binance')
        
        # Task-level overrides for flags
        task_resume = task.get('resume', resume)
        task_verify = task.get('verify', verify)
        task_deduplicate = task.get('deduplicate', deduplicate)
        task_fill_gaps = task.get('fill_gaps', fill_gaps)
        
        # Determine duration (0 = infinite/continuous)
        if continuous:
            duration_seconds = 0
        elif 'hours' in task:
            duration_seconds = task['hours'] * 3600
        elif 'minutes' in task:
            duration_seconds = task['minutes'] * 60
        elif 'seconds' in task:
            duration_seconds = task['seconds']
        else:
            duration_seconds = 0  # Default to continuous if no duration specified
        
        # Convert 0 to infinite
        if duration_seconds <= 0:
            duration_seconds = float('inf')
        
        mode_str = "CONTINUOUS" if duration_seconds == float('inf') else f"{duration_seconds/3600:.1f}h"
        logger.info(f"\n{'='*60}")
        logger.info(f"Task {i}/{len(tasks)}: {symbol} ({market}, WebSocket, {mode_str})")
        logger.info(f"Rotation: {rotation}")
        if proxy_config and proxy_config.get('enabled'):
            logger.info(f"Proxy: ENABLED")
        logger.info(f"{'='*60}")
        
        collector = BinanceRealtimeTradeCollector(
            market=market,
            rotation=rotation,
            exchange=exchange,
            proxy_config=proxy_config
        )
        current_collector = collector
        
        try:
            await collector.collect(
                symbol,
                duration_seconds,
                save_interval_seconds=save_interval_seconds,
                output_file=output_file,
                resume=task_resume,
                verify=task_verify,
                deduplicate=task_deduplicate,
                fill_gaps_enabled=task_fill_gaps
            )
        except Exception as e:
            logger.error(f"Error in task {i}: {e}")
            traceback.print_exc()


async def main():
    parser = argparse.ArgumentParser(
        description='Collect real-time trade data from Binance via WebSocket',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Basic collection for 24 hours (all data integrity features ON by default)
  python %(prog)s --symbol BTCUSDT --hours 24

  # Continuous collection (runs until Ctrl+C)
  python %(prog)s --symbol BTCUSDT --continuous

  # Start fresh, ignoring existing data
  python %(prog)s --symbol BTCUSDT --hours 24 --no-resume

  # Fast mode: skip all post-processing (no verification/dedup/gap-fill)
  python %(prog)s --symbol BTCUSDT --hours 24 --no-verify --no-deduplicate --no-fill-gaps

  # Custom save interval (batch saves every 5 seconds)
  python %(prog)s --symbol BTCUSDT --hours 24 --save-interval 5

  # Spot market (FDUSD pairs for zero maker fee)
  python %(prog)s --symbol BTCFDUSD --market spot --hours 24

  # Using config file (sequential - one symbol at a time)
  python %(prog)s --config config/collect_trades_config.json

  # Using config file (PARALLEL - all symbols simultaneously)
  python %(prog)s --config config/collect_trades_config.json --parallel

Defaults (production-ready):
  --resume         ON   Resume from last trade, auto-backfill gaps via REST
  --verify         ON   Verify data completeness after collection
  --deduplicate    ON   Remove duplicate trades after collection
  --fill-gaps      ON   Fill any gaps found during verification

  Use --no-resume, --no-verify, --no-deduplicate, --no-fill-gaps to disable.
        """
    )
    
    parser.add_argument('--config', type=str, help='JSON config file')
    parser.add_argument('--symbol', type=str, help='Trading symbol (e.g., BTCUSDT)')
    parser.add_argument('--market', type=str, default='futures',
                       choices=['futures', 'spot'], help='Market type')
    parser.add_argument('--continuous', action='store_true',
                       help='Run continuously until stopped (Ctrl+C)')
    parser.add_argument('--hours', type=float, help='Collection duration in hours')
    parser.add_argument('--minutes', type=float, help='Collection duration in minutes')
    parser.add_argument('--save-interval', type=float, default=10.0,
                       help='Save interval in seconds (default: 10)')
    parser.add_argument('--output', type=str, help='Output HDF5 file path')
    parser.add_argument('--parallel', action='store_true',
                       help='Collect all symbols in parallel (for config file)')
    parser.add_argument('--rotation', type=str, default='daily',
                       choices=['none', 'daily', 'weekly', 'monthly', 'yearly'],
                       help='File rotation period (default: daily)')
    
    # Data integrity flags - enabled by default for production use
    parser.add_argument('--resume', action='store_true', default=True,
                       help='Resume from last trade ID (default: True). Use --no-resume to disable.')
    parser.add_argument('--no-resume', action='store_false', dest='resume',
                       help='Start fresh, ignoring existing data')
    parser.add_argument('--verify', action='store_true', default=True,
                       help='Verify data completeness after collection (default: True). Use --no-verify to disable.')
    parser.add_argument('--no-verify', action='store_false', dest='verify',
                       help='Skip verification after collection')
    parser.add_argument('--deduplicate', action='store_true', default=True,
                       help='Run deduplication after collection (default: True). Use --no-deduplicate to disable.')
    parser.add_argument('--no-deduplicate', action='store_false', dest='deduplicate',
                       help='Skip deduplication after collection')
    parser.add_argument('--fill-gaps', action='store_true', default=True,
                       help='Fill gaps after verification (default: True). Use --no-fill-gaps to disable.')
    parser.add_argument('--no-fill-gaps', action='store_false', dest='fill_gaps',
                       help='Skip gap filling after verification')
    
    # Proxy arguments
    parser.add_argument('--proxy-enabled', action='store_true',
                       help='Enable proxy for connections')
    parser.add_argument('--http-proxy', type=str, default='',
                       help='HTTP/HTTPS proxy URL (e.g., http://user:pass@host:port)')
    parser.add_argument('--socks-proxy', type=str, default='',
                       help='SOCKS5 proxy URL for WebSocket (e.g., socks5://user:pass@host:port)')
    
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
    
    # Set up signal handlers
    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal_handler)
    
    if args.config:
        config_path = Path(args.config)
        if not config_path.exists():
            config_path = project_root / 'config' / args.config
        
        if not config_path.exists():
            logger.error(f"Config file not found: {args.config}")
            return
        
        config = load_config(str(config_path))
        tasks = config.get('tasks', [])
        
        if not tasks:
            logger.error("No tasks in config file")
            return
        
        # Global flags from config or command line
        global_resume = config.get('resume', args.resume)
        global_verify = config.get('verify', args.verify)
        global_deduplicate = config.get('deduplicate', args.deduplicate)
        global_fill_gaps = config.get('fill_gaps', args.fill_gaps)
        global_rotation = config.get('rotation', args.rotation)
        
        # Parse proxy config from config file, CLI args override
        proxy_config = parse_proxy_config(config)
        if args.proxy_enabled:
            proxy_config = cli_proxy_config
        
        # Check for parallel mode (command line flag or config setting)
        parallel_mode = args.parallel or config.get('parallel', False)
        
        if parallel_mode:
            await process_tasks_parallel(
                tasks,
                global_rotation=global_rotation,
                resume=global_resume,
                verify=global_verify,
                deduplicate=global_deduplicate,
                fill_gaps=global_fill_gaps,
                proxy_config=proxy_config
            )
        else:
            await process_tasks(
                tasks,
                resume=global_resume,
                verify=global_verify,
                deduplicate=global_deduplicate,
                fill_gaps=global_fill_gaps,
                global_rotation=global_rotation,
                proxy_config=proxy_config
            )
        
    elif args.symbol:
        if not args.hours and not args.minutes and not args.continuous:
            logger.error("Must specify --hours, --minutes, or --continuous")
            return
        
        task = {
            'symbol': args.symbol,
            'market': args.market,
            'method': 'websocket',  # Always WebSocket, dual mode auto-enabled on resume
            'save_interval_seconds': args.save_interval,
            'output_file': args.output,
            'continuous': args.continuous,
            'rotation': args.rotation
        }
        
        if args.continuous:
            pass  # No duration needed
        elif args.hours:
            task['hours'] = args.hours
        else:
            task['minutes'] = args.minutes
        
        await process_tasks(
            [task],
            resume=args.resume,
            verify=args.verify,
            deduplicate=args.deduplicate,
            fill_gaps=args.fill_gaps,
            global_rotation=args.rotation,
            proxy_config=cli_proxy_config
        )
        
    else:
        parser.print_help()


if __name__ == '__main__':
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    asyncio.run(main())
