"""
Collect Real-time Order Book Data from Binance

This script collects order book data using either REST API or WebSocket.
Choose the method based on your needs:

Methods:
- REST: Polls order book at regular intervals (default)
  - Pros: Simple, predictable data size, stable
  - Cons: Limited by polling interval, may miss rapid changes
  
- WebSocket: Receives real-time order book updates
  - Pros: Tick-level data, no missed updates, lower latency
  - Cons: Higher data volume, needs state management

Usage:
    # REST mode (default) - good for long collection periods
    python scripts/collect_realtime_orderbook.py --symbol BTCUSDT --hours 24 --interval 500
    
    # WebSocket mode - maximum detail for HFT research
    python scripts/collect_realtime_orderbook.py --symbol BTCUSDT --hours 1 --method websocket
    
    # WebSocket with controlled save intervals (saves snapshots at regular intervals)
    python scripts/collect_realtime_orderbook.py --symbol BTCUSDT --hours 24 --method websocket --snapshot-interval 100
    
    # Using config file
    python scripts/collect_realtime_orderbook.py --config config/collect_orderbook_config.json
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
from datetime import datetime, timezone
from typing import List, Dict, Optional, Callable, Tuple
from dataclasses import dataclass, field

from src.utils.log_cleanup import cleanup_all_log_dirs

# Configure logging with file output
project_root = Path(__file__).parent.parent
log_dir = project_root / 'logs' / 'realtime_orderbook'
log_dir.mkdir(parents=True, exist_ok=True)

log_filename = f"realtime_orderbook_{datetime.now().strftime('%Y%m%d_%H')}.log"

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
    
    Environment variables (fallback):
    - HTTP_PROXY or http_proxy
    - HTTPS_PROXY or https_proxy
    - SOCKS_PROXY or socks_proxy
    
    Returns:
        dict with enabled, http_proxy, https_proxy, socks_proxy keys
    """
    proxy_config = config.get('proxy', {})
    
    # Check if proxy is enabled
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
    
    Args:
        proxy_config: Dict with enabled, http_proxy, https_proxy, socks_proxy
        
    Returns:
        aiohttp.ClientSession configured with proxy if enabled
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
    
    Args:
        ws_url: WebSocket URL to connect to
        proxy_config: Dict with enabled, socks_proxy, http_proxy
        **kwargs: Additional arguments for websockets.connect
        
    Returns:
        WebSocket connection (context manager)
    """
    if proxy_config.get('enabled'):
        # Prefer SOCKS proxy for WebSocket, fall back to HTTP proxy
        proxy_url = proxy_config.get('socks_proxy') or proxy_config.get('http_proxy')
        
        if proxy_url:
            # Log proxy usage (hide credentials)
            display_url = proxy_url.split('@')[-1] if '@' in proxy_url else proxy_url
            logger.info(f"Using WebSocket proxy: {display_url}")
            
            proxy = Proxy.from_url(proxy_url)
            return proxy_connect(ws_url, proxy=proxy, **kwargs)
    
    # No proxy - use regular connection
    return websockets.connect(ws_url, **kwargs)


@dataclass
class OrderBookState:
    """Maintains local order book state for WebSocket updates"""
    symbol: str
    bids: Dict[float, float] = field(default_factory=dict)  # price -> quantity
    asks: Dict[float, float] = field(default_factory=dict)  # price -> quantity
    last_update_id: int = 0
    timestamp: float = 0.0
    
    def update(self, data: Dict):
        """Update order book with WebSocket data"""
        self.timestamp = time.time()
        
        # Update bids
        for price_str, qty_str in data.get('b', []):
            price = float(price_str)
            qty = float(qty_str)
            if qty == 0:
                self.bids.pop(price, None)
            else:
                self.bids[price] = qty
        
        # Update asks
        for price_str, qty_str in data.get('a', []):
            price = float(price_str)
            qty = float(qty_str)
            if qty == 0:
                self.asks.pop(price, None)
            else:
                self.asks[price] = qty
        
        if 'u' in data:
            self.last_update_id = data['u']
    
    def get_snapshot(self, depth: int = 20) -> Dict:
        """Get current state as snapshot"""
        # Sort bids descending, asks ascending
        sorted_bids = sorted(self.bids.items(), key=lambda x: -x[0])[:depth]
        sorted_asks = sorted(self.asks.items(), key=lambda x: x[0])[:depth]
        
        return {
            'timestamp': self.timestamp,
            'symbol': self.symbol,
            'lastUpdateId': self.last_update_id,
            'bids': [[str(p), str(q)] for p, q in sorted_bids],
            'asks': [[str(p), str(q)] for p, q in sorted_asks]
        }
    
    def clear(self):
        """Clear order book state"""
        self.bids.clear()
        self.asks.clear()
        self.last_update_id = 0


class BinanceRealtimeOrderBookCollector:
    """Collect real-time order book data using WebSocket (with REST for initialization)"""
    
    def __init__(
        self,
        market: str = 'futures',
        depth: int = 20,
        method: str = 'websocket',
        validate_data: bool = True,
        rotation: str = 'daily',
        exchange: str = 'binance',
        proxy_config: Optional[dict] = None
    ):
        """
        Initialize order book collector.
        
        Args:
            market: 'futures' or 'spot'
            depth: Number of price levels to collect
            method: 'rest' or 'websocket' (default: websocket)
            validate_data: Whether to validate snapshots (default True)
            rotation: File rotation period - 'none', 'daily', 'weekly', 'monthly', 'yearly' (default: daily)
            exchange: Exchange name (default: binance)
            proxy_config: Proxy configuration dict with enabled, http_proxy, socks_proxy keys
        """
        self.market = market
        self.depth = depth
        self.method = method
        self.validate_data = validate_data
        self.rotation = rotation
        self.exchange = exchange
        self.proxy_config = proxy_config or {'enabled': False, 'http_proxy': '', 'https_proxy': '', 'socks_proxy': ''}
        
        # Track current output file for rotation
        self.current_output_file: Optional[str] = None
        self.current_rotation_key: Optional[str] = None
        
        # REST API endpoints
        if market == 'futures':
            self.rest_base_url = 'https://fapi.binance.com'
            self.rest_depth_endpoint = '/fapi/v1/depth'
            self.ws_base_url = 'wss://fstream.binance.com/ws'
        else:  # spot
            self.rest_base_url = 'https://api.binance.com'
            self.rest_depth_endpoint = '/api/v3/depth'
            self.ws_base_url = 'wss://stream.binance.com:9443/ws'
        
        # State
        self.running = False
        self.order_book_state: Optional[OrderBookState] = None
        
        # Statistics
        self.stats = {
            'snapshots_collected': 0,
            'updates_received': 0,
            'errors': 0,
            'reconnects': 0,
            'gaps': [],  # List of (start_ts, end_ts, gap_seconds) tuples
            'validation': {
                'total_validated': 0,
                'valid': 0,
                'invalid': 0,
                'issues': []  # List of validation issues
            }
        }
        
        # Gap tracking
        self.last_recorded_timestamp: Optional[float] = None
        self.expected_interval_ms: int = 100  # Default for WebSocket partial depth
    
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
            # ISO week number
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
        
        Structure: data/orderbook/{rotation}/{exchange}/{market}/{year}/{exchange}_{market}_{symbol}_{rotation_key}.h5
        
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
            method_suffix = 'ws' if self.method == 'websocket' else 'rest'
            return str(data_dir / f'{self.exchange}_{self.market}_orderbook_{symbol_lower}_{method_suffix}.h5')
        
        # Extract year from rotation key
        year = rotation_key[:4]
        
        # Build directory path: data/orderbook/{rotation}/{exchange}/{market}/{year}/
        data_dir = project_root / 'data' / 'orderbook' / self.rotation / self.exchange / self.market / year
        data_dir.mkdir(parents=True, exist_ok=True)
        
        # Filename: {exchange}_{market}_{symbol}_{rotation_key}.h5
        filename = f'{self.exchange}_{self.market}_{symbol_lower}_{rotation_key}.h5'
        
        return str(data_dir / filename)
    
    def _check_rotation_needed(self, timestamp: Optional[float] = None) -> Tuple[bool, str, Optional[str]]:
        """
        Check if file rotation is needed based on timestamp.
        
        Args:
            timestamp: Unix timestamp to check
            
        Returns:
            Tuple of (rotation_needed, new_rotation_key, new_file_path or None)
        """
        new_key = self._get_rotation_key(timestamp)
        
        if self.current_rotation_key is None or new_key != self.current_rotation_key:
            return True, new_key, None  # File path will be determined later with symbol
        
        return False, self.current_rotation_key, self.current_output_file
    
    # =========================================================================
    # Gap Detection Methods
    # =========================================================================
    
    def get_last_timestamp_from_file(self, output_file: str, symbol: str) -> Optional[float]:
        """Get the last recorded timestamp from existing HDF5 file"""
        try:
            if not Path(output_file).exists():
                return None
            
            with h5py.File(output_file, 'r') as f:
                group_name = f'{self.market}_{symbol.lower()}'
                if group_name not in f:
                    return None
                
                group = f[group_name]
                if group['timestamp'].shape[0] == 0:
                    return None
                
                return float(group['timestamp'][-1])
        except Exception as e:
            logger.warning(f"Could not read last timestamp from file: {e}")
            return None
    
    def check_and_log_gap(self, current_timestamp: float, expected_interval_ms: int, symbol: str = "") -> Optional[tuple]:
        """
        Check if there's a gap since the last recorded timestamp.
        
        Args:
            current_timestamp: Current snapshot timestamp (in seconds)
            expected_interval_ms: Expected interval between snapshots
            symbol: Trading symbol for logging
            
        Returns:
            Tuple of (gap_start, gap_end, gap_seconds) if gap detected, None otherwise
        """
        if self.last_recorded_timestamp is None:
            self.last_recorded_timestamp = current_timestamp
            return None
        
        # Calculate expected interval with some tolerance (3x expected)
        expected_interval_sec = expected_interval_ms / 1000.0
        tolerance_factor = 3.0
        max_expected_gap = expected_interval_sec * tolerance_factor
        
        actual_gap = current_timestamp - self.last_recorded_timestamp
        
        if actual_gap > max_expected_gap:
            # Gap detected!
            gap_info = (
                self.last_recorded_timestamp,
                current_timestamp,
                actual_gap
            )
            self.stats['gaps'].append(gap_info)
            # Keep only recent gaps to prevent memory growth in long-running sessions
            if len(self.stats['gaps']) > 1000:
                self.stats['gaps'] = self.stats['gaps'][-500:]

            gap_start_str = datetime.fromtimestamp(self.last_recorded_timestamp).strftime('%Y-%m-%d %H:%M:%S')
            gap_end_str = datetime.fromtimestamp(current_timestamp).strftime('%Y-%m-%d %H:%M:%S')
            
            symbol_prefix = f"[{symbol}] " if symbol else ""
            logger.warning(
                f"{symbol_prefix}GAP DETECTED: {actual_gap:.2f}s of data missing "
                f"({gap_start_str} to {gap_end_str})"
            )
            
            self.last_recorded_timestamp = current_timestamp
            return gap_info
        
        self.last_recorded_timestamp = current_timestamp
        return None
    
    def save_gap_log(self, output_file: str, symbol: str):
        """Save gap information to a separate log file"""
        if not self.stats['gaps']:
            return
        
        gap_log_file = Path(output_file).with_suffix('.gaps.json')
        
        # Load existing gaps if file exists
        existing_gaps = []
        if gap_log_file.exists():
            try:
                with open(gap_log_file, 'r') as f:
                    existing_data = json.load(f)
                    existing_gaps = existing_data.get('gaps', [])
            except Exception as e:
                logger.warning(f"Could not read existing gap log: {e}")
        
        # Append new gaps
        new_gaps = [
            {
                'start_timestamp': start,
                'end_timestamp': end,
                'start_datetime': datetime.fromtimestamp(start).isoformat(),
                'end_datetime': datetime.fromtimestamp(end).isoformat(),
                'gap_seconds': gap_sec,
                'detected_at': datetime.now().isoformat()
            }
            for start, end, gap_sec in self.stats['gaps']
        ]
        
        all_gaps = existing_gaps + new_gaps
        
        # Calculate total gap time
        total_gap_seconds = sum(g['gap_seconds'] for g in all_gaps)
        
        gap_data = {
            'symbol': symbol,
            'market': self.market,
            'total_gaps': len(all_gaps),
            'total_gap_seconds': total_gap_seconds,
            'total_gap_minutes': total_gap_seconds / 60,
            'last_updated': datetime.now().isoformat(),
            'gaps': all_gaps
        }
        
        try:
            with open(gap_log_file, 'w') as f:
                json.dump(gap_data, f, indent=2)
            logger.info(f"[{symbol}] Gap log saved to: {gap_log_file}")
        except Exception as e:
            logger.error(f"[{symbol}] Could not save gap log: {e}")
    
    # =========================================================================
    # Data Validation Methods
    # =========================================================================
    
    def validate_snapshot(self, snapshot: Dict, log_issues: bool = True) -> Tuple[bool, List[str]]:
        """
        Validate an orderbook snapshot for data integrity.
        
        Checks:
        1. Has required fields (bids, asks, timestamp)
        2. Bids are sorted descending by price
        3. Asks are sorted ascending by price
        4. Best bid < best ask (no crossed book)
        5. All prices and quantities are positive
        6. No duplicate price levels
        
        Args:
            snapshot: Orderbook snapshot dictionary
            log_issues: Whether to log validation issues
            
        Returns:
            Tuple of (is_valid, list of issues)
        """
        issues = []
        timestamp = snapshot.get('timestamp', 0)
        
        # Check required fields
        bids = snapshot.get('bids', [])
        asks = snapshot.get('asks', [])
        
        if not bids and not asks:
            issues.append("Empty orderbook (no bids or asks)")
            return False, issues
        
        # Parse prices and quantities
        bid_prices = []
        ask_prices = []
        
        for i, (price, qty) in enumerate(bids):
            try:
                p = float(price)
                q = float(qty)
                if p <= 0:
                    issues.append(f"Bid level {i}: non-positive price {p}")
                if q < 0:
                    issues.append(f"Bid level {i}: negative quantity {q}")
                bid_prices.append(p)
            except (ValueError, TypeError) as e:
                issues.append(f"Bid level {i}: invalid data - {e}")
        
        for i, (price, qty) in enumerate(asks):
            try:
                p = float(price)
                q = float(qty)
                if p <= 0:
                    issues.append(f"Ask level {i}: non-positive price {p}")
                if q < 0:
                    issues.append(f"Ask level {i}: negative quantity {q}")
                ask_prices.append(p)
            except (ValueError, TypeError) as e:
                issues.append(f"Ask level {i}: invalid data - {e}")
        
        # Check bid sorting (should be descending)
        if len(bid_prices) >= 2:
            for i in range(len(bid_prices) - 1):
                if bid_prices[i] < bid_prices[i + 1]:
                    issues.append(f"Bids not sorted descending at level {i}: {bid_prices[i]} < {bid_prices[i+1]}")
                    break
        
        # Check ask sorting (should be ascending)
        if len(ask_prices) >= 2:
            for i in range(len(ask_prices) - 1):
                if ask_prices[i] > ask_prices[i + 1]:
                    issues.append(f"Asks not sorted ascending at level {i}: {ask_prices[i]} > {ask_prices[i+1]}")
                    break
        
        # Check for crossed book (best bid >= best ask)
        if bid_prices and ask_prices:
            best_bid = bid_prices[0]
            best_ask = ask_prices[0]
            if best_bid >= best_ask:
                issues.append(f"Crossed book: best_bid ({best_bid}) >= best_ask ({best_ask})")
        
        # Check for duplicate price levels
        if len(bid_prices) != len(set(bid_prices)):
            issues.append("Duplicate bid price levels detected")
        if len(ask_prices) != len(set(ask_prices)):
            issues.append("Duplicate ask price levels detected")
        
        # Update stats
        self.stats['validation']['total_validated'] += 1
        is_valid = len(issues) == 0
        
        if is_valid:
            self.stats['validation']['valid'] += 1
        else:
            self.stats['validation']['invalid'] += 1
            # Store first few issues for reporting
            if len(self.stats['validation']['issues']) < 100:
                self.stats['validation']['issues'].append({
                    'timestamp': timestamp,
                    'datetime': datetime.fromtimestamp(timestamp).isoformat() if timestamp else None,
                    'issues': issues[:3]  # Store first 3 issues per snapshot
                })
            
            if log_issues:
                ts_str = datetime.fromtimestamp(timestamp).strftime('%H:%M:%S') if timestamp else 'unknown'
                logger.warning(f"Invalid snapshot at {ts_str}: {issues[0]}")
        
        return is_valid, issues
    
    def validate_and_filter_snapshots(self, snapshots: List[Dict]) -> List[Dict]:
        """
        Validate a batch of snapshots and return only valid ones.
        
        Args:
            snapshots: List of orderbook snapshots
            
        Returns:
            List of valid snapshots
        """
        valid_snapshots = []
        for snapshot in snapshots:
            is_valid, _ = self.validate_snapshot(snapshot, log_issues=False)
            if is_valid:
                valid_snapshots.append(snapshot)
        
        invalid_count = len(snapshots) - len(valid_snapshots)
        if invalid_count > 0:
            logger.warning(f"Filtered out {invalid_count} invalid snapshots from batch of {len(snapshots)}")
        
        return valid_snapshots
    
    # =========================================================================
    # REST API Methods
    # =========================================================================
    
    async def fetch_rest_snapshot(
        self,
        session: aiohttp.ClientSession,
        symbol: str
    ) -> Optional[Dict]:
        """Fetch order book snapshot via REST API"""
        url = f"{self.rest_base_url}{self.rest_depth_endpoint}"
        
        # Map depth to valid Binance limits
        # Futures: [5, 10, 20, 50, 100, 500, 1000]
        # Spot: [5, 10, 20, 50, 100, 500, 1000, 5000]
        valid_limits = [5, 10, 20, 50, 100, 500, 1000]
        if self.market == 'spot':
            valid_limits.append(5000)
        
        # Find the smallest valid limit >= requested depth
        api_limit = self.depth
        for limit in valid_limits:
            if limit >= self.depth:
                api_limit = limit
                break
        else:
            api_limit = valid_limits[-1]  # Use max if depth exceeds all
        
        params = {'symbol': symbol, 'limit': api_limit}
        
        for attempt in range(3):
            try:
                async with session.get(url, params=params, timeout=10) as response:
                    if response.status == 429:  # Rate limited
                        wait_time = 2 ** attempt
                        logger.warning(f"[{symbol}] Rate limited, waiting {wait_time}s...")
                        await asyncio.sleep(wait_time)
                        continue
                    
                    if response.status != 200:
                        logger.error(f"[{symbol}] REST API error: {response.status}")
                        return None
                    
                    data = await response.json()
                    data['timestamp'] = time.time()
                    data['symbol'] = symbol
                    return data
                    
            except asyncio.TimeoutError:
                logger.warning(f"[{symbol}] REST timeout on attempt {attempt + 1}")
                await asyncio.sleep(1)
            except Exception as e:
                logger.error(f"[{symbol}] REST error: {e}")
                self.stats['errors'] += 1
                await asyncio.sleep(1)
        
        return None
    
    async def collect_rest(
        self,
        symbol: str,
        duration_seconds: float,
        interval_ms: int = 500,
        on_snapshot: Optional[Callable] = None
    ) -> List[Dict]:
        """
        Collect order book snapshots using REST API polling.
        
        Args:
            symbol: Trading symbol
            duration_seconds: Collection duration in seconds
            interval_ms: Polling interval in milliseconds
            on_snapshot: Optional callback for each snapshot
            
        Returns:
            List of collected snapshots
        """
        interval_sec = interval_ms / 1000.0
        infinite_mode = duration_seconds == float('inf')
        end_time = float('inf') if infinite_mode else time.time() + duration_seconds
        snapshots = []
        
        logger.info(f"[{symbol}] Starting REST collection")
        if infinite_mode:
            logger.info(f"[{symbol}]   Interval: {interval_ms}ms, Duration: CONTINUOUS (Ctrl+C to stop)")
        else:
            logger.info(f"[{symbol}]   Interval: {interval_ms}ms, Duration: {duration_seconds/3600:.2f}h")
        
        self.running = True
        
        async with create_http_session(self.proxy_config) as session:
            while self.running and time.time() < end_time:
                loop_start = time.time()
                
                snapshot = await self.fetch_rest_snapshot(session, symbol)
                
                if snapshot:
                    # Don't accumulate in memory — on_snapshot handles saving to disk
                    self.stats['snapshots_collected'] += 1

                    if on_snapshot:
                        on_snapshot(snapshot)
                
                # Wait for next interval
                elapsed = time.time() - loop_start
                sleep_time = max(0, interval_sec - elapsed)
                if sleep_time > 0:
                    await asyncio.sleep(sleep_time)
        
        return snapshots
    
    # =========================================================================
    # WebSocket Methods
    # =========================================================================
    
    async def collect_websocket(
        self,
        symbol: str,
        duration_seconds: float,
        snapshot_interval_ms: int = 0,
        on_snapshot: Optional[Callable] = None,
        on_update: Optional[Callable] = None
    ) -> List[Dict]:
        """
        Collect order book data using WebSocket.
        
        Args:
            symbol: Trading symbol
            duration_seconds: Collection duration in seconds
            snapshot_interval_ms: If > 0, save snapshots at this interval (0 = save all updates)
            on_snapshot: Callback for snapshots
            on_update: Callback for each WebSocket update
            
        Returns:
            List of collected snapshots
        """
        symbol_lower = symbol.lower()
        infinite_mode = duration_seconds == float('inf')
        
        # WebSocket stream URL
        # Use partial book depth streams which give complete top N levels each update
        # Available levels: 5, 10, or 20
        # Available speeds: 1000ms (default), 500ms, 100ms
        ws_level = min(self.depth, 20)  # Max 20 levels for partial depth
        if ws_level <= 5:
            ws_level = 5
        elif ws_level <= 10:
            ws_level = 10
        else:
            ws_level = 20
        
        # Match stream speed to snapshot interval
        # Available: @100ms, @500ms, or no suffix (1000ms default)
        # When stream speed matches interval, save every message (no additional filtering needed)
        if snapshot_interval_ms <= 0 or snapshot_interval_ms <= 100:
            ws_speed = "@100ms"  # Fastest - for saving all updates
            effective_interval_sec = 0  # Save every message
        elif snapshot_interval_ms <= 500:
            ws_speed = "@500ms"
            # Only filter if interval > 500ms (e.g. want 800ms from 500ms stream)
            effective_interval_sec = snapshot_interval_ms / 1000.0 if snapshot_interval_ms > 500 else 0
        else:
            ws_speed = ""  # 1000ms default - no suffix needed
            # Stream is already at 1000ms, save every message
            effective_interval_sec = 0
        
        ws_url = f"{self.ws_base_url}/{symbol_lower}@depth{ws_level}{ws_speed}"
        
        end_time = float('inf') if infinite_mode else time.time() + duration_seconds
        snapshots = []
        last_snapshot_time = 0
        snapshot_interval_sec = effective_interval_sec
        
        logger.info(f"[{symbol}] Starting WebSocket collection")
        logger.info(f"[{symbol}]   Stream: {ws_url}")
        if infinite_mode:
            logger.info(f"[{symbol}]   Duration: CONTINUOUS (Ctrl+C to stop)")
        else:
            logger.info(f"[{symbol}]   Duration: {duration_seconds/3600:.2f}h")
        if snapshot_interval_ms > 0:
            logger.info(f"[{symbol}]   Snapshot interval: {snapshot_interval_ms}ms")
        else:
            logger.info(f"[{symbol}]   Saving all updates")
        
        self.running = True
        self.order_book_state = OrderBookState(symbol=symbol)
        
        # Each WebSocket message contains the complete top N levels
        
        while self.running and time.time() < end_time:
            try:
                async with await create_websocket_connection(ws_url, self.proxy_config, ping_interval=30, ping_timeout=10) as ws:
                    logger.info(f"[{symbol}] WebSocket connected")
                    
                    while self.running and time.time() < end_time:
                        try:
                            msg = await asyncio.wait_for(ws.recv(), timeout=5.0)
                            data = json.loads(msg)
                            
                            # For partial book depth streams, we get complete snapshots each time
                            # Update local order book state from the complete snapshot
                            self.order_book_state.bids.clear()
                            self.order_book_state.asks.clear()
                            
                            # Partial depth stream uses 'bids'/'asks' keys
                            # (diff depth stream uses 'b'/'a' keys)
                            bids_data = data.get('bids', data.get('b', []))
                            asks_data = data.get('asks', data.get('a', []))
                            
                            for price_str, qty_str in bids_data:
                                self.order_book_state.bids[float(price_str)] = float(qty_str)
                            for price_str, qty_str in asks_data:
                                self.order_book_state.asks[float(price_str)] = float(qty_str)
                            
                            # Update IDs and timestamp
                            # Partial depth uses 'lastUpdateId', diff uses 'u'
                            self.order_book_state.last_update_id = data.get('lastUpdateId', data.get('u', 0))
                            # Partial depth doesn't have 'E' event time, use current time
                            self.order_book_state.timestamp = time.time()
                            
                            self.stats['updates_received'] += 1
                            
                            if on_update:
                                on_update(data)
                            
                            # Decide whether to save snapshot
                            current_time = time.time()
                            should_save = False
                            
                            if snapshot_interval_sec > 0:
                                # Save at regular intervals
                                if current_time - last_snapshot_time >= snapshot_interval_sec:
                                    should_save = True
                            else:
                                # Save every update
                                should_save = True
                            
                            if should_save:
                                snapshot = self.order_book_state.get_snapshot(self.depth)
                                if snapshot is None:
                                    logger.warning(f"[{symbol}] get_snapshot returned None!")
                                    continue
                                # Don't accumulate in memory — on_snapshot handles saving to disk
                                self.stats['snapshots_collected'] += 1
                                last_snapshot_time = current_time

                                if on_snapshot:
                                    on_snapshot(snapshot)
                            
                        except asyncio.TimeoutError:
                            # No message received, check if we should continue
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
        
        return snapshots
    
    # =========================================================================
    # Main Collection Method
    # =========================================================================
    
    async def collect(
        self,
        symbol: str,
        duration_seconds: float,
        interval_ms: int = 500,
        snapshot_interval_ms: int = 0,
        output_file: Optional[str] = None,
        save_interval: int = 100
    ) -> int:
        """
        Main collection method - uses either REST or WebSocket based on self.method.
        
        Args:
            symbol: Trading symbol
            duration_seconds: How long to collect (0 or -1 for infinite/nonstop)
            interval_ms: REST polling interval (ignored for WebSocket)
            snapshot_interval_ms: WebSocket snapshot interval (0 = all updates)
            output_file: HDF5 output file path (overrides rotation if provided)
            save_interval: Number of snapshots to buffer before saving
            
        Returns:
            Total number of snapshots collected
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
            method_suffix = 'ws' if self.method == 'websocket' else 'rest'
            self.current_output_file = str(data_dir / f'{self.exchange}_{self.market}_orderbook_{symbol.lower()}_{method_suffix}.h5')
            self.current_rotation_key = 'none'
        
        logger.info(f"\n[{symbol}] Collecting order book ({self.method.upper()} method)")
        logger.info(f"[{symbol}] Rotation: {self.rotation}")
        logger.info(f"[{symbol}] Output: {self.current_output_file}")
        
        # Check for existing data - we can only append, not backfill orderbook data
        last_ts = self.get_last_timestamp_from_file(self.current_output_file, symbol)
        if last_ts is not None:
            self.last_recorded_timestamp = last_ts
            last_ts_str = datetime.fromtimestamp(last_ts).strftime('%Y-%m-%d %H:%M:%S')
            gap_since_last = time.time() - last_ts
            
            logger.info(f"[{symbol}] Found existing file, will append new data")
            logger.info(f"[{symbol}] Last recorded: {last_ts_str}")
            
            if gap_since_last > 60.0:  # Only warn for gaps > 1 minute
                logger.warning(f"[{symbol}] [GAP] {gap_since_last:.1f}s ({gap_since_last/60:.1f}min) of data missing (cannot backfill orderbook)")
        
        # Set expected interval based on method and snapshot interval
        if self.method == 'websocket':
            # Use snapshot_interval if specified, otherwise raw WebSocket interval (100ms)
            self.expected_interval_ms = snapshot_interval_ms if snapshot_interval_ms > 0 else 100
        else:
            self.expected_interval_ms = interval_ms
        
        buffer = []
        total_saved = 0
        start_time = time.time()
        
        def on_snapshot(snapshot):
            nonlocal buffer, total_saved
            
            # Check for gaps
            snapshot_ts = snapshot.get('timestamp', time.time())
            self.check_and_log_gap(snapshot_ts, self.expected_interval_ms, symbol)
            
            # Validate snapshot (if enabled)
            if self.validate_data:
                is_valid, _ = self.validate_snapshot(snapshot, log_issues=True)
                if not is_valid:
                    return  # Skip invalid snapshots
            
            # Check if rotation is needed
            if use_rotation:
                new_rotation_key = self._get_rotation_key(snapshot_ts)
                if new_rotation_key != self.current_rotation_key:
                    # Save current buffer to old file before rotating
                    if buffer:
                        self._save_snapshots(buffer, self.current_output_file, symbol)
                        total_saved += len(buffer)
                        buffer.clear()
                    
                    # Save gap log for old file
                    self.save_gap_log(self.current_output_file, symbol)
                    
                    # Rotate to new file
                    old_file = self.current_output_file
                    self.current_rotation_key = new_rotation_key
                    self.current_output_file = self._get_output_file_path(symbol, new_rotation_key)
                    
                    logger.info(f"[{symbol}] 📁 File rotation: {self.rotation} boundary crossed")
                    logger.info(f"[{symbol}]    Old: {Path(old_file).name}")
                    logger.info(f"[{symbol}]    New: {Path(self.current_output_file).name}")
                    
                    # Reset gap tracking for new file
                    self.stats['gaps'] = []
            
            buffer.append(snapshot)
            
            if len(buffer) >= save_interval:
                self._save_snapshots(buffer, self.current_output_file, symbol)
                total_saved += len(buffer)
                elapsed = time.time() - start_time
                rate = total_saved / elapsed if elapsed > 0 else 0
                logger.info(f"[{symbol}] Saved {total_saved:,} snapshots ({rate:.1f}/s)")
                buffer.clear()
        
        if self.method == 'websocket':
            await self.collect_websocket(
                symbol, duration_seconds,
                snapshot_interval_ms=snapshot_interval_ms,
                on_snapshot=on_snapshot
            )
        else:
            await self.collect_rest(
                symbol, duration_seconds,
                interval_ms=interval_ms,
                on_snapshot=on_snapshot
            )
        
        # Save remaining buffer
        logger.info(f"[{symbol}] Collection complete. Buffer has {len(buffer)} snapshots to save")
        if buffer:
            logger.info(f"[{symbol}] Saving final buffer to {self.current_output_file}")
            self._save_snapshots(buffer, self.current_output_file, symbol)
            total_saved += len(buffer)
            logger.info(f"[{symbol}] Saved {len(buffer)} remaining snapshots. Total: {total_saved}")
        
        # Save gap log if any gaps were detected
        self.save_gap_log(self.current_output_file, symbol)
        
        # Display summary
        self._display_summary(symbol, self.current_output_file, start_time, time.time())
        
        return total_saved
    
    def stop(self):
        """Stop collection gracefully"""
        self.running = False
        logger.info("Stop requested, finishing current operation...")
    
    # =========================================================================
    # HDF5 Storage
    # =========================================================================
    
    def _save_snapshots(self, snapshots: List[Dict], output_file: str, symbol: str):
        """Save snapshots to HDF5 file"""
        if not snapshots:
            return
        
        try:
            n = len(snapshots)
            timestamps = np.array([s['timestamp'] for s in snapshots], dtype=np.float64)
            
            # Extract bid/ask data
            bid_prices = np.zeros((n, self.depth), dtype=np.float64)
            bid_volumes = np.zeros((n, self.depth), dtype=np.float64)
            ask_prices = np.zeros((n, self.depth), dtype=np.float64)
            ask_volumes = np.zeros((n, self.depth), dtype=np.float64)
            
            for i, snapshot in enumerate(snapshots):
                bids = snapshot.get('bids', [])
                asks = snapshot.get('asks', [])
                
                for j, (price, vol) in enumerate(bids[:self.depth]):
                    bid_prices[i, j] = float(price)
                    bid_volumes[i, j] = float(vol)
                
                for j, (price, vol) in enumerate(asks[:self.depth]):
                    ask_prices[i, j] = float(price)
                    ask_volumes[i, j] = float(vol)
            
            # Write to HDF5
            with h5py.File(output_file, 'a') as f:
                group_name = f'{self.market}_{symbol.lower()}'
                
                if group_name not in f:
                    group = f.create_group(group_name)
                    group.create_dataset('timestamp', (0,), maxshape=(None,),
                                       dtype='f8', chunks=(1000,), compression='gzip')
                    group.create_dataset('bid_prices', (0, self.depth), maxshape=(None, self.depth),
                                       dtype='f8', chunks=(1000, self.depth), compression='gzip')
                    group.create_dataset('bid_volumes', (0, self.depth), maxshape=(None, self.depth),
                                       dtype='f8', chunks=(1000, self.depth), compression='gzip')
                    group.create_dataset('ask_prices', (0, self.depth), maxshape=(None, self.depth),
                                       dtype='f8', chunks=(1000, self.depth), compression='gzip')
                    group.create_dataset('ask_volumes', (0, self.depth), maxshape=(None, self.depth),
                                       dtype='f8', chunks=(1000, self.depth), compression='gzip')
                    
                    group.attrs['symbol'] = symbol
                    group.attrs['market'] = self.market
                    group.attrs['depth'] = self.depth
                    group.attrs['method'] = self.method
                    group.attrs['created'] = datetime.now().isoformat()
                
                group = f[group_name]
                
                current_size = group['timestamp'].shape[0]
                new_size = current_size + n
                
                group['timestamp'].resize((new_size,))
                group['bid_prices'].resize((new_size, self.depth))
                group['bid_volumes'].resize((new_size, self.depth))
                group['ask_prices'].resize((new_size, self.depth))
                group['ask_volumes'].resize((new_size, self.depth))
                
                group['timestamp'][current_size:new_size] = timestamps
                group['bid_prices'][current_size:new_size] = bid_prices
                group['bid_volumes'][current_size:new_size] = bid_volumes
                group['ask_prices'][current_size:new_size] = ask_prices
                group['ask_volumes'][current_size:new_size] = ask_volumes
                
                group.attrs['last_update'] = datetime.now().isoformat()
                group.attrs['total_snapshots'] = new_size
                
        except Exception as e:
            logger.error(f"[{symbol}] Error saving snapshots: {e}")
            traceback.print_exc()
    
    def _display_summary(self, symbol: str, output_file: str, start_time: float, end_time: float):
        """Display collection summary"""
        try:
            with h5py.File(output_file, 'r') as f:
                group_name = f'{self.market}_{symbol.lower()}'
                if group_name not in f:
                    logger.warning(f"[{symbol}] No data in file")
                    return
                
                group = f[group_name]
                total = group['timestamp'].shape[0]
                
                if total == 0:
                    logger.warning(f"[{symbol}] No snapshots collected")
                    return
                
                first_ts = group['timestamp'][0]
                last_ts = group['timestamp'][-1]
                
                logger.info("\n" + "="*60)
                logger.info("ORDER BOOK COLLECTION SUMMARY")
                logger.info("="*60)
                logger.info(f"Symbol: {symbol}")
                logger.info(f"Market: {self.market}")
                logger.info(f"Method: {self.method.upper()}")
                logger.info(f"Depth levels: {self.depth}")
                logger.info(f"Total snapshots: {total:,}")
                logger.info(f"Data time range: {datetime.fromtimestamp(first_ts)} to {datetime.fromtimestamp(last_ts)}")
                
                duration_hours = (last_ts - first_ts) / 3600
                if duration_hours > 0:
                    logger.info(f"Duration: {duration_hours:.2f} hours")
                    logger.info(f"Avg snapshots per second: {total / (last_ts - first_ts):.1f}")
                
                logger.info(f"\nStatistics:")
                logger.info(f"  Updates received: {self.stats['updates_received']:,}")
                logger.info(f"  Errors: {self.stats['errors']}")
                logger.info(f"  Reconnects: {self.stats['reconnects']}")
                
                # Gap information
                if self.stats['gaps']:
                    total_gap_time = sum(g[2] for g in self.stats['gaps'])
                    logger.info(f"\n[WARNING] Data Gaps Detected:")
                    logger.info(f"  Number of gaps: {len(self.stats['gaps'])}")
                    logger.info(f"  Total gap time: {total_gap_time:.1f}s ({total_gap_time/60:.2f}min)")
                    
                    # Calculate data completeness
                    total_expected_time = last_ts - first_ts
                    if total_expected_time > 0:
                        completeness = ((total_expected_time - total_gap_time) / total_expected_time) * 100
                        logger.info(f"  Data completeness: {completeness:.2f}%")
                    
                    # Show largest gaps
                    sorted_gaps = sorted(self.stats['gaps'], key=lambda x: x[2], reverse=True)
                    logger.info(f"  Largest gaps:")
                    for i, (start, end, gap_sec) in enumerate(sorted_gaps[:5]):
                        start_str = datetime.fromtimestamp(start).strftime('%H:%M:%S')
                        end_str = datetime.fromtimestamp(end).strftime('%H:%M:%S')
                        logger.info(f"    {i+1}. {gap_sec:.1f}s ({start_str} - {end_str})")
                    
                    gap_log_file = Path(output_file).with_suffix('.gaps.json')
                    logger.info(f"  Gap log: {gap_log_file}")
                else:
                    logger.info(f"\n✅ No data gaps detected")
                
                # Validation information
                val_stats = self.stats['validation']
                if val_stats['total_validated'] > 0:
                    logger.info(f"\nData Validation:")
                    logger.info(f"  Total validated: {val_stats['total_validated']:,}")
                    logger.info(f"  Valid: {val_stats['valid']:,}")
                    logger.info(f"  Invalid: {val_stats['invalid']:,}")
                    if val_stats['total_validated'] > 0:
                        valid_pct = (val_stats['valid'] / val_stats['total_validated']) * 100
                        logger.info(f"  Validity rate: {valid_pct:.2f}%")
                    
                    if val_stats['invalid'] > 0 and val_stats['issues']:
                        logger.info(f"  Sample issues:")
                        for i, issue_info in enumerate(val_stats['issues'][:3]):
                            ts_str = issue_info.get('datetime', 'unknown')[:19] if issue_info.get('datetime') else 'unknown'
                            first_issue = issue_info['issues'][0] if issue_info['issues'] else 'unknown'
                            logger.info(f"    {i+1}. [{ts_str}] {first_issue}")
                
                file_size = Path(output_file).stat().st_size / (1024 * 1024)
                logger.info(f"\nFile: {output_file}")
                logger.info(f"Size: {file_size:.2f} MB")
                logger.info("="*60)
                
        except Exception as e:
            logger.error(f"Error displaying summary: {e}")


