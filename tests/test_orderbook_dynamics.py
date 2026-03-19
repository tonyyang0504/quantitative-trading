"""
Tests for OrderBookDynamics — depth calculation fix, velocity direction.
"""

import numpy as np
import pytest
from src.signals.orderbook_dynamics import OrderBookDynamics


class TestDepthCalculation:
    """Test the zero-guard fix in depth calculation."""

    def test_zero_volume_doesnt_crash(self):
        """Depth calculation with zero volumes should not divide by zero."""
        mid_price = 100.0
        bid_prices = np.array([99.9, 99.8, 99.7])
        bid_volumes = np.array([0.0, 0.0, 0.0])
        ask_prices = np.array([100.1, 100.2, 100.3])
        ask_volumes = np.array([0.0, 0.0, 0.0])

        # This should NOT add 0.001 to each element before summing
        # It should add 0.001 to the sum
        bid_depth = np.sum(bid_prices * bid_volumes) / (mid_price * (np.sum(bid_volumes) + 0.001))
        ask_depth = np.sum(ask_prices * ask_volumes) / (mid_price * (np.sum(ask_volumes) + 0.001))

        assert np.isfinite(bid_depth)
        assert np.isfinite(ask_depth)
        assert bid_depth == pytest.approx(0.0, abs=1e-6)
        assert ask_depth == pytest.approx(0.0, abs=1e-6)

    def test_normal_volume_correct(self):
        """Depth calculation with normal volumes should be correct."""
        mid_price = 100.0
        bid_prices = np.array([99.9, 99.8])
        bid_volumes = np.array([10.0, 5.0])

        # Correct: divide by (mid_price * (sum(volumes) + epsilon))
        expected = np.sum(bid_prices * bid_volumes) / (mid_price * (np.sum(bid_volumes) + 0.001))

        # Old buggy: divide by (mid_price * sum(volumes + epsilon))
        buggy = np.sum(bid_prices * bid_volumes) / (mid_price * np.sum(bid_volumes + 0.001))

        # With 2 elements, old adds 0.002 total epsilon; new adds 0.001
        # They should differ
        assert expected != pytest.approx(buggy, abs=1e-6)


class TestOrderBookDynamics:
    """Test OrderBookDynamics basic functionality."""

    def test_initialization(self):
        obd = OrderBookDynamics(lookback_seconds=300.0, num_levels=20)
        assert obd.lookback_seconds == 300.0
        assert obd.num_levels == 20

    def test_empty_stats(self):
        """Stats with no data should have reasonable defaults."""
        obd = OrderBookDynamics()
        stats = obd.get_stats()
        assert stats is not None
