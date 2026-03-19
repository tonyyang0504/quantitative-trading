"""
Tests for equity calculation and order fill logic in BacktestEngine.
"""

import numpy as np
import pytest
from src.backtesting.backtest_engine import BacktestEngine, BacktestConfig, OrderSide


class TestEquityCalculation:
    """Test BacktestEngine equity tracking."""

    def setup_method(self):
        self.config = BacktestConfig(initial_capital=10000.0, commission_rate=0.001)
        self.engine = BacktestEngine(self.config)

    def test_initial_equity(self):
        """Initial equity should equal initial capital."""
        assert self.engine.get_equity() == pytest.approx(10000.0, abs=0.01)

    def test_equity_after_buy(self):
        """Equity after a buy should account for position value and commission."""
        price = 100.0
        qty = 1.0
        self.engine.on_data(1.0, {"default": price}, {"close": price})
        self.engine.submit_order("default", OrderSide.BUY, qty)
        # Process the order
        self.engine.on_data(2.0, {"default": price}, {"close": price})

        equity = self.engine.get_equity()
        # Should be close to initial capital (minus commission)
        assert equity <= 10000.0
        assert equity > 9900.0  # Shouldn't lose much on commission alone


class TestOrderFill:
    """Test order fill mechanics."""

    def test_buy_order_creates_position(self):
        """A buy order should create a position."""
        config = BacktestConfig(initial_capital=10000.0)
        engine = BacktestEngine(config)

        engine.on_data(1.0, {"default": 100.0}, {"close": 100.0})
        engine.submit_order("default", OrderSide.BUY, 1.0)
        engine.on_data(2.0, {"default": 100.0}, {"close": 100.0})

        assert len(engine.positions) > 0 or len(engine.trades) > 0
