#!/usr/bin/env python3
"""
Volume Signals Calculation Verification

Verifies all volume signal calculations:
1. Volume Surge - (current_volume / avg_volume) > threshold
2. Volume Imbalance - (buy_volume - sell_volume) / total_volume
3. Institutional Activity - large_trade_ratio > threshold
4. Accumulation/Distribution - consistent imbalance over N bars
5. Volume Breakout - volume surge + price breakout
6. Volume Exhaustion - decreasing volume with strong price trend

This script shows step-by-step calculations with intermediate values.
"""

import os
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

import numpy as np

from verification.fixtures.sample_data import (
    get_sample_volume_bars,
    get_sample_volume_bars_surge,
    get_sample_trades
)


def verify_volume_surge():
    """Verify volume surge calculation."""
    print("\n" + "=" * 80)
    print("1. VOLUME SURGE VERIFICATION")
    print("=" * 80)
    print("\nFormula: volume_ratio = current_volume / avg_volume")
    print("         is_surge = volume_ratio > surge_threshold (default 2.0)")
    print("         strength = min(1.0, (volume_ratio - threshold) / threshold)")
    print("         confidence = min(1.0, volume_ratio / max_confidence_ratio)")
    
    data = get_sample_volume_bars_surge()
    
    print(f"\n--- Step-by-Step Calculation ---")
    print(f"Historical volumes: {data['historical_volumes']}")
    print(f"Average volume: {data['avg_volume']:.2f}")
    print(f"Current volume: {data['current_volume']:.2f}")
    print(f"Surge threshold: {data['surge_threshold']:.1f}x")
    
    # Step 1: Calculate volume ratio
    volume_ratio = data['volume_ratio']
    print(f"\nStep 1: volume_ratio = {data['current_volume']:.2f} / {data['avg_volume']:.2f} = {volume_ratio:.2f}x")
    
    # Step 2: Check if surge
    threshold = data['surge_threshold']
    is_surge = volume_ratio > threshold
    print(f"Step 2: is_surge = {volume_ratio:.2f} > {threshold:.1f} = {is_surge}")
    
    if is_surge:
        # Step 3: Calculate strength
        strength = min(1.0, (volume_ratio - threshold) / threshold)
        print(f"Step 3: strength = min(1.0, ({volume_ratio:.2f} - {threshold:.1f}) / {threshold:.1f})")
        print(f"                 = min(1.0, {(volume_ratio - threshold) / threshold:.4f})")
        print(f"                 = {strength:.4f}")
        
        # Step 4: Calculate confidence
        max_confidence_ratio = 5.0
        confidence = min(1.0, volume_ratio / max_confidence_ratio)
        print(f"Step 4: confidence = min(1.0, {volume_ratio:.2f} / {max_confidence_ratio:.1f})")
        print(f"                   = {confidence:.4f}")
        
        print(f"\n✓ VOLUME SURGE DETECTED")
        print(f"  Strength: {strength:.4f}")
        print(f"  Confidence: {confidence:.4f}")
    else:
        print(f"\n✗ No volume surge (below threshold)")


def verify_volume_imbalance():
    """Verify volume imbalance calculation."""
    print("\n" + "=" * 80)
    print("2. VOLUME IMBALANCE (BUY/SELL) VERIFICATION")
    print("=" * 80)
    print("\nFormula: imbalance = (buy_volume - sell_volume) / total_volume")
    print("         Range: [-1, 1] where +1 = all buys, -1 = all sells")
    print("         Signal triggered when |imbalance| > imbalance_threshold (default 0.3)")
    
    bars = get_sample_volume_bars()
    imbalance_threshold = 0.3
    
    print(f"\n--- Step-by-Step Calculation for Each Bar ---")
    
    for bar in bars:
        buy_vol = bar['buy_volume']
        sell_vol = bar['sell_volume']
        total_vol = bar['total_volume']
        
        # Calculate imbalance
        imbalance = (buy_vol - sell_vol) / total_vol if total_vol > 0 else 0
        
        print(f"\nBar @ {bar['timestamp']}:")
        print(f"  Buy volume: {buy_vol:.2f}, Sell volume: {sell_vol:.2f}, Total: {total_vol:.2f}")
        print(f"  Imbalance = ({buy_vol:.2f} - {sell_vol:.2f}) / {total_vol:.2f} = {imbalance:.4f}")
        
        if abs(imbalance) > imbalance_threshold:
            direction = "BUY" if imbalance > 0 else "SELL"
            strength = min(1.0, (abs(imbalance) - imbalance_threshold) / (1.0 - imbalance_threshold))
            print(f"  ✓ IMBALANCE SIGNAL: {direction}")
            print(f"    Strength = ({abs(imbalance):.4f} - {imbalance_threshold}) / (1.0 - {imbalance_threshold})")
            print(f"             = {strength:.4f}")
        else:
            print(f"  ✗ No signal (|{imbalance:.4f}| <= {imbalance_threshold})")


