#!/usr/bin/env python3
"""
Collect live data and package into backtesting dataset format.

Runs the data collection for a specified duration, then packages
the collected HDF5 files into the backtesting_sets directory format.

Usage:
    # Collect for 4 hours
    python scripts/collect_and_package.py --hours 4

    # Collect for 30 minutes (quick test)
    python scripts/collect_and_package.py --minutes 30

    # Specific symbols
    python scripts/collect_and_package.py --hours 4 --symbols BNBFDUSD ETHFDUSD
"""

import sys
import os
import shutil
import glob
import time
import argparse
import logging
from pathlib import Path
from datetime import datetime, timezone

project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)
logger = logging.getLogger(__name__)


DEFAULT_SYMBOLS = ["BNBFDUSD", "BTCFDUSD", "DOGEFDUSD", "ETHFDUSD",
                   "LINKFDUSD", "SOLFDUSD", "XRPFDUSD"]


def run_collection(symbols: list, duration_seconds: int):
    """Run the data collection subprocess for a fixed duration."""
    import subprocess

    python = shutil.which("python") or shutil.which("python3") or sys.executable

    logger.info(f"Starting collection for {duration_seconds}s ({duration_seconds/3600:.1f}h)")
    logger.info(f"Symbols: {symbols}")

    try:
        proc = subprocess.run(
            [python, "-u", "scripts/collect_historical_data.py",
             "--symbols"] + symbols,
            capture_output=True, text=True,
            timeout=duration_seconds,
            cwd=str(project_root),
        )
        logger.info(f"Collection ended with code {proc.returncode}")
    except subprocess.TimeoutExpired:
        # Expected — collection runs until timeout
        logger.info("Collection window ended (timeout)")


