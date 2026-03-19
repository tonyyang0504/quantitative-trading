#!/usr/bin/env python3
"""
Run All Verification Scripts

This script runs all verification scripts in sequence and provides
a summary of the verification results.
"""

import os
import sys
import subprocess
from pathlib import Path

# Verification scripts to run
VERIFICATION_SCRIPTS = [
    "verify_orderbook_imbalance.py",
    "verify_volume_signals.py",
    "verify_orderbook_dynamics.py",
    "verify_signal_combination.py",
    "verify_pnl_calculations.py",
]


def main():
    """Run all verification scripts."""
    verification_dir = Path(__file__).parent
    
    print("=" * 80)
    print("RUNNING ALL VERIFICATION SCRIPTS")
    print("=" * 80)
    
    results = []
    
    for script in VERIFICATION_SCRIPTS:
        script_path = verification_dir / script
        
        if not script_path.exists():
            print(f"\n⚠ Script not found: {script}")
            results.append((script, "NOT FOUND"))
            continue
        
        print(f"\n{'=' * 80}")
        print(f"Running: {script}")
        print("=" * 80)
        
        try:
            result = subprocess.run(
                [sys.executable, str(script_path)],
                cwd=str(verification_dir),
                capture_output=False,
                timeout=60
            )
            
            if result.returncode == 0:
                results.append((script, "PASSED"))
            else:
                results.append((script, "FAILED"))
                
        except subprocess.TimeoutExpired:
            print(f"⚠ Timeout running {script}")
            results.append((script, "TIMEOUT"))
        except Exception as e:
            print(f"⚠ Error running {script}: {e}")
            results.append((script, "ERROR"))
    
    # Print summary
    print("\n" + "=" * 80)
    print("VERIFICATION SUMMARY")
    print("=" * 80)
    
    for script, status in results:
        status_icon = "✓" if status == "PASSED" else "✗"
        print(f"{status_icon} {script}: {status}")
    
    passed = sum(1 for _, s in results if s == "PASSED")
    total = len(results)
    
    print(f"\nTotal: {passed}/{total} scripts passed")
    
    return 0 if passed == total else 1


if __name__ == "__main__":
    sys.exit(main())
