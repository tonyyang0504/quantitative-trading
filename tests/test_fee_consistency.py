"""
Tests for fee consistency — all fee sources should agree.
"""

import pytest


class TestFeeConsistency:
    """Verify that fee rates are consistent across all modules."""

    def test_fees_config_defaults(self):
        """FeesConfig defaults should match expected values."""
        from config.backtest_config_manager import FeesConfig
        fees = FeesConfig()
        assert fees.maker_fee_rate == 0.0
        assert fees.taker_fee_rate == 0.001

    def test_fees_config_commission_rate_property(self):
        """commission_rate property should return taker_fee_rate."""
        from config.backtest_config_manager import FeesConfig
        fees = FeesConfig()
        assert fees.commission_rate == fees.taker_fee_rate

    def test_backtest_engine_default_matches_fees_config(self):
        """BacktestConfig.commission_rate should match FeesConfig.taker_fee_rate."""
        from src.backtesting.backtest_engine import BacktestConfig
        from config.backtest_config_manager import FeesConfig

        bc = BacktestConfig()
        fc = FeesConfig()
        assert bc.commission_rate == fc.taker_fee_rate, (
            f"BacktestConfig commission_rate ({bc.commission_rate}) != "
            f"FeesConfig taker_fee_rate ({fc.taker_fee_rate})"
        )

    def test_round_trip_fee_calculation(self):
        """A round-trip trade should have consistent fee calculation."""
        from config.backtest_config_manager import FeesConfig
        fees = FeesConfig()

        entry_price = 100.0
        exit_price = 101.0
        quantity = 1.0

        # Entry with maker fee, exit with taker fee
        entry_fee = entry_price * quantity * fees.maker_fee_rate
        exit_fee = exit_price * quantity * fees.taker_fee_rate
        total_fees = entry_fee + exit_fee

        gross_pnl = (exit_price - entry_price) * quantity
        net_pnl = gross_pnl - total_fees

        # With 0% maker and 0.1% taker:
        # entry_fee = 0, exit_fee = 0.101, total = 0.101
        # gross = 1.0, net = 0.899
        assert entry_fee == pytest.approx(0.0, abs=1e-6)
        assert exit_fee == pytest.approx(0.101, abs=1e-6)
        assert net_pnl == pytest.approx(0.899, abs=1e-3)

    def test_loaded_config_fees(self):
        """Loaded config should have consistent fees."""
        from config.backtest_config_manager import load_config
        config = load_config()
        assert config.fees.maker_fee_rate >= 0
        assert config.fees.taker_fee_rate >= 0
        assert config.fees.commission_rate == config.fees.taker_fee_rate
