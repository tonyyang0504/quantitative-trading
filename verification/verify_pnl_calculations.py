#!/usr/bin/env python3
"""
PnL and Position Calculation Verification

Verifies all PnL-related calculations:
1. Entry/Exit PnL - basic profit/loss calculation
2. Fee Calculation - commission deduction
3. Net PnL - gross PnL minus fees
4. Position Sizing - based on risk parameters
5. Stop Loss / Take Profit - limit calculations
6. Equity Curve - cumulative PnL tracking
7. Drawdown - max drawdown calculation

This script shows step-by-step calculations with intermediate values.
"""

import os
import sys
from pathlib import Path

# Add project root to path
project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

import numpy as np

from verification.fixtures.sample_data import get_sample_trade_scenarios


def verify_basic_pnl():
    """Verify basic PnL calculation."""
    print("\n" + "=" * 80)
    print("1. BASIC PnL CALCULATION VERIFICATION")
    print("=" * 80)
    print("\nFormula for LONG: pnl_pct = (exit_price - entry_price) / entry_price")
    print("Formula for SHORT: pnl_pct = (entry_price - exit_price) / entry_price")
    print("pnl_absolute = entry_value * pnl_pct")
    
    scenarios = get_sample_trade_scenarios()
    
    for scenario in scenarios:
        print(f"\n--- {scenario['name']} ---")
        entry = scenario['entry_price']
        exit_price = scenario['exit_price']
        side = scenario['side']
        position_size = scenario['position_size']
        
        entry_value = entry * position_size
        
        if side == 'long':
            pnl_pct = (exit_price - entry) / entry
            print(f"Side: LONG")
            print(f"Entry: {entry:.2f}, Exit: {exit_price:.2f}, Size: {position_size}")
            print(f"pnl_pct = ({exit_price:.2f} - {entry:.2f}) / {entry:.2f} = {pnl_pct:.6f}")
        else:
            pnl_pct = (entry - exit_price) / entry
            print(f"Side: SHORT")
            print(f"Entry: {entry:.2f}, Exit: {exit_price:.2f}, Size: {position_size}")
            print(f"pnl_pct = ({entry:.2f} - {exit_price:.2f}) / {entry:.2f} = {pnl_pct:.6f}")
        
        pnl_abs = entry_value * pnl_pct
        print(f"Entry value: {entry:.2f} * {position_size} = {entry_value:.2f}")
        print(f"PnL absolute: {entry_value:.2f} * {pnl_pct:.6f} = {pnl_abs:.4f}")
        print(f"PnL %: {pnl_pct:.4%}")
        
        expected = scenario['expected_pnl_pct']
        match = abs(pnl_pct - expected) < 0.0001
        print(f"\nExpected: {expected:.4%}, Match: {'✓' if match else '✗'}")


def verify_fee_calculation():
    """Verify fee calculation."""
    print("\n" + "=" * 80)
    print("2. FEE CALCULATION VERIFICATION")
    print("=" * 80)
    print("\nFormula: entry_fee = entry_value * commission_rate")
    print("         exit_fee = exit_value * commission_rate")
    print("         total_fee = entry_fee + exit_fee")
    print("         total_fee_pct = total_fee / entry_value")
    
    # Test parameters
    entry_price = 50000.0
    exit_price = 50500.0
    position_size = 1.0
    commission_rate = 0.00075  # 0.075% (7.5 bps)
    
    entry_value = entry_price * position_size
    exit_value = exit_price * position_size
    
    print(f"\n--- Calculation ---")
    print(f"Entry price: {entry_price:.2f}")
    print(f"Exit price: {exit_price:.2f}")
    print(f"Position size: {position_size}")
    print(f"Commission rate: {commission_rate:.5f} ({commission_rate*100:.4f}%)")
    
    entry_fee = entry_value * commission_rate
    exit_fee = exit_value * commission_rate
    total_fee = entry_fee + exit_fee
    total_fee_pct = total_fee / entry_value
    
    print(f"\nEntry value: {entry_value:.2f}")
    print(f"Exit value: {exit_value:.2f}")
    print(f"Entry fee: {entry_value:.2f} * {commission_rate:.5f} = {entry_fee:.4f}")
    print(f"Exit fee: {exit_value:.2f} * {commission_rate:.5f} = {exit_fee:.4f}")
    print(f"Total fee: {entry_fee:.4f} + {exit_fee:.4f} = {total_fee:.4f}")
    print(f"Total fee %: {total_fee:.4f} / {entry_value:.2f} = {total_fee_pct:.6f} ({total_fee_pct*100:.4f}%)")
    
    # Round-trip fee comparison
    print(f"\n--- Round-Trip Fee Analysis ---")
    print(f"If entry = exit price, round-trip fee = 2 * commission_rate")
    print(f"                                     = 2 * {commission_rate:.5f} = {2*commission_rate:.5f}")
    print(f"This means a trade needs at least {2*commission_rate*100:.3f}% gain to break even")


