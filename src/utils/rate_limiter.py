"""
Rate Limit Handling for Exchange API Calls

Provides robust rate limiting with exponential backoff,
request weight tracking, and automatic retry logic.
"""

import time
import logging
import asyncio
import functools
from typing import Dict, Optional, Callable, Any, TypeVar, Tuple
from collections import deque
from dataclasses import dataclass, field
from threading import Lock
from enum import Enum


logger = logging.getLogger(__name__)

T = TypeVar('T')


class RateLimitType(Enum):
    REQUEST = "request"  # Simple request count
    WEIGHT = "weight"    # Weight-based (Binance style)
    ORDER = "order"      # Order-specific limits


@dataclass
class RateLimitConfig:
    """Rate limit configuration"""
    # Binance default limits
    requests_per_minute: int = 1200
    orders_per_second: int = 10
    orders_per_day: int = 200000
    
    # Weight-based limits (Binance uses this)
    weight_per_minute: int = 1200
    
    # Retry settings
    max_retries: int = 5
    base_delay: float = 1.0  # Base delay in seconds
    max_delay: float = 60.0  # Maximum delay
    backoff_factor: float = 2.0  # Exponential backoff multiplier
    
    # Safety margin (use only this % of limit)
    safety_margin: float = 0.8


@dataclass
class RateLimitState:
    """Current rate limit state"""
    requests_this_minute: int = 0
    weight_this_minute: int = 0
    orders_this_second: int = 0
    orders_today: int = 0
    
    minute_start: float = field(default_factory=time.time)
    second_start: float = field(default_factory=time.time)
    day_start: float = field(default_factory=time.time)
    
    # From response headers
    server_weight_used: int = 0
    server_weight_limit: int = 1200
    retry_after: Optional[float] = None


class RateLimitExceeded(Exception):
    """Exception raised when rate limit is exceeded"""
    def __init__(self, message: str, retry_after: Optional[float] = None):
        super().__init__(message)
        self.retry_after = retry_after


class RateLimiter:
    """
    Rate limiter with weight tracking and automatic backoff.
    
    Features:
    - Request count and weight-based limiting
    - Automatic exponential backoff on 429 errors
    - Pre-emptive throttling to avoid hitting limits
    - Thread-safe operation
    - Response header parsing for accurate limit tracking
    """
    
    def __init__(self, config: RateLimitConfig = None):
        self.config = config or RateLimitConfig()
        self.state = RateLimitState()
        self.lock = Lock()
        
        # Track request timestamps for rolling window
        self.request_times: deque = deque(maxlen=1200)
        self.order_times: deque = deque(maxlen=100)
        
        logger.info(f"RateLimiter initialized: {self.config.requests_per_minute} req/min, "
                   f"{self.config.weight_per_minute} weight/min")
    
    def _reset_counters_if_needed(self):
        """Reset rate limit counters when windows expire"""
        current_time = time.time()
        
        # Reset minute counters
        if current_time - self.state.minute_start >= 60:
            self.state.requests_this_minute = 0
            self.state.weight_this_minute = 0
            self.state.minute_start = current_time
        
        # Reset second counter
        if current_time - self.state.second_start >= 1:
            self.state.orders_this_second = 0
            self.state.second_start = current_time
        
        # Reset daily counter
        if current_time - self.state.day_start >= 86400:
            self.state.orders_today = 0
            self.state.day_start = current_time
    
    def can_make_request(self, weight: int = 1, is_order: bool = False) -> Tuple[bool, Optional[float]]:
        """
        Check if a request can be made.
        
        Args:
            weight: Request weight (Binance-style)
            is_order: Whether this is an order request
            
        Returns:
            (can_proceed, wait_time) - wait_time is None if can proceed
        """
        with self.lock:
            self._reset_counters_if_needed()
            
            # Check retry_after from previous 429
            if self.state.retry_after:
                remaining = self.state.retry_after - time.time()
                if remaining > 0:
                    return False, remaining
                self.state.retry_after = None
            
            effective_limit = int(self.config.weight_per_minute * self.config.safety_margin)
            
            # Check weight limit
            if self.state.weight_this_minute + weight > effective_limit:
                wait_time = 60 - (time.time() - self.state.minute_start)
                return False, max(0.1, wait_time)
            
            # Check order limits
            if is_order:
                if self.state.orders_this_second >= self.config.orders_per_second:
                    wait_time = 1 - (time.time() - self.state.second_start)
                    return False, max(0.1, wait_time)
                
                if self.state.orders_today >= self.config.orders_per_day * self.config.safety_margin:
                    logger.warning("Daily order limit approaching!")
                    return False, None  # Can't wait for daily reset
            
            return True, None
    
    def record_request(self, weight: int = 1, is_order: bool = False):
        """Record that a request was made"""
        with self.lock:
            self._reset_counters_if_needed()
            
            self.state.requests_this_minute += 1
            self.state.weight_this_minute += weight
            self.request_times.append(time.time())
            
            if is_order:
                self.state.orders_this_second += 1
                self.state.orders_today += 1
                self.order_times.append(time.time())
    
    def record_response_headers(self, headers: Dict):
        """
        Update rate limit state from response headers.
        
        Binance headers:
        - X-MBX-USED-WEIGHT-1M: Weight used in the minute
        - X-MBX-ORDER-COUNT-1S: Orders in the second
        - X-MBX-ORDER-COUNT-1D: Orders today
        - Retry-After: Seconds to wait after 429
        """
        with self.lock:
            if 'X-MBX-USED-WEIGHT-1M' in headers:
                self.state.server_weight_used = int(headers['X-MBX-USED-WEIGHT-1M'])
                # Sync our count with server's more accurate count
                self.state.weight_this_minute = max(
                    self.state.weight_this_minute,
                    self.state.server_weight_used
                )
            
            if 'Retry-After' in headers:
                retry_seconds = int(headers['Retry-After'])
                self.state.retry_after = time.time() + retry_seconds
                logger.warning(f"Rate limited! Retry after {retry_seconds}s")
    
    def handle_429_error(self, retry_after: Optional[float] = None):
        """Handle a 429 rate limit error"""
        with self.lock:
            if retry_after:
                self.state.retry_after = time.time() + retry_after
            else:
                # Default: wait until next minute
                self.state.retry_after = self.state.minute_start + 60
            
            logger.warning(f"429 Rate Limit Error - backing off until {self.state.retry_after}")
    
    def get_wait_time(self, weight: int = 1, is_order: bool = False) -> float:
        """Get recommended wait time before next request"""
        can_proceed, wait_time = self.can_make_request(weight, is_order)
        return wait_time if wait_time else 0.0
    
    def get_status(self) -> Dict:
        """Get current rate limit status"""
        with self.lock:
            self._reset_counters_if_needed()
            
            return {
                'weight_used': self.state.weight_this_minute,
                'weight_limit': self.config.weight_per_minute,
                'weight_remaining': self.config.weight_per_minute - self.state.weight_this_minute,
                'requests_this_minute': self.state.requests_this_minute,
                'orders_this_second': self.state.orders_this_second,
                'orders_today': self.state.orders_today,
                'retry_after': self.state.retry_after,
                'server_weight_used': self.state.server_weight_used
            }