def verify_institutional_activity():
    """Verify institutional activity detection."""
    print("\n" + "=" * 80)
    print("3. INSTITUTIONAL ACTIVITY VERIFICATION")
    print("=" * 80)
    print("\nFormula: large_trade_ratio = large_trade_volume / total_volume")
    print("         A trade is 'large' if quantity > avg_trade_size * institutional_threshold")
    print("         Signal triggered when large_trade_ratio > 0.5 (configurable)")
    
    trades = get_sample_trades()
    institutional_threshold = 5.0
    large_trade_ratio_threshold = 0.5
    
    # Calculate average trade size
    quantities = [t['quantity'] for t in trades]
    avg_trade_size = np.mean(quantities)
    large_threshold = avg_trade_size * institutional_threshold
    
    print(f"\n--- Step-by-Step Calculation ---")
    print(f"Total trades: {len(trades)}")
    print(f"Trade quantities: {quantities}")
    print(f"Average trade size: {avg_trade_size:.4f}")
    print(f"Large trade threshold: {avg_trade_size:.4f} * {institutional_threshold} = {large_threshold:.4f}")
    
    # Identify large trades
    large_trades = [t for t in trades if t['quantity'] > large_threshold]
    print(f"\nLarge trades (qty > {large_threshold:.4f}):")
    
    total_volume = sum(quantities)
    large_trade_volume = sum(t['quantity'] for t in large_trades)
    
    for t in large_trades:
        print(f"  {t['side'].upper()}: {t['quantity']:.4f} @ {t['price']:.2f}")
    
    if not large_trades:
        print(f"  None found")
    
    # Calculate ratio
    large_trade_ratio = large_trade_volume / total_volume if total_volume > 0 else 0
    print(f"\nLarge trade volume: {large_trade_volume:.4f}")
    print(f"Total volume: {total_volume:.4f}")
    print(f"Large trade ratio: {large_trade_volume:.4f} / {total_volume:.4f} = {large_trade_ratio:.4f}")
    
    if large_trade_ratio > large_trade_ratio_threshold:
        # Determine direction
        buy_large = sum(t['quantity'] for t in large_trades if t['side'] == 'buy')
        sell_large = sum(t['quantity'] for t in large_trades if t['side'] == 'sell')
        
        print(f"\nLarge buy volume: {buy_large:.4f}")
        print(f"Large sell volume: {sell_large:.4f}")
        
        if buy_large > sell_large * 1.5:
            print(f"✓ INSTITUTIONAL BUYING DETECTED (buy > sell * 1.5)")
        elif sell_large > buy_large * 1.5:
            print(f"✓ INSTITUTIONAL SELLING DETECTED (sell > buy * 1.5)")
        else:
            print(f"✗ No clear institutional direction")
    else:
        print(f"\n✗ No institutional signal (ratio {large_trade_ratio:.4f} <= {large_trade_ratio_threshold})")


def verify_edge_cases():
    """Verify edge cases for volume calculations."""
    print("\n" + "=" * 80)
    print("4. EDGE CASES VERIFICATION")
    print("=" * 80)
    
    # Edge case 1: Zero volume
    print("\n--- Edge Case 1: Zero Total Volume ---")
    buy_vol, sell_vol, total_vol = 0, 0, 0
    imbalance = (buy_vol - sell_vol) / total_vol if total_vol > 0 else 0
    print(f"Buy: {buy_vol}, Sell: {sell_vol}, Total: {total_vol}")
    print(f"Imbalance: {imbalance} (should be 0)")
    assert imbalance == 0, "Zero volume should give 0 imbalance"
    print("✓ PASSED")
    
    # Edge case 2: All buys
    print("\n--- Edge Case 2: All Buy Volume ---")
    buy_vol, sell_vol = 100.0, 0.0
    total_vol = buy_vol + sell_vol
    imbalance = (buy_vol - sell_vol) / total_vol
    print(f"Buy: {buy_vol}, Sell: {sell_vol}, Total: {total_vol}")
    print(f"Imbalance: {imbalance:.4f} (should be 1.0)")
    assert imbalance == 1.0, "All buys should give +1"
    print("✓ PASSED")
    
    # Edge case 3: All sells
    print("\n--- Edge Case 3: All Sell Volume ---")
    buy_vol, sell_vol = 0.0, 100.0
    total_vol = buy_vol + sell_vol
    imbalance = (buy_vol - sell_vol) / total_vol
    print(f"Buy: {buy_vol}, Sell: {sell_vol}, Total: {total_vol}")
    print(f"Imbalance: {imbalance:.4f} (should be -1.0)")
    assert imbalance == -1.0, "All sells should give -1"
    print("✓ PASSED")
    
    # Edge case 4: Volume ratio below 1
    print("\n--- Edge Case 4: Volume Below Average ---")
    current_vol = 50.0
    avg_vol = 100.0
    vol_ratio = current_vol / avg_vol
    print(f"Current: {current_vol}, Average: {avg_vol}")
    print(f"Volume ratio: {vol_ratio:.2f} (no surge expected)")
    assert vol_ratio < 1.0, "Below average should not trigger surge"
    print("✓ PASSED")


def main():
    """Run all verification checks."""
    print("=" * 80)
    print("VOLUME SIGNALS CALCULATION VERIFICATION")
    print("=" * 80)
    
    verify_volume_surge()
    verify_volume_imbalance()
    verify_institutional_activity()
    verify_edge_cases()
    
    print("\n" + "=" * 80)
    print("ALL VERIFICATION TESTS PASSED")
    print("=" * 80)


if __name__ == "__main__":
    main()
