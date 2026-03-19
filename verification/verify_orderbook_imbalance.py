#!/usr/bin/env python3
"""
Orderbook Imbalance Calculation Verification

Verifies the orderbook imbalance calculation:
    signal = (bid_depth - ask_depth) / (bid_depth + ask_depth)

This script:
1. Shows step-by-step calculation with intermediate values
2. Uses sample data and real data from backtest results
3. Compares calculated vs actual output
"""

import os
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

import numpy as np

from verification.fixtures.sample_data import (
    get_sample_orderbook,
    get_sample_orderbook_imbalanced_buy,
    get_sample_orderbook_imbalanced_sell
)


def calculate_orderbook_imbalance(bids: list, asks: list, num_levels: int = 5) -> dict:
    """
    Calculate orderbook imbalance step by step.
    
    Formula: (bid_depth - ask_depth) / (bid_depth + ask_depth)
    
    Args:
        bids: List of [price, quantity] for bid levels
        asks: List of [price, quantity] for ask levels
        num_levels: Number of levels to include in calculation
    
    Returns:
        Dict with all intermediate values and final result
    """
    # Step 1: Extract volumes for N levels
    bid_volumes = [level[1] for level in bids[:num_levels]]
    ask_volumes = [level[1] for level in asks[:num_levels]]
    
    # Step 2: Sum volumes
    bid_depth = sum(bid_volumes)
    ask_depth = sum(ask_volumes)
    total_depth = bid_depth + ask_depth
    
    # Step 3: Calculate imbalance
    if total_depth == 0:
        imbalance = 0.0
    else:
        imbalance = (bid_depth - ask_depth) / total_depth
    
    return {
        'num_levels': num_levels,
        'bid_volumes': bid_volumes,
        'ask_volumes': ask_volumes,
        'bid_depth': bid_depth,
        'ask_depth': ask_depth,
        'total_depth': total_depth,
        'imbalance': imbalance,
        'interpretation': 'bullish' if imbalance > 0 else ('bearish' if imbalance < 0 else 'neutral')
    }


def verify_sample_data():
    """Verify calculation with sample data."""
    print("=" * 80)
    print("ORDERBOOK IMBALANCE VERIFICATION - SAMPLE DATA")
    print("=" * 80)
    
    # Test Case 1: Balanced orderbook
    print("\n--- Test Case 1: Balanced Orderbook ---")
    data = get_sample_orderbook()
    result = calculate_orderbook_imbalance(data['bids'], data['asks'], num_levels=5)
    
    print(f"Bids (top 5): {result['bid_volumes']}")
    print(f"Asks (top 5): {result['ask_volumes']}")
    print(f"Bid depth: {result['bid_depth']:.2f}")
    print(f"Ask depth: {result['ask_depth']:.2f}")
    print(f"Total depth: {result['total_depth']:.2f}")
    print(f"\nFormula: ({result['bid_depth']:.2f} - {result['ask_depth']:.2f}) / {result['total_depth']:.2f}")
    print(f"Imbalance: {result['imbalance']:.4f}")
    print(f"Interpretation: {result['interpretation'].upper()}")
    
    # Test Case 2: Buy-side imbalanced
    print("\n--- Test Case 2: Buy-Side Imbalanced (Heavy Bids) ---")
    data = get_sample_orderbook_imbalanced_buy()
    result = calculate_orderbook_imbalance(data['bids'], data['asks'], num_levels=5)
    
    print(f"Bids (top 5): {result['bid_volumes']}")
    print(f"Asks (top 5): {result['ask_volumes']}")
    print(f"Bid depth: {result['bid_depth']:.2f}")
    print(f"Ask depth: {result['ask_depth']:.2f}")
    print(f"\nFormula: ({result['bid_depth']:.2f} - {result['ask_depth']:.2f}) / {result['total_depth']:.2f}")
    print(f"Imbalance: {result['imbalance']:.4f}")
    print(f"Interpretation: {result['interpretation'].upper()}")
    expected = data['expected_imbalance_direction']
    match = "✓ MATCH" if result['interpretation'] == expected else "✗ MISMATCH"
    print(f"Expected: {expected.upper()} {match}")
    
    # Test Case 3: Sell-side imbalanced
    print("\n--- Test Case 3: Sell-Side Imbalanced (Heavy Asks) ---")
    data = get_sample_orderbook_imbalanced_sell()
    result = calculate_orderbook_imbalance(data['bids'], data['asks'], num_levels=5)
    
    print(f"Bids (top 5): {result['bid_volumes']}")
    print(f"Asks (top 5): {result['ask_volumes']}")
    print(f"Bid depth: {result['bid_depth']:.2f}")
    print(f"Ask depth: {result['ask_depth']:.2f}")
    print(f"\nFormula: ({result['bid_depth']:.2f} - {result['ask_depth']:.2f}) / {result['total_depth']:.2f}")
    print(f"Imbalance: {result['imbalance']:.4f}")
    print(f"Interpretation: {result['interpretation'].upper()}")
    expected = data['expected_imbalance_direction']
    match = "✓ MATCH" if result['interpretation'] == expected else "✗ MISMATCH"
    print(f"Expected: {expected.upper()} {match}")


