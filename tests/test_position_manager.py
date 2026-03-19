"""
Tests for PositionManager — open/close/partial positions, P&L.
"""

import pytest
from src.risk.position_manager import PositionManager, PositionSide


class TestPositionManager:
    def setup_method(self):
        self.pm = PositionManager(initial_capital=10000.0)

    def test_initial_state(self):
        assert self.pm.available_capital == 10000.0
        assert self.pm.total_realized_pnl == 0.0

    def test_open_long_position(self):
        success, msg = self.pm.add_trade("BTCUSDT", "buy", 1.0, 100.0, fee=0.1)
        assert success
        pos = self.pm.get_position("BTCUSDT")
        assert pos.side == PositionSide.LONG
        assert pos.quantity == 1.0
        assert pos.avg_entry_price == 100.0

    def test_close_long_position_profit(self):
        self.pm.add_trade("BTCUSDT", "buy", 1.0, 100.0, fee=0.1)
        success, msg = self.pm.add_trade("BTCUSDT", "sell", 1.0, 110.0, fee=0.1)
        assert success
        pos = self.pm.get_position("BTCUSDT")
        assert pos.side == PositionSide.FLAT
        assert pos.quantity == 0.0
        # Realized P&L: (110 - 100) * 1 - 0.1 = 9.9
        assert pos.realized_pnl == pytest.approx(9.9, abs=0.01)

    def test_close_long_position_loss(self):
        self.pm.add_trade("BTCUSDT", "buy", 1.0, 100.0, fee=0.1)
        self.pm.add_trade("BTCUSDT", "sell", 1.0, 90.0, fee=0.1)
        pos = self.pm.get_position("BTCUSDT")
        # Realized P&L: (90 - 100) * 1 - 0.1 = -10.1
        assert pos.realized_pnl == pytest.approx(-10.1, abs=0.01)

    def test_open_short_position(self):
        success, msg = self.pm.add_trade("BTCUSDT", "sell", 1.0, 100.0, fee=0.1)
        assert success
        pos = self.pm.get_position("BTCUSDT")
        assert pos.side == PositionSide.SHORT
        assert pos.quantity == 1.0

    def test_close_short_position_profit(self):
        self.pm.add_trade("BTCUSDT", "sell", 1.0, 100.0, fee=0.1)
        self.pm.add_trade("BTCUSDT", "buy", 1.0, 90.0, fee=0.1)
        pos = self.pm.get_position("BTCUSDT")
        assert pos.side == PositionSide.FLAT
        # Short P&L: (100 - 90) * 1 - 0.1 = 9.9
        assert pos.realized_pnl == pytest.approx(9.9, abs=0.01)

    def test_unrealized_pnl(self):
        self.pm.add_trade("BTCUSDT", "buy", 1.0, 100.0)
        pos = self.pm.get_position("BTCUSDT")
        pnl = pos.update_unrealized_pnl(110.0)
        assert pnl == pytest.approx(10.0, abs=0.01)

    def test_get_nonexistent_position(self):
        pos = self.pm.get_position("ETHUSDT")
        assert pos.side == PositionSide.FLAT
        assert pos.quantity == 0.0

    def test_position_value(self):
        self.pm.add_trade("BTCUSDT", "buy", 2.0, 100.0)
        pos = self.pm.get_position("BTCUSDT")
        assert pos.get_position_value(110.0) == pytest.approx(220.0, abs=0.01)