def package_collected_data(symbols: list, output_dir: str = "data/backtesting_sets"):
    """Package recently collected data into backtesting dataset format.

    Scans the daily-rotated HDF5 files and creates combined datasets
    per symbol in the backtesting_sets directory.
    """
    import h5py
    import numpy as np

    output_path = Path(output_dir)
    output_path.mkdir(parents=True, exist_ok=True)

    now = datetime.now(timezone.utc)
    timestamp_str = now.strftime("%Y%m%d_%H%M")
    packaged = []

    for sym in symbols:
        sym_lower = sym.lower()

        # Find orderbook files
        ob_pattern = f"data/orderbook/daily/binance/spot/**/binance_spot_{sym_lower}_*.h5"
        ob_files = sorted(glob.glob(ob_pattern, recursive=True))

        # Find trade files
        trade_pattern = f"data/trades/daily/binance/spot/**/binance_spot_trades_{sym_lower}_*.h5"
        trade_files = sorted(glob.glob(trade_pattern, recursive=True))

        if not ob_files and not trade_files:
            logger.warning(f"No data found for {sym}")
            continue

        # Use the most recent files
        recent_ob = ob_files[-3:] if len(ob_files) >= 3 else ob_files  # Last 3 days
        recent_trades = trade_files[-3:] if len(trade_files) >= 3 else trade_files

        # Determine time range from files
        all_timestamps = []
        for f in recent_trades:
            try:
                with h5py.File(f, 'r') as hf:
                    if 'trades' in hf:
                        grp = hf['trades']
                        if isinstance(grp, h5py.Group) and 'data' in grp:
                            ts = grp['data']['timestamp']
                        elif hasattr(grp, 'dtype'):
                            ts = grp['timestamp'] if 'timestamp' in grp.dtype.names else grp[:]
                        else:
                            continue
                        if len(ts) > 0:
                            all_timestamps.extend([ts[0], ts[-1]])
            except Exception as e:
                logger.warning(f"Could not read {f}: {e}")

        if not all_timestamps:
            logger.warning(f"No timestamps found for {sym}")
            continue

        start_ts = min(all_timestamps)
        end_ts = max(all_timestamps)
        start_dt = datetime.fromtimestamp(float(start_ts), tz=timezone.utc)
        end_dt = datetime.fromtimestamp(float(end_ts), tz=timezone.utc)
        duration_hours = (end_dt - start_dt).total_seconds() / 3600

        if duration_hours < 0.5:
            logger.warning(f"Too little data for {sym}: {duration_hours:.1f}h")
            continue

        start_str = start_dt.strftime("%Y%m%d_%H%M")
        end_str = end_dt.strftime("%Y%m%d_%H%M")
        out_name = f"{sym_lower}_backtest_{start_str}_{end_str}_{duration_hours:.1f}h.h5"
        out_file = output_path / out_name

        if out_file.exists():
            logger.info(f"Dataset already exists: {out_name}")
            packaged.append(str(out_file))
            continue

        logger.info(f"Packaging {sym}: {duration_hours:.1f}h ({start_str} to {end_str})")

        try:
            # Combine trades and orderbook into single backtesting file
            with h5py.File(str(out_file), 'w') as out_hf:
                # Combine trades
                all_trades = []
                for tf in recent_trades:
                    with h5py.File(tf, 'r') as hf:
                        if 'trades' in hf:
                            grp = hf['trades']
                            if isinstance(grp, h5py.Group) and 'data' in grp:
                                all_trades.append(grp['data'][:])
                            elif hasattr(grp, 'dtype'):
                                all_trades.append(grp[:])

                if all_trades:
                    combined_trades = np.concatenate(all_trades)
                    combined_trades.sort(order='timestamp')
                    out_hf.create_dataset('trades', data=combined_trades)
                    logger.info(f"  Trades: {len(combined_trades):,}")

                # Combine orderbook
                ob_timestamps = []
                ob_bids = []
                ob_asks = []
                for obf in recent_ob:
                    with h5py.File(obf, 'r') as hf:
                        if 'orderbook' in hf:
                            grp = hf['orderbook']
                            ob_timestamps.append(grp['timestamp'][:])
                            ob_bids.append(np.column_stack([
                                grp['bid_prices'][:], grp['bid_volumes'][:]
                            ]))
                            ob_asks.append(np.column_stack([
                                grp['ask_prices'][:], grp['ask_volumes'][:]
                            ]))

                if ob_timestamps:
                    ts = np.concatenate(ob_timestamps)
                    sort_idx = np.argsort(ts)
                    ob_grp = out_hf.create_group('orderbook')
                    ob_grp.create_dataset('timestamp', data=ts[sort_idx])

                    bids = np.concatenate(ob_bids)
                    asks = np.concatenate(ob_asks)
                    n_levels = bids.shape[1] // 2
                    ob_grp.create_dataset('bid_prices', data=bids[sort_idx, :n_levels])
                    ob_grp.create_dataset('bid_volumes', data=bids[sort_idx, n_levels:])
                    ob_grp.create_dataset('ask_prices', data=asks[sort_idx, :n_levels])
                    ob_grp.create_dataset('ask_volumes', data=asks[sort_idx, n_levels:])
                    logger.info(f"  Orderbook: {len(ts):,} snapshots")

            packaged.append(str(out_file))
            logger.info(f"  Saved: {out_name}")

        except Exception as e:
            logger.error(f"Failed to package {sym}: {e}")
            if out_file.exists():
                out_file.unlink()

    return packaged


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Collect and package trading data")
    parser.add_argument("--hours", type=float, default=0, help="Collection duration in hours")
    parser.add_argument("--minutes", type=float, default=0, help="Collection duration in minutes")
    parser.add_argument("--symbols", nargs="+", default=DEFAULT_SYMBOLS)
    parser.add_argument("--package-only", action="store_true", help="Skip collection, just package existing data")
    args = parser.parse_args()

    duration = int(args.hours * 3600 + args.minutes * 60)

    if not args.package_only and duration > 0:
        run_collection(args.symbols, duration)

    packaged = package_collected_data(args.symbols)
    print(f"\nPackaged {len(packaged)} datasets")
    for p in packaged:
        print(f"  {p}")
