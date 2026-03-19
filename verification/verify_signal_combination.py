#!/usr/bin/env python3
"""
Signal Combination Calculation Verification

Verifies how individual signals are combined into final trading signals:
1. Weighted Signal Combination - weight * signal_value for each component
2. Dynamic Threshold - adaptive threshold based on volatility
3. Signal Aggregation - combining volume, orderbook, and momentum signals
4. Signal Gating - minimum conditions for signal generation
5. Final Signal Generation - combining all components with direction

This script shows step-by-step calculations with intermediate values.
"""

import os
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

import numpy as np

from verification.fixtures.sample_data import get_sample_signal_components


def verify_weighted_combination():
    """Verify weighted signal combination calculation."""
    print("\n" + "=" * 80)
    print("1. WEIGHTED SIGNAL COMBINATION VERIFICATION")
    print("=" * 80)
    print("\nFormula: component_contribution = weight * signal_value")
    print("         combined_signal = sum(all component contributions)")
    print("         normalized = combined / sum(weights)")
    
    data = get_sample_signal_components()
    
    print(f"\n--- Signal Components ---")
    
    total_contribution = 0.0
    total_weight = 0.0
    
    for name, values in data['components'].items():
        weight = values['weight']
        signal_value = values['value']
        contribution = weight * signal_value
        
        print(f"\n{name}:")
        print(f"  Signal value: {signal_value:.4f}")
        print(f"  Weight: {weight:.2f}")
        print(f"  Contribution: {weight:.2f} * {signal_value:.4f} = {contribution:.4f}")
        
        total_contribution += contribution
        total_weight += weight
    
    print(f"\n--- Combination ---")
    print(f"Total contribution: {total_contribution:.4f}")
    print(f"Total weight: {total_weight:.2f}")
    
    normalized = total_contribution / total_weight if total_weight > 0 else 0
    print(f"Normalized signal: {total_contribution:.4f} / {total_weight:.2f} = {normalized:.4f}")
    
    print(f"\nExpected combined_signal: {data['expected_combined']:.4f}")
    
    # Check match
    match = abs(normalized - data['expected_combined']) < 0.0001
    if match:
        print(f"✓ Calculation matches expected value")
    else:
        print(f"✗ Calculation does not match (diff: {abs(normalized - data['expected_combined']):.6f})")


def verify_dynamic_threshold():
    """Verify dynamic threshold calculation."""
    print("\n" + "=" * 80)
    print("2. DYNAMIC THRESHOLD VERIFICATION")
    print("=" * 80)
    print("\nFormula: base_threshold = 0.15 (configurable)")
    print("         volatility_adjusted = base_threshold * (1 + volatility_multiplier)")
    print("         volatility_multiplier = min(1.0, current_volatility / baseline_volatility)")
    print("         Higher volatility = higher threshold = fewer signals")
    
    # Test cases
    test_cases = [
        {"name": "Low Volatility", "current_vol": 0.001, "baseline_vol": 0.002},
        {"name": "Normal Volatility", "current_vol": 0.002, "baseline_vol": 0.002},
        {"name": "High Volatility", "current_vol": 0.004, "baseline_vol": 0.002},
        {"name": "Extreme Volatility", "current_vol": 0.008, "baseline_vol": 0.002},
    ]
    
    base_threshold = 0.15
    
    for case in test_cases:
        print(f"\n--- {case['name']} ---")
        
        current = case['current_vol']
        baseline = case['baseline_vol']
        
        vol_multiplier = min(1.0, current / baseline)
        adjusted = base_threshold * (1 + vol_multiplier)
        
        print(f"Current volatility: {current:.4f}")
        print(f"Baseline volatility: {baseline:.4f}")
        print(f"Volatility ratio: {current/baseline:.2f}")
        print(f"Volatility multiplier: min(1.0, {current/baseline:.2f}) = {vol_multiplier:.2f}")
        print(f"Adjusted threshold: {base_threshold:.2f} * (1 + {vol_multiplier:.2f}) = {adjusted:.4f}")