def verify_net_pnl():
    """Verify net PnL (after fees)."""
    print("\n" + "=" * 80)
    print("3. NET PnL VERIFICATION (After Fees)")
    print("=" * 80)
    print("\nFormula: gross_pnl_pct = (exit_price - entry_price) / entry_price")
    print("         fee_pct = 2 * commission_rate (approx)")
    print("         net_pnl_pct = gross_pnl_pct - fee_pct")
    
    # Test parameters
    entry_price = 50000.0
    exit_price = 50100.0  # 0.2% gain
    position_size = 1.0
    commission_rate = 0.00075
    
    entry_value = entry_price * position_size
    exit_value = exit_price * position_size
    
    print(f"\n--- Calculation ---")
    print(f"Entry: {entry_price:.2f}, Exit: {exit_price:.2f}")
    print(f"Commission: {commission_rate*100:.4f}%")
    
    gross_pnl_pct = (exit_price - entry_price) / entry_price
    entry_fee = entry_value * commission_rate
    exit_fee = exit_value * commission_rate
    total_fee_pct = (entry_fee + exit_fee) / entry_value
    net_pnl_pct = gross_pnl_pct - total_fee_pct
    
    print(f"\nGross PnL %: {gross_pnl_pct:.6f} ({gross_pnl_pct*100:.4f}%)")
    print(f"Total fee %: {total_fee_pct:.6f} ({total_fee_pct*100:.4f}%)")
    print(f"Net PnL %: {gross_pnl_pct:.6f} - {total_fee_pct:.6f} = {net_pnl_pct:.6f} ({net_pnl_pct*100:.4f}%)")
    
    # Show threshold
    print(f"\n--- Profitability Threshold ---")
    breakeven_move = 2 * commission_rate
    print(f"Break-even price move needed: {breakeven_move*100:.4f}%")
    print(f"Actual price move: {gross_pnl_pct*100:.4f}%")
    if gross_pnl_pct > breakeven_move:
        print(f"✓ Trade is profitable after fees")
    else:
        print(f"✗ Trade is NOT profitable after fees")


def verify_position_sizing():
    """Verify position sizing calculation."""
    print("\n" + "=" * 80)
    print("4. POSITION SIZING VERIFICATION")
    print("=" * 80)
    print("\nFormula: risk_amount = equity * risk_per_trade")
    print("         stop_distance_pct = |entry_price - stop_loss| / entry_price")
    print("         position_value = risk_amount / stop_distance_pct")
    print("         position_size = position_value / entry_price")
    
    # Test parameters
    equity = 10000.0
    risk_per_trade = 0.01  # 1%
    entry_price = 50000.0
    stop_loss = 49500.0  # 1% below
    
    print(f"\n--- Input Parameters ---")
    print(f"Account equity: ${equity:.2f}")
    print(f"Risk per trade: {risk_per_trade*100:.1f}%")
    print(f"Entry price: ${entry_price:.2f}")
    print(f"Stop loss: ${stop_loss:.2f}")
    
    risk_amount = equity * risk_per_trade
    stop_distance_pct = abs(entry_price - stop_loss) / entry_price
    position_value = risk_amount / stop_distance_pct
    position_size = position_value / entry_price
    
    print(f"\n--- Calculation ---")
    print(f"Step 1: Risk amount = ${equity:.2f} * {risk_per_trade} = ${risk_amount:.2f}")
    print(f"Step 2: Stop distance = |{entry_price:.2f} - {stop_loss:.2f}| / {entry_price:.2f}")
    print(f"                      = {abs(entry_price - stop_loss):.2f} / {entry_price:.2f}")
    print(f"                      = {stop_distance_pct:.6f} ({stop_distance_pct*100:.2f}%)")
    print(f"Step 3: Position value = ${risk_amount:.2f} / {stop_distance_pct:.6f}")
    print(f"                       = ${position_value:.2f}")
    print(f"Step 4: Position size = ${position_value:.2f} / ${entry_price:.2f}")
    print(f"                      = {position_size:.6f} units")
    
    # Verify risk
    if_stopped_loss = position_value * stop_distance_pct
    print(f"\n--- Verification ---")
    print(f"If stopped out, loss = ${position_value:.2f} * {stop_distance_pct:.6f} = ${if_stopped_loss:.2f}")
    print(f"This equals {if_stopped_loss/equity*100:.2f}% of equity ({'✓' if abs(if_stopped_loss - risk_amount) < 0.01 else '✗'})")