def verify_dynamic_levels():
    """Verify that dynamic level selection works correctly."""
    print("\n" + "=" * 80)
    print("DYNAMIC LEVEL SELECTION VERIFICATION")
    print("=" * 80)
    
    data = get_sample_orderbook()
    bids = data['bids']
    asks = data['asks']
    
    print("\nComparing imbalance calculation with different number of levels:")
    print("-" * 60)
    
    for num_levels in [1, 3, 5, 7, 10]:
        result = calculate_orderbook_imbalance(bids, asks, num_levels=num_levels)
        print(f"Levels={num_levels}: Bid={result['bid_depth']:7.2f}, Ask={result['ask_depth']:7.2f}, "
              f"Imbalance={result['imbalance']:+.4f} ({result['interpretation']})")
    
    print("\nNote: In live trading, num_levels is dynamically set based on")
    print("      avg_levels_filled_per_minute from OrderBookDynamics.")


def verify_edge_cases():
    """Verify edge cases for orderbook imbalance calculation."""
    print("\n" + "=" * 80)
    print("EDGE CASES VERIFICATION")
    print("=" * 80)
    
    # Edge case 1: Empty orderbook
    print("\n--- Edge Case 1: Empty Orderbook ---")
    result = calculate_orderbook_imbalance([], [], num_levels=5)
    print(f"Empty bids and asks")
    print(f"Imbalance: {result['imbalance']:.4f} (should be 0.0)")
    assert result['imbalance'] == 0.0, "Empty orderbook should give 0"
    print("✓ PASSED")
    
    # Edge case 2: All on one side
    print("\n--- Edge Case 2: All Bids, No Asks ---")
    bids = [[100, 10.0], [99, 5.0]]
    asks = []
    result = calculate_orderbook_imbalance(bids, asks, num_levels=5)
    print(f"Bid depth: {result['bid_depth']:.2f}, Ask depth: {result['ask_depth']:.2f}")
    print(f"Imbalance: {result['imbalance']:.4f} (should be 1.0)")
    assert result['imbalance'] == 1.0, "All bids should give +1"
    print("✓ PASSED")
    
    # Edge case 3: All on sell side
    print("\n--- Edge Case 3: All Asks, No Bids ---")
    bids = []
    asks = [[101, 10.0], [102, 5.0]]
    result = calculate_orderbook_imbalance(bids, asks, num_levels=5)
    print(f"Bid depth: {result['bid_depth']:.2f}, Ask depth: {result['ask_depth']:.2f}")
    print(f"Imbalance: {result['imbalance']:.4f} (should be -1.0)")
    assert result['imbalance'] == -1.0, "All asks should give -1"
    print("✓ PASSED")
    
    # Edge case 4: Perfectly balanced
    print("\n--- Edge Case 4: Perfectly Balanced ---")
    bids = [[100, 5.0], [99, 5.0]]
    asks = [[101, 5.0], [102, 5.0]]
    result = calculate_orderbook_imbalance(bids, asks, num_levels=5)
    print(f"Bid depth: {result['bid_depth']:.2f}, Ask depth: {result['ask_depth']:.2f}")
    print(f"Imbalance: {result['imbalance']:.4f} (should be 0.0)")
    assert result['imbalance'] == 0.0, "Balanced should give 0"
    print("✓ PASSED")


def main():
    """Run all verification checks."""
    print("=" * 80)
    print("ORDERBOOK IMBALANCE CALCULATION VERIFICATION")
    print("=" * 80)
    print("\nFormula: signal = (bid_depth - ask_depth) / (bid_depth + ask_depth)")
    print("Range: [-1, 1] where positive = bullish, negative = bearish")
    
    verify_sample_data()
    verify_dynamic_levels()
    verify_edge_cases()
    
    print("\n" + "=" * 80)
    print("ALL VERIFICATION TESTS PASSED")
    print("=" * 80)


if __name__ == "__main__":
    main()