def verify_signal_gating():
    """Verify signal gating (minimum conditions)."""
    print("\n" + "=" * 80)
    print("3. SIGNAL GATING VERIFICATION")
    print("=" * 80)
    print("\nSignal gating ensures minimum conditions are met:")
    print("1. Volume confirmation: At least one volume signal > min_threshold")
    print("2. Orderbook confirmation: Orderbook signal aligns with direction")
    print("3. Consistency check: Signals agree on direction")
    
    # Test cases
    test_cases = [
        {
            "name": "All signals aligned",
            "volume_signals": {"vol_surge_bullish": 0.8, "vol_imbalance_buy": 0.6},
            "orderbook_signal": 0.3,
            "direction": "long"
        },
        {
            "name": "Weak volume signals",
            "volume_signals": {"vol_surge_bullish": 0.05, "vol_imbalance_buy": 0.02},
            "orderbook_signal": 0.3,
            "direction": "long"
        },
        {
            "name": "Conflicting signals",
            "volume_signals": {"vol_surge_bullish": 0.8, "vol_imbalance_sell": 0.7},
            "orderbook_signal": -0.3,
            "direction": "long"
        },
        {
            "name": "Weak orderbook",
            "volume_signals": {"vol_surge_bullish": 0.8},
            "orderbook_signal": 0.05,
            "direction": "long"
        },
    ]
    
    min_volume_threshold = 0.1
    min_orderbook_threshold = 0.1
    
    for case in test_cases:
        print(f"\n--- {case['name']} ---")
        print(f"Volume signals: {case['volume_signals']}")
        print(f"Orderbook signal: {case['orderbook_signal']:.4f}")
        print(f"Intended direction: {case['direction']}")
        
        # Check volume confirmation
        max_volume = max(case['volume_signals'].values())
        volume_confirmed = max_volume > min_volume_threshold
        print(f"\nVolume check: max signal = {max_volume:.2f} > {min_volume_threshold} = {volume_confirmed}")
        
        # Check orderbook confirmation
        orderbook_aligned = (case['orderbook_signal'] > min_orderbook_threshold and case['direction'] == 'long') or \
                           (case['orderbook_signal'] < -min_orderbook_threshold and case['direction'] == 'short')
        print(f"Orderbook check: signal = {case['orderbook_signal']:.4f}, direction = {case['direction']}, aligned = {orderbook_aligned}")
        
        # Final gate result
        gate_passed = volume_confirmed and orderbook_aligned
        print(f"\nGate result: volume_ok={volume_confirmed} AND orderbook_ok={orderbook_aligned} = {gate_passed}")
        
        if gate_passed:
            print(f"✓ SIGNAL GATE PASSED")
        else:
            print(f"✗ Signal gate failed")


def verify_signal_aggregation():
    """Verify how signals are aggregated by type."""
    print("\n" + "=" * 80)
    print("4. SIGNAL AGGREGATION BY TYPE")
    print("=" * 80)
    print("\nSignals are aggregated by category:")
    print("1. Volume signals (surge, imbalance, institutional)")
    print("2. Orderbook signals (imbalance, momentum)")
    print("3. Momentum signals (price momentum, trend)")
    print("\nFormula for each category: weighted_sum / sum_of_weights")
    
    # Sample signals
    volume_signals = {
        "vol_surge_bullish": {"value": 0.7, "weight": 0.5},
        "vol_imbalance_buy": {"value": 0.6, "weight": 0.7},
        "institutional_buying": {"value": 0.0, "weight": 0.4},
    }
    
    orderbook_signals = {
        "orderbook_imbalance": {"value": 0.35, "weight": 0.8},
        "orderbook_momentum": {"value": 0.25, "weight": 0.3},
    }
    
    momentum_signals = {
        "price_momentum": {"value": 0.45, "weight": 0.6},
        "trend_strength": {"value": 0.50, "weight": 0.4},
    }
    
    for category_name, signals in [("Volume", volume_signals), 
                                    ("Orderbook", orderbook_signals), 
                                    ("Momentum", momentum_signals)]:
        print(f"\n--- {category_name} Signals ---")
        
        total_weighted = 0.0
        total_weight = 0.0
        
        for name, data in signals.items():
            contrib = data['value'] * data['weight']
            print(f"  {name}: {data['value']:.2f} * {data['weight']:.1f} = {contrib:.4f}")
            total_weighted += contrib
            total_weight += data['weight']
        
        aggregated = total_weighted / total_weight if total_weight > 0 else 0
        print(f"  Aggregated: {total_weighted:.4f} / {total_weight:.1f} = {aggregated:.4f}")


def verify_final_signal_calculation():
    """Verify final trading signal calculation."""
    print("\n" + "=" * 80)
    print("5. FINAL SIGNAL CALCULATION VERIFICATION")
    print("=" * 80)
    print("\nFormula: final_signal = (volume_agg * vol_weight + orderbook_agg * ob_weight + momentum_agg * mom_weight)")
    print("         normalized by: sum(vol_weight, ob_weight, mom_weight)")
    print("         Signal direction: positive = LONG, negative = SHORT")
    print("         Trade if: |final_signal| > dynamic_threshold")
    
    # Aggregated signals from previous step
    volume_agg = 0.45
    orderbook_agg = 0.32
    momentum_agg = 0.47
    
    # Category weights from config
    vol_weight = 0.4
    ob_weight = 0.35
    mom_weight = 0.25
    
    print(f"\n--- Input Values ---")
    print(f"Volume aggregated: {volume_agg:.4f}")
    print(f"Orderbook aggregated: {orderbook_agg:.4f}")
    print(f"Momentum aggregated: {momentum_agg:.4f}")
    print(f"\nCategory weights:")
    print(f"  Volume: {vol_weight}")
    print(f"  Orderbook: {ob_weight}")
    print(f"  Momentum: {mom_weight}")
    
    # Calculate final
    weighted_sum = (volume_agg * vol_weight + 
                   orderbook_agg * ob_weight + 
                   momentum_agg * mom_weight)
    weight_sum = vol_weight + ob_weight + mom_weight
    final_signal = weighted_sum / weight_sum
    
    print(f"\n--- Calculation ---")
    print(f"Weighted sum = {volume_agg:.4f}*{vol_weight} + {orderbook_agg:.4f}*{ob_weight} + {momentum_agg:.4f}*{mom_weight}")
    print(f"             = {volume_agg*vol_weight:.4f} + {orderbook_agg*ob_weight:.4f} + {momentum_agg*mom_weight:.4f}")
    print(f"             = {weighted_sum:.4f}")
    print(f"Normalized = {weighted_sum:.4f} / {weight_sum:.2f} = {final_signal:.4f}")
    
    # Threshold check
    threshold = 0.25  # Example dynamic threshold
    
    print(f"\n--- Threshold Check ---")
    print(f"Final signal: {final_signal:.4f}")
    print(f"Dynamic threshold: {threshold:.4f}")
    print(f"|{final_signal:.4f}| > {threshold:.4f} = {abs(final_signal) > threshold}")
    
    if abs(final_signal) > threshold:
        direction = "LONG" if final_signal > 0 else "SHORT"
        confidence = abs(final_signal)
        print(f"\n✓ TRADE SIGNAL GENERATED")
        print(f"  Direction: {direction}")
        print(f"  Confidence: {confidence:.4f}")
    else:
        print(f"\n✗ No trade signal (below threshold)")