# =============================================================================
# Main Entry Point
# =============================================================================

def load_config(config_path: str) -> dict:
    """Load configuration from JSON file"""
    with open(config_path, 'r') as f:
        return json.load(f)


async def collect_single_symbol(task: dict, task_id: int, total_tasks: int, shutdown_event: asyncio.Event, global_rotation: str = 'daily', proxy_config: Optional[dict] = None):
    """
    Collect orderbook for a single symbol (used for parallel collection).
    
    Args:
        task: Task configuration dictionary
        task_id: Task number for logging
        total_tasks: Total number of tasks
        shutdown_event: Event to signal shutdown
        global_rotation: Default rotation from config
        proxy_config: Proxy configuration dict
    """
    symbol = task.get('symbol')
    market = task.get('market', 'futures')
    method = task.get('method', 'websocket')
    depth = task.get('depth', 20)
    interval_ms = task.get('interval_ms', 500)
    snapshot_interval_ms = task.get('snapshot_interval_ms', 1000)
    validate_data = task.get('validate_data', True)
    continuous = task.get('continuous', False)
    rotation = task.get('rotation', global_rotation)
    exchange = task.get('exchange', 'binance')
    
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
    logger.info(f"{task_prefix} [{symbol}] Starting ({market}, {method.upper()}, {mode_str}, rotation={rotation})")
    
    collector = BinanceRealtimeOrderBookCollector(
        market=market,
        depth=depth,
        method=method,
        validate_data=validate_data,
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
        await collector.collect(
            symbol,
            duration_seconds,
            interval_ms=interval_ms,
            snapshot_interval_ms=snapshot_interval_ms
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


async def process_tasks_parallel(tasks: List[dict], global_rotation: str = 'daily', proxy_config: Optional[dict] = None):
    """Process collection tasks in parallel (all symbols simultaneously)"""
    shutdown_event = asyncio.Event()
    
    def signal_handler(signum, frame):
        logger.warning(f"\n[SHUTDOWN] Signal received, stopping all collectors...")
        shutdown_event.set()
    
    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal_handler)
    
    logger.info(f"\n{'='*60}")
    logger.info(f"PARALLEL COLLECTION: {len(tasks)} symbols")
    logger.info(f"Rotation: {global_rotation}")
    if proxy_config and proxy_config.get('enabled'):
        logger.info(f"Proxy: ENABLED")
    logger.info(f"{'='*60}")
    for i, task in enumerate(tasks, 1):
        logger.info(f"  {i}. {task.get('symbol')} ({task.get('market', 'futures')})")
    logger.info(f"{'='*60}\n")
    
    # Create tasks for all symbols
    collection_tasks = [
        collect_single_symbol(task, i, len(tasks), shutdown_event, global_rotation, proxy_config)
        for i, task in enumerate(tasks, 1)
    ]
    
    # Run all collectors in parallel
    await asyncio.gather(*collection_tasks, return_exceptions=True)
    
    logger.info("\n" + "="*60)
    logger.info("ALL COLLECTIONS FINISHED")
    logger.info("="*60)


async def process_tasks(tasks: List[dict], global_rotation: str = 'daily', proxy_config: Optional[dict] = None):
    """Process collection tasks sequentially (one at a time)"""
    shutdown_requested = False
    collector = None
    
    def signal_handler(signum, frame):
        nonlocal shutdown_requested, collector
        shutdown_requested = True
        if collector:
            collector.stop()
        logger.warning(f"\n[SHUTDOWN] Signal received, stopping...")
    
    signal.signal(signal.SIGINT, signal_handler)
    if hasattr(signal, 'SIGTERM'):
        signal.signal(signal.SIGTERM, signal_handler)
    
    for i, task in enumerate(tasks, 1):
        if shutdown_requested:
            break
        
        symbol = task.get('symbol')
        market = task.get('market', 'futures')
        method = task.get('method', 'websocket')
        depth = task.get('depth', 20)
        interval_ms = task.get('interval_ms', 500)
        snapshot_interval_ms = task.get('snapshot_interval_ms', 1000)
        validate_data = task.get('validate_data', True)
        continuous = task.get('continuous', False)
        rotation = task.get('rotation', global_rotation)
        exchange = task.get('exchange', 'binance')
        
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
        logger.info(f"\n{'='*60}")
        logger.info(f"Task {i}/{len(tasks)}: {symbol} ({market}, {method.upper()}, {mode_str})")
        logger.info(f"Rotation: {rotation}")
        if proxy_config and proxy_config.get('enabled'):
            logger.info(f"Proxy: ENABLED")
        logger.info(f"{'='*60}")
        
        collector = BinanceRealtimeOrderBookCollector(
            market=market,
            depth=depth,
            method=method,
            validate_data=validate_data,
            rotation=rotation,
            exchange=exchange,
            proxy_config=proxy_config
        )
        
        try:
            await collector.collect(
                symbol,
                duration_seconds,
                interval_ms=interval_ms,
                snapshot_interval_ms=snapshot_interval_ms
            )
        except Exception as e:
            logger.error(f"Error in task {i}: {e}")
            traceback.print_exc()


async def main():
    parser = argparse.ArgumentParser(
        description='Collect order book data from Binance (REST or WebSocket)',
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Continuous collection (runs until Ctrl+C)
  python %(prog)s --symbol BTCUSDT --continuous

  # Default: WebSocket mode, 20 levels, 1 snapshot/second for 24 hours
  python %(prog)s --symbol BTCUSDT --hours 24

  # Using config file (sequential - one symbol at a time)
  python %(prog)s --config config/fetch_orderbook_config.json

  # Using config file (PARALLEL - all symbols simultaneously)
  python %(prog)s --config config/fetch_orderbook_config.json --parallel

  # REST mode - poll every 500ms for 24 hours
  python %(prog)s --symbol BTCUSDT --hours 24 --method rest --interval 500
  
  # Using proxy
  python %(prog)s --symbol BTCUSDT --hours 24 --proxy-enabled --http-proxy http://user:pass@host:port
        """
    )
    
    parser.add_argument('--config', type=str, help='JSON config file')
    parser.add_argument('--symbol', type=str, help='Trading symbol (e.g., BTCUSDT)')
    parser.add_argument('--market', type=str, default='futures',
                       choices=['futures', 'spot'], help='Market type')
    parser.add_argument('--method', type=str, default='websocket',
                       choices=['rest', 'websocket', 'ws'],
                       help='Collection method (default: websocket)')
    parser.add_argument('--continuous', action='store_true',
                       help='Run continuously until stopped (Ctrl+C)')
    parser.add_argument('--hours', type=float, help='Collection duration in hours')
    parser.add_argument('--minutes', type=float, help='Collection duration in minutes')
    parser.add_argument('--interval', type=int, default=500,
                       help='REST polling interval in ms (default: 500)')
    parser.add_argument('--snapshot-interval', type=int, default=1000,
                       help='WebSocket snapshot save interval in ms (default: 1000, 0=all updates)')
    parser.add_argument('--depth', type=int, default=20,
                       help='Number of price levels (default: 20)')
    parser.add_argument('--no-validate', action='store_true',
                       help='Disable data validation (slightly faster)')
    parser.add_argument('--parallel', action='store_true',
                       help='Collect all symbols in parallel (for config file)')
    parser.add_argument('--rotation', type=str, default='daily',
                       choices=['none', 'daily', 'weekly', 'monthly', 'yearly'],
                       help='File rotation period (default: daily)')
    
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
    
    # Normalize method name
    if args.method == 'ws':
        args.method = 'websocket'
    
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
        
        # Parse proxy config from config file, CLI args override
        proxy_config = parse_proxy_config(config)
        if args.proxy_enabled:
            proxy_config = cli_proxy_config
        
        # Get rotation setting (command line > config > default)
        global_rotation = config.get('rotation', 'daily')
        
        # Check for parallel mode (command line flag or config setting)
        parallel_mode = args.parallel or config.get('parallel', False)
        
        if parallel_mode:
            await process_tasks_parallel(tasks, global_rotation, proxy_config)
        else:
            await process_tasks(tasks, global_rotation, proxy_config)
        
    elif args.symbol:
        if not args.hours and not args.minutes and not args.continuous:
            logger.error("Must specify --hours, --minutes, or --continuous")
            return
        
        task = {
            'symbol': args.symbol,
            'market': args.market,
            'method': args.method,
            'depth': args.depth,
            'interval_ms': args.interval,
            'snapshot_interval_ms': args.snapshot_interval,
            'validate_data': not args.no_validate,
            'continuous': args.continuous,
            'rotation': args.rotation
        }
        
        if args.continuous:
            pass  # No duration needed
        elif args.hours:
            task['hours'] = args.hours
        else:
            task['minutes'] = args.minutes
        
        await process_tasks([task], args.rotation, cli_proxy_config)
        
    else:
        parser.print_help()


if __name__ == '__main__':
    if sys.platform == 'win32':
        asyncio.set_event_loop_policy(asyncio.WindowsSelectorEventLoopPolicy())
    
    asyncio.run(main())