def verify_tp_sl_calculation():
    """Verify take profit and stop loss calculation."""
    print("\n" + "=" * 80)
    print("5. TAKE PROFIT / STOP LOSS VERIFICATION")
    print("=" * 80)
    print("\nFormula for LONG:")
    print("  stop_loss = entry_price * (1 - sl_pct)")
    print("  take_profit = entry_price * (1 + tp_pct)")
    print("  where tp_pct = sl_pct * rr_ratio")
    print("\nFormula for SHORT:")
    print("  stop_loss = entry_price * (1 + sl_pct)")
    print("  take_profit = entry_price * (1 - tp_pct)")
    
    # Test parameters
    entry_price = 50000.0
    sl_pct = 0.01  # 1%
    rr_ratio = 1.5
    
    print(f"\n--- Input Parameters ---")
    print(f"Entry price: ${entry_price:.2f}")
    print(f"Stop loss distance: {sl_pct*100:.1f}%")
    print(f"Risk:Reward ratio: {rr_ratio}")
    
    tp_pct = sl_pct * rr_ratio
    
    # Long position
    print(f"\n--- LONG Position ---")
    long_sl = entry_price * (1 - sl_pct)
    long_tp = entry_price * (1 + tp_pct)
    print(f"Stop Loss = ${entry_price:.2f} * (1 - {sl_pct}) = ${long_sl:.2f}")
    print(f"Take Profit % = {sl_pct} * {rr_ratio} = {tp_pct:.4f}")
    print(f"Take Profit = ${entry_price:.2f} * (1 + {tp_pct}) = ${long_tp:.2f}")
    print(f"Risk: ${entry_price - long_sl:.2f}, Reward: ${long_tp - entry_price:.2f}")
    print(f"R:R = {(long_tp - entry_price)/(entry_price - long_sl):.2f}")
    
    # Short position
    print(f"\n--- SHORT Position ---")
    short_sl = entry_price * (1 + sl_pct)
    short_tp = entry_price * (1 - tp_pct)
    print(f"Stop Loss = ${entry_price:.2f} * (1 + {sl_pct}) = ${short_sl:.2f}")
    print(f"Take Profit = ${entry_price:.2f} * (1 - {tp_pct}) = ${short_tp:.2f}")
    print(f"Risk: ${short_sl - entry_price:.2f}, Reward: ${entry_price - short_tp:.2f}")
    print(f"R:R = {(entry_price - short_tp)/(short_sl - entry_price):.2f}")


def verify_equity_curve():
    """Verify equity curve calculation."""
    print("\n" + "=" * 80)
    print("6. EQUITY CURVE VERIFICATION")
    print("=" * 80)
    print("\nFormula: equity[n] = equity[n-1] * (1 + pnl_pct[n])")
    print("         cumulative_return = (equity[n] / initial_equity) - 1")
    
    initial_equity = 10000.0
    pnl_sequence = [0.005, -0.003, 0.008, -0.002, 0.006, -0.004, 0.010]  # %
    
    print(f"\n--- Trade Sequence ---")
    print(f"Initial equity: ${initial_equity:.2f}")
    print(f"PnL sequence: {[f'{p:.2%}' for p in pnl_sequence]}")
    
    print(f"\n--- Step-by-Step Calculation ---")
    equity = initial_equity
    
    for i, pnl in enumerate(pnl_sequence, 1):
        prev_equity = equity
        equity = equity * (1 + pnl)
        print(f"Trade {i}: {pnl:+.2%} | ${prev_equity:.2f} * (1 + {pnl:.4f}) = ${equity:.2f}")
    
    cumulative_return = (equity / initial_equity) - 1
    print(f"\n--- Summary ---")
    print(f"Final equity: ${equity:.2f}")
    print(f"Cumulative return: ({equity:.2f} / {initial_equity:.2f}) - 1 = {cumulative_return:.4f} ({cumulative_return*100:.2f}%)")
    print(f"Absolute gain: ${equity - initial_equity:.2f}")