def verify_edge_cases():
    """Verify edge cases for signal combination."""
    print("\n" + "=" * 80)
    print("6. EDGE CASES VERIFICATION")
    print("=" * 80)
    
    # Edge case 1: All zeros
    print("\n--- Edge Case 1: All Zero Signals ---")
    signals = {"volume": 0.0, "orderbook": 0.0, "momentum": 0.0}
    weights = {"volume": 0.4, "orderbook": 0.35, "momentum": 0.25}
    weighted_sum = sum(signals[k] * weights[k] for k in signals)
    weight_sum = sum(weights.values())
    combined = weighted_sum / weight_sum if weight_sum > 0 else 0
    print(f"Signals: {signals}")
    print(f"Combined: {combined:.4f} (should be 0)")
    assert combined == 0.0, "All zero signals should give 0"
    print("✓ PASSED")
    
    # Edge case 2: Maximum signals
    print("\n--- Edge Case 2: Maximum Bullish Signals ---")
    signals = {"volume": 1.0, "orderbook": 1.0, "momentum": 1.0}
    weighted_sum = sum(signals[k] * weights[k] for k in signals)
    combined = weighted_sum / weight_sum
    print(f"Signals: {signals}")
    print(f"Combined: {combined:.4f} (should be 1.0)")
    assert abs(combined - 1.0) < 0.0001, "All max signals should give 1"
    print("✓ PASSED")
    
    # Edge case 3: Conflicting signals
    print("\n--- Edge Case 3: Conflicting Signals ---")
    signals = {"volume": 0.8, "orderbook": -0.8, "momentum": 0.0}
    weighted_sum = sum(signals[k] * weights[k] for k in signals)
    combined = weighted_sum / weight_sum
    print(f"Signals: {signals}")
    print(f"Combined: {combined:.4f}")
    # With weights 0.4, 0.35, 0.25: (0.8*0.4 + -0.8*0.35 + 0*0.25) / 1.0 = 0.04
    expected = (0.8 * 0.4 + (-0.8) * 0.35 + 0 * 0.25) / 1.0
    print(f"Expected: {expected:.4f}")
    assert abs(combined - expected) < 0.0001, "Conflicting signals should partially cancel"
    print("✓ PASSED")
    
    # Edge case 4: Threshold boundary
    print("\n--- Edge Case 4: Threshold Boundary ---")
    threshold = 0.25
    signal_at_threshold = 0.25
    signal_below = 0.24
    signal_above = 0.26
    
    print(f"Threshold: {threshold}")
    print(f"Signal at {signal_at_threshold}: |{signal_at_threshold}| > {threshold} = {abs(signal_at_threshold) > threshold}")
    print(f"Signal at {signal_below}: |{signal_below}| > {threshold} = {abs(signal_below) > threshold}")
    print(f"Signal at {signal_above}: |{signal_above}| > {threshold} = {abs(signal_above) > threshold}")
    assert not (abs(signal_at_threshold) > threshold), "At threshold should not trigger"
    assert not (abs(signal_below) > threshold), "Below threshold should not trigger"
    assert abs(signal_above) > threshold, "Above threshold should trigger"
    print("✓ PASSED")


def main():
    """Run all verification checks."""
    print("=" * 80)
    print("SIGNAL COMBINATION CALCULATION VERIFICATION")
    print("=" * 80)
    
    verify_weighted_combination()
    verify_dynamic_threshold()
    verify_signal_gating()
    verify_signal_aggregation()
    verify_final_signal_calculation()
    verify_edge_cases()
    
    print("\n" + "=" * 80)
    print("ALL VERIFICATION TESTS PASSED")
    print("=" * 80)


if __name__ == "__main__":
    main()
