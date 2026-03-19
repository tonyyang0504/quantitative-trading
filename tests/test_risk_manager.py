"""
Tests for AdvancedRiskManager — trailing stop with HWM, circuit breaker, stop triggers.
"""

import time
import pytest
from src.risk.risk_manager import AdvancedRiskManager, RiskLevel


class TestTrailingStopHighWaterMark:
    """Test that trailing stop uses high-water mark, not current price."""

    def setup_method(self):
        self.rm = AdvancedRiskManager(initial_capital=10000.0)
        self.rm.trailing_stop_pct = 0.02  # 2%
        self.rm.stop_loss_pct = 0.05      # 5%

    def test_long_trailing_stop_tracks_hwm(self):
        """Long trailing stop should ratchet up with price, never down."""
        symbol = "BTCUSDT"
        entry = 100.0

        # Price goes up to 110 — HWM should be 110
        self.rm.update_stop_loss(symbol, "long", entry, 110.0, 1.0)
        stop1 = self.rm.stop_losses[symbol]["price"]

        # Price drops to 105 — HWM stays 110, stop shouldn't move down
        self.rm.update_stop_loss(symbol, "long", entry, 105.0, 1.0)
        stop2 = self.rm.stop_losses[symbol]["price"]

        assert stop2 >= stop1, "Trailing stop should never decrease for long"
        assert self.rm.high_water_marks[symbol] == 110.0

    def test_long_trailing_stop_value(self):
        """Trailing stop for long should be HWM * (1 - trailing_pct)."""
        symbol = "BTCUSDT"
        entry = 100.0

        # First call sets initial stop (no trailing yet since no prior stop)
        self.rm.update_stop_loss(symbol, "long", entry, 110.0, 1.0)
        # Second call now has a prior stop, so trailing activates
        self.rm.update_stop_loss(symbol, "long", entry, 110.0, 1.0)

        expected_trailing = 110.0 * (1 - 0.02)  # 107.8
        stop = self.rm.stop_losses[symbol]["price"]

        # Stop should be max of (fixed stop, current_stop, trailing stop)
        fixed_stop = entry * (1 - 0.05)  # 95.0
        assert stop == pytest.approx(max(fixed_stop, expected_trailing), abs=0.01)

    def test_short_trailing_stop_tracks_lwm(self):
        """Short trailing stop should ratchet down with price, never up."""
        symbol = "BTCUSDT"
        entry = 100.0

        # Price drops to 90 — LWM should be 90
        self.rm.update_stop_loss(symbol, "short", entry, 90.0, 1.0)
        stop1 = self.rm.stop_losses[symbol]["price"]

        # Price goes up to 95 — LWM stays 90, stop shouldn't move up
        self.rm.update_stop_loss(symbol, "short", entry, 95.0, 1.0)
        stop2 = self.rm.stop_losses[symbol]["price"]

        assert stop2 <= stop1, "Trailing stop should never increase for short"
        assert self.rm.low_water_marks[symbol] == 90.0

    def test_watermarks_cleared_on_stop_trigger(self):
        """Watermarks should be cleaned up when stop loss triggers."""
        symbol = "BTCUSDT"
        entry = 100.0

        self.rm.update_stop_loss(symbol, "long", entry, 110.0, 1.0)
        assert symbol in self.rm.high_water_marks

        # Trigger stop loss by dropping price below stop
        result = self.rm.check_stop_loss(symbol, 80.0)
        assert result is not None
        assert result["type"] == "stop_loss"
        assert symbol not in self.rm.high_water_marks
        assert symbol not in self.rm.low_water_marks

    def test_watermarks_cleared_on_profit_target(self):
        """Watermarks should be cleaned up when profit target triggers."""
        symbol = "BTCUSDT"
        entry = 100.0

        self.rm.update_stop_loss(symbol, "long", entry, 105.0, 1.0)
        assert symbol in self.rm.high_water_marks

        # Trigger profit target
        result = self.rm.check_stop_loss(symbol, 200.0)
        assert result is not None
        assert result["type"] == "profit_target"
        assert symbol not in self.rm.high_water_marks


class TestCircuitBreaker:
    """Test circuit breaker functionality."""

    def test_circuit_breaker_defaults(self):
        rm = AdvancedRiskManager()
        assert rm.circuit_breaker_active is False
        assert rm.circuit_breaker_loss_pct == 0.08

    def test_risk_level_multipliers(self):
        rm = AdvancedRiskManager()
        rm.current_risk_level = RiskLevel.LOW
        assert rm.get_risk_multiplier() == 1.0

        rm.current_risk_level = RiskLevel.CRITICAL
        assert rm.get_risk_multiplier() == 0.1