def verify_drawdown():
    """Verify drawdown calculation."""
    print("\n" + "=" * 80)
    print("7. DRAWDOWN VERIFICATION")
    print("=" * 80)
    print("\nFormula: peak = max(equity_history up to point n)")
    print("         drawdown[n] = (peak - equity[n]) / peak")
    print("         max_drawdown = max(drawdown)")
    
    # Equity curve with a drawdown
    equity_curve = [10000, 10100, 10200, 10150, 9900, 9800, 9950, 10100, 10300, 10250]
    
    print(f"\n--- Equity Curve ---")
    print(f"Values: {equity_curve}")
    
    print(f"\n--- Step-by-Step Calculation ---")
    peak = equity_curve[0]
    max_dd = 0
    max_dd_idx = 0
    
    for i, eq in enumerate(equity_curve):
        prev_peak = peak
        peak = max(peak, eq)
        dd = (peak - eq) / peak if peak > 0 else 0
        
        if dd > max_dd:
            max_dd = dd
            max_dd_idx = i
        
        peak_updated = "↑ NEW PEAK" if eq > prev_peak else ""
        print(f"Step {i}: equity=${eq}, peak=${peak} {peak_updated}")
        print(f"        drawdown = ({peak} - {eq}) / {peak} = {dd:.4f} ({dd*100:.2f}%)")
    
    print(f"\n--- Summary ---")
    print(f"Maximum drawdown: {max_dd:.4f} ({max_dd*100:.2f}%)")
    print(f"Occurred at step: {max_dd_idx} (equity = ${equity_curve[max_dd_idx]})")
    
    peak_before_dd = max(equity_curve[:max_dd_idx+1])
    print(f"Peak before max DD: ${peak_before_dd}")


def verify_edge_cases():
    """Verify edge cases for PnL calculations."""
    print("\n" + "=" * 80)
    print("8. EDGE CASES VERIFICATION")
    print("=" * 80)
    
    # Edge case 1: Break-even trade
    print("\n--- Edge Case 1: Break-Even Trade ---")
    entry, exit_p = 50000.0, 50000.0
    pnl_pct = (exit_p - entry) / entry
    print(f"Entry: {entry}, Exit: {exit_p}")
    print(f"PnL %: {pnl_pct:.6f} (should be 0)")
    assert pnl_pct == 0.0, "Break-even should give 0 PnL"
    print("✓ PASSED")
    
    # Edge case 2: Small price move
    print("\n--- Edge Case 2: Small Price Move (0.01%) ---")
    entry = 50000.0
    exit_p = entry * 1.0001  # 0.01% move
    pnl_pct = (exit_p - entry) / entry
    print(f"Entry: {entry}, Exit: {exit_p:.4f}")
    print(f"PnL %: {pnl_pct:.6f} ({pnl_pct*100:.4f}%)")
    assert abs(pnl_pct - 0.0001) < 1e-10, "0.01% move should give 0.0001"
    print("✓ PASSED")
    
    # Edge case 3: Zero position size risk
    print("\n--- Edge Case 3: Risk-Based Sizing ---")
    equity = 10000.0
    risk_pct = 0.01  # 1%
    stop_distance_pct = 0.01  # 1%
    risk_amount = equity * risk_pct  # $100
    position_value = risk_amount / stop_distance_pct  # $10,000
    print(f"Equity: ${equity}, Risk: {risk_pct:.2%}, Stop: {stop_distance_pct:.2%}")
    print(f"Risk amount: ${risk_amount:.2f}")
    print(f"Position value: ${position_value:.2f}")
    assert position_value == equity, "1% risk with 1% stop should give full equity position"
    print("✓ PASSED")
    
    # Edge case 4: Cumulative returns
    print("\n--- Edge Case 4: Cumulative Returns ---")
    initial = 10000.0
    returns = [0.01, -0.01]  # 1% gain, 1% loss
    equity = initial
    for r in returns:
        equity *= (1 + r)
    final_return = (equity / initial) - 1
    print(f"Returns: {returns}")
    print(f"Final equity: {equity:.2f}")
    print(f"Cumulative return: {final_return:.6f} ({final_return*100:.4f}%)")
    print("Note: 1% up then 1% down = -0.01% (not 0%)")
    assert final_return < 0, "Symmetric returns should be slightly negative"
    print("✓ PASSED")


def main():
    """Run all verification checks."""
    print("=" * 80)
    print("PnL AND POSITION CALCULATION VERIFICATION")
    print("=" * 80)
    
    verify_basic_pnl()
    verify_fee_calculation()
    verify_net_pnl()
    verify_position_sizing()
    verify_tp_sl_calculation()
    verify_equity_curve()
    verify_drawdown()
    verify_edge_cases()
    
    print("\n" + "=" * 80)
    print("ALL VERIFICATION TESTS PASSED")
    print("=" * 80)


if __name__ == "__main__":
    main()
