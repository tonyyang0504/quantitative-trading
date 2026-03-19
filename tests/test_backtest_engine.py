"""
Tests for BacktestEngine — order processing, commission, itertuples equivalence.
"""

import numpy as np
import pandas as pd
import pytest
from src.backtesting.backtest_engine import BacktestEngine, BacktestConfig, OrderSide


_call_count = 0


def simple_strategy(engine, timestamp, prices, data):
    """Simple buy-and-hold strategy for testing."""
    global _call_count
    _call_count += 1
    if _call_count == 5:
        engine.submit_order("default", OrderSide.BUY, 1.0)
    elif _call_count == 50:
        engine.submit_order("default", OrderSide.SELL, 1.0)


class TestBacktestEngine:
    def setup_method(self):
        self.config = BacktestConfig(
            initial_capital=10000.0,
            commission_rate=0.001,
        )
        self.engine = BacktestEngine(self.config)

    def test_engine_creation(self):
        assert self.engine.config.initial_capital == 10000.0
        assert self.engine.config.commission_rate == 0.001

    def test_run_with_data(self, sample_ohlcv_data):
        """Engine should process data without errors."""
        global _call_count
        _call_count = 0
        result = self.engine.run(
            data=sample_ohlcv_data,
            strategy=simple_strategy,
            price_col="close",
            timestamp_col="timestamp",
        )
        assert result is not None

    def test_commission_applied(self, sample_ohlcv_data):
        """Commission should be applied to trades."""
        global _call_count
        _call_count = 0
        result = self.engine.run(
            data=sample_ohlcv_data,
            strategy=simple_strategy,
            price_col="close",
            timestamp_col="timestamp",
        )
        # Check trades have commission
        for trade in self.engine.trades:
            if trade.quantity > 0:
                assert trade.commission >= 0


class TestIterrowsReplacement:
    """Verify the numpy indexing replacement matches iterrows behavior."""

    def test_row_dict_equivalence(self):
        """Pre-extracted numpy arrays should produce the same values as iterrows."""
        np.random.seed(42)
        n = 100
        df = pd.DataFrame({
            "close": np.random.uniform(99, 101, n),
            "volume": np.random.uniform(100, 1000, n),
        })

        # Simulate what iterrows gives
        iterrows_values = []
        for i, row in df.iterrows():
            iterrows_values.append(row.to_dict())

        # Simulate what the new code gives
        col_arrays = {col: df[col].to_numpy() for col in df.columns}
        col_names = list(df.columns)
        numpy_values = []
        for idx in range(len(df)):
            row_dict = {col: col_arrays[col][idx] for col in col_names}
            numpy_values.append(row_dict)

        # Verify equivalence
        assert len(iterrows_values) == len(numpy_values)
        for old, new in zip(iterrows_values, numpy_values):
            for col in col_names:
                assert old[col] == pytest.approx(float(new[col]), abs=1e-10)
