"""
Shared fixtures for the test suite.
"""

import sys
import time
import numpy as np
import pandas as pd
import pytest
from pathlib import Path
from unittest.mock import MagicMock

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))


@pytest.fixture
def sample_ohlcv_data():
    """Create sample OHLCV DataFrame for backtesting."""
    np.random.seed(42)
    n = 500
    base_price = 100.0
    prices = base_price + np.cumsum(np.random.randn(n) * 0.1)
    timestamps = pd.date_range("2024-01-01", periods=n, freq="1min")

    df = pd.DataFrame({
        "timestamp": timestamps,
        "open": prices + np.random.randn(n) * 0.05,
        "high": prices + abs(np.random.randn(n) * 0.2),
        "low": prices - abs(np.random.randn(n) * 0.2),
        "close": prices,
        "volume": np.random.uniform(100, 1000, n),
    })
    return df


@pytest.fixture
def sample_trades():
    """Create sample trade data for volume analysis."""
    np.random.seed(42)
    n = 200
    base_price = 100.0
    ts = time.time()

    trades = []
    for i in range(n):
        trades.append({
            "timestamp": ts + i * 0.5,
            "price": base_price + np.random.randn() * 0.1,
            "quantity": np.random.uniform(0.01, 1.0),
            "side": np.random.choice(["buy", "sell"]),
        })
    return trades


@pytest.fixture
def default_config():
    """Load the default BacktestConfig."""
    from config.backtest_config_manager import BacktestConfig
    return BacktestConfig()


@pytest.fixture
def mock_exchange():
    """Create a mock ccxt exchange for execution tests."""
    exchange = MagicMock()
    exchange.create_order.return_value = {
        "id": "test_order_123",
        "status": "filled",
        "price": 100.0,
        "amount": 1.0,
        "filled": 1.0,
        "average": 100.0,
    }
    exchange.fetch_order.return_value = {
        "id": "test_order_123",
        "status": "filled",
        "price": 100.0,
        "filled": 1.0,
        "average": 100.0,
    }
    exchange.cancel_order.return_value = {"id": "test_order_123", "status": "cancelled"}
    return exchange


@pytest.fixture
def sample_orderbook():
    """Create a sample order book snapshot."""
    mid_price = 100.0
    bids = [[mid_price - 0.01 * i, np.random.uniform(1, 10)] for i in range(1, 21)]
    asks = [[mid_price + 0.01 * i, np.random.uniform(1, 10)] for i in range(1, 21)]
    return {"bids": bids, "asks": asks, "mid_price": mid_price}