def with_rate_limit(
    rate_limiter: RateLimiter,
    weight: int = 1,
    is_order: bool = False,
    max_retries: Optional[int] = None
):
    """
    Decorator for rate-limited functions.
    
    Usage:
        @with_rate_limit(rate_limiter, weight=5)
        def fetch_orderbook():
            return exchange.fetch_order_book(symbol)
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        def wrapper(*args, **kwargs) -> T:
            retries = max_retries or rate_limiter.config.max_retries
            last_error = None
            
            for attempt in range(retries + 1):
                # Check rate limit
                can_proceed, wait_time = rate_limiter.can_make_request(weight, is_order)
                
                if not can_proceed and wait_time:
                    if attempt < retries:
                        logger.info(f"Rate limit: waiting {wait_time:.1f}s before request")
                        time.sleep(wait_time)
                        continue
                    else:
                        raise RateLimitExceeded(f"Rate limit exceeded after {retries} retries", wait_time)
                
                try:
                    # Record request
                    rate_limiter.record_request(weight, is_order)
                    
                    # Execute function
                    result = func(*args, **kwargs)
                    
                    # Try to extract headers if result has them
                    if hasattr(result, 'headers'):
                        rate_limiter.record_response_headers(result.headers)
                    
                    return result
                    
                except Exception as e:
                    last_error = e
                    error_str = str(e).lower()
                    
                    # Check for rate limit errors
                    if '429' in error_str or 'rate limit' in error_str:
                        # Extract retry-after if available
                        retry_after = None
                        if 'retry-after' in error_str:
                            try:
                                # Try to parse retry-after from error message
                                import re
                                match = re.search(r'retry.?after[:\s]+(\d+)', error_str)
                                if match:
                                    retry_after = float(match.group(1))
                            except Exception:
                                pass
                        
                        rate_limiter.handle_429_error(retry_after)
                        
                        if attempt < retries:
                            delay = rate_limiter.config.base_delay * (
                                rate_limiter.config.backoff_factor ** attempt
                            )
                            delay = min(delay, rate_limiter.config.max_delay)
                            logger.warning(f"Rate limit error, retrying in {delay:.1f}s (attempt {attempt + 1}/{retries})")
                            time.sleep(delay)
                            continue
                    
                    # For non-rate-limit errors, don't retry
                    raise
            
            raise last_error or RateLimitExceeded("Max retries exceeded")
        
        return wrapper
    return decorator


def with_rate_limit_async(
    rate_limiter: RateLimiter,
    weight: int = 1,
    is_order: bool = False,
    max_retries: Optional[int] = None
):
    """
    Async decorator for rate-limited functions.
    
    Usage:
        @with_rate_limit_async(rate_limiter, weight=5)
        async def fetch_orderbook():
            return await exchange.fetch_order_book(symbol)
    """
    def decorator(func: Callable[..., T]) -> Callable[..., T]:
        @functools.wraps(func)
        async def wrapper(*args, **kwargs) -> T:
            retries = max_retries or rate_limiter.config.max_retries
            last_error = None
            
            for attempt in range(retries + 1):
                # Check rate limit
                can_proceed, wait_time = rate_limiter.can_make_request(weight, is_order)
                
                if not can_proceed and wait_time:
                    if attempt < retries:
                        logger.info(f"Rate limit: waiting {wait_time:.1f}s before request")
                        await asyncio.sleep(wait_time)
                        continue
                    else:
                        raise RateLimitExceeded(f"Rate limit exceeded after {retries} retries", wait_time)
                
                try:
                    rate_limiter.record_request(weight, is_order)
                    result = await func(*args, **kwargs)
                    
                    if hasattr(result, 'headers'):
                        rate_limiter.record_response_headers(result.headers)
                    
                    return result
                    
                except Exception as e:
                    last_error = e
                    error_str = str(e).lower()
                    
                    if '429' in error_str or 'rate limit' in error_str:
                        rate_limiter.handle_429_error()
                        
                        if attempt < retries:
                            delay = rate_limiter.config.base_delay * (
                                rate_limiter.config.backoff_factor ** attempt
                            )
                            delay = min(delay, rate_limiter.config.max_delay)
                            logger.warning(f"Rate limit error, retrying in {delay:.1f}s")
                            await asyncio.sleep(delay)
                            continue
                    
                    raise
            
            raise last_error or RateLimitExceeded("Max retries exceeded")
        
        return wrapper
    return decorator


class RateLimitedExchange:
    """
    Wrapper around CCXT exchange with built-in rate limiting.
    
    Usage:
        exchange = ccxt.binance({...})
        rate_limited = RateLimitedExchange(exchange)
        
        # These calls are automatically rate-limited
        orderbook = rate_limited.fetch_order_book('BTC/USDT')
        order = rate_limited.create_order(...)
    """
    
    # Binance API weight for common endpoints
    ENDPOINT_WEIGHTS = {
        'fetch_ticker': 1,
        'fetch_tickers': 40,
        'fetch_order_book': 5,
        'fetch_trades': 5,
        'fetch_ohlcv': 1,
        'fetch_balance': 10,
        'fetch_order': 2,
        'fetch_orders': 5,
        'fetch_open_orders': 3,
        'fetch_my_trades': 10,
        'create_order': 1,
        'cancel_order': 1,
        'fetch_positions': 5,
    }
    
    def __init__(self, exchange, config: RateLimitConfig = None):
        self.exchange = exchange
        self.rate_limiter = RateLimiter(config)
    
    def __getattr__(self, name: str):
        """Proxy attribute access to underlying exchange with rate limiting"""
        attr = getattr(self.exchange, name)
        
        if callable(attr) and name in self.ENDPOINT_WEIGHTS:
            weight = self.ENDPOINT_WEIGHTS[name]
            is_order = name in ('create_order', 'cancel_order')
            
            @functools.wraps(attr)
            def rate_limited_method(*args, **kwargs):
                # Wait if needed
                can_proceed, wait_time = self.rate_limiter.can_make_request(weight, is_order)
                while not can_proceed:
                    if wait_time:
                        logger.debug(f"Rate limiting {name}: waiting {wait_time:.1f}s")
                        time.sleep(wait_time)
                    can_proceed, wait_time = self.rate_limiter.can_make_request(weight, is_order)
                
                # Record and execute
                self.rate_limiter.record_request(weight, is_order)
                
                try:
                    result = attr(*args, **kwargs)
                    return result
                except Exception as e:
                    if '429' in str(e):
                        self.rate_limiter.handle_429_error()
                    raise
            
            return rate_limited_method
        
        return attr
    
    def get_rate_limit_status(self) -> Dict:
        """Get current rate limit status"""
        return self.rate_limiter.get_status()


# Factory function
def create_rate_limited_exchange(exchange, exchange_name: str = 'binance') -> RateLimitedExchange:
    """
    Create a rate-limited exchange wrapper.
    
    Args:
        exchange: CCXT exchange instance
        exchange_name: Exchange name for default config
    """
    configs = {
        'binance': RateLimitConfig(
            requests_per_minute=1200,
            weight_per_minute=1200,
            orders_per_second=10,
            orders_per_day=200000,
        ),
        'binance_futures': RateLimitConfig(
            requests_per_minute=2400,
            weight_per_minute=2400,
            orders_per_second=10,
            orders_per_day=200000,
        ),
    }
    
    config = configs.get(exchange_name, RateLimitConfig())
    return RateLimitedExchange(exchange, config)
