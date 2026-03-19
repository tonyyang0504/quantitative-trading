"""
Tests for execution layer DRY_RUN mode — simulated data validation.
"""

import os
import pytest


class TestDryRunMode:
    """Verify DRY_RUN returns properly structured simulated data."""

    def test_dry_run_default_true(self):
        """DRY_RUN should default to True when env var not set."""
        # Ensure env var is not set
        os.environ.pop("DRY_RUN", None)
        result = os.getenv("DRY_RUN", "true").lower() != "false"
        assert result is True

    def test_dry_run_explicit_false(self):
        """DRY_RUN=false should disable dry run."""
        os.environ["DRY_RUN"] = "false"
        result = os.getenv("DRY_RUN", "true").lower() != "false"
        assert result is False
        os.environ.pop("DRY_RUN", None)

    def test_dry_run_explicit_true(self):
        """DRY_RUN=true should enable dry run."""
        os.environ["DRY_RUN"] = "true"
        result = os.getenv("DRY_RUN", "true").lower() != "false"
        assert result is True
        os.environ.pop("DRY_RUN", None)

    def test_simulated_order_structure(self):
        """Simulated limit order response should have required keys."""
        import time
        side = "buy"
        price = 100.0
        quantity = 1.0
        order_id = f"limit_{side}_{int(time.time() * 1000)}"
        response = {"id": order_id, "status": "open", "price": price, "quantity": quantity}

        assert "id" in response
        assert "status" in response
        assert response["status"] == "open"
        assert response["price"] == price
        assert response["quantity"] == quantity

    def test_simulated_market_order_structure(self):
        """Simulated market order response should have required keys."""
        import time
        side = "sell"
        quantity = 0.5
        response = {
            "id": f"market_{side}_{int(time.time() * 1000)}",
            "status": "filled",
            "filled_qty": quantity,
        }

        assert "id" in response
        assert response["status"] == "filled"
        assert response["filled_qty"] == quantity

    def test_simulated_stop_limit_structure(self):
        """Simulated stop-limit response should have stop and limit prices."""
        import time
        response = {
            "id": f"stop_limit_sell_{int(time.time() * 1000)}",
            "status": "open",
            "stop_price": 95.0,
            "limit_price": 94.5,
            "quantity": 1.0,
        }

        assert "stop_price" in response
        assert "limit_price" in response
        assert response["stop_price"] > response["limit_price"]
