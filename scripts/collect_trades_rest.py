#!/usr/bin/env python3
"""
Collect trade data for all symbols via REST API polling.

Runs continuously, polling Binance aggTrades REST API every few seconds.
Handles all symbols in one process. Includes deduplication and resume support.

Usage:
    python scripts/collect_trades_rest.py --continuous
    python scripts/collect_trades_rest.py --hours 24
    python scripts/collect_trades_rest.py --continuous --symbols BTCFDUSD ETHFDUSD
"""

import sys
import os
import asyncio
import time
import json
import logging
import argparse
import signal
import gc
from pathlib import Path
from datetime import datetime, timezone
from typing import Optional

project_root = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(project_root))

import aiohttp
import numpy as np
import h5py

# Setup logging
log_dir = project_root / "logs" / "rest_trades"
log_dir.mkdir(parents=True, exist_ok=True)
log_file = log_dir / f"rest_trades_{datetime.now().strftime('%Y%m%d_%H')}.log"

logger = logging.getLogger("rest_trades")
logger.setLevel(logging.INFO)
logger.handlers.clear()
formatter = logging.Formatter("%(asctime)s - %(levelname)s - %(message)s")
fh = logging.FileHandler(log_file, encoding="utf-8")
fh.setFormatter(formatter)
ch = logging.StreamHandler()
ch.setFormatter(formatter)
logger.addHandler(fh)
logger.addHandler(ch)
logger.propagate = False

# Globals
shutdown_requested = False


def signal_handler(sig, frame):
    global shutdown_requested
    shutdown_requested = True
    logger.info("Shutdown requested")


def normalize_proxy_url(proxy_value: str, scheme: str = "socks5") -> str:
    if not proxy_value:
        return ""
    proxy_value = proxy_value.strip()
    if "://" in proxy_value:
        return proxy_value
    parts = proxy_value.split(":")
    if len(parts) == 4:
        return f"{scheme}://{parts[2]}:{parts[3]}@{parts[0]}:{parts[1]}"
    elif len(parts) == 2:
        return f"{scheme}://{parts[0]}:{parts[1]}"
    return proxy_value


def load_proxy() -> str:
    """Load first working proxy from file."""
    for path in ["config/working_proxies.txt", "config/proxies.txt"]:
        if Path(path).exists():
            for line in Path(path).read_text(encoding="utf-8").strip().splitlines():
                parts = line.strip().split(":")
                if len(parts) >= 4:
                    return f"socks5://{parts[2]}:{parts[3]}@{parts[0]}:{parts[1]}"
    return ""


def get_output_path(symbol: str, market: str = "spot") -> str:
    """Get daily-rotated output file path."""
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    year = today[:4]
    sym_lower = symbol.lower()
    directory = project_root / "data" / "trades" / "daily" / "binance" / market / year
    directory.mkdir(parents=True, exist_ok=True)
    return str(directory / f"binance_{market}_trades_{sym_lower}_{today}.h5")


def get_last_trade_id(filepath: str) -> int:
    """Get last trade ID from existing HDF5 file."""
    if not os.path.exists(filepath):
        return 0
    try:
        with h5py.File(filepath, "r") as f:
            if "trades" not in f:
                return 0
            ds = f["trades"]
            if len(ds) == 0:
                return 0
            # order_id field holds the aggregate trade ID
            last_ids = ds["order_id"][-100:]
            return int(np.max(last_ids))
    except Exception as e:
        logger.warning(f"Could not read last trade ID from {filepath}: {e}")
        return 0


def save_trades(filepath: str, trades: list, symbol: str) -> int:
    """Save trades to HDF5 with deduplication."""
    if not trades:
        return 0

    dtype = np.dtype([
        ("timestamp", "f8"), ("order_id", "i8"), ("price", "f8"),
        ("quantity", "f8"), ("side", "S4"), ("fee", "f8"),
    ])

    arr = np.array([
        (
            t["T"] / 1000.0 if t["T"] > 1e12 else t["T"],
            int(t["a"]),
            float(t["p"]),
            float(t["q"]),
            b"sell" if t["m"] else b"buy",
            0.0,
        )
        for t in trades
    ], dtype=dtype)

    arr.sort(order="order_id")

    with h5py.File(filepath, "a") as f:
        if "trades" not in f:
            f.create_dataset("trades", data=arr, maxshape=(None,),
                           chunks=(min(100000, max(1000, len(arr))),),
                           compression="gzip", compression_opts=1)
        else:
            ds = f["trades"]
            # Dedup: filter out IDs that already exist
            existing_ids = set()
            if len(ds) > 0:
                tail = ds["order_id"][-min(len(ds), 100000):]
                existing_ids = set(tail.tolist())

            new_mask = np.array([int(r["order_id"]) not in existing_ids for r in arr])
            new_arr = arr[new_mask]

            if len(new_arr) == 0:
                return 0

            old_len = len(ds)
            ds.resize((old_len + len(new_arr),))
            ds[old_len:] = new_arr

        f.attrs["last_update"] = datetime.now(timezone.utc).isoformat()
        f.attrs["symbol"] = symbol

    return len(new_arr) if "new_arr" in dir() else len(arr)


async def fetch_trades(session: aiohttp.ClientSession, symbol: str,
                       from_id: int = 0, limit: int = 1000) -> list:
    """Fetch trades from Binance REST API."""
    url = "https://api.binance.com/api/v3/aggTrades"
    params = {"symbol": symbol, "limit": limit}
    if from_id > 0:
        params["fromId"] = from_id

    for attempt in range(3):
        try:
            async with session.get(url, params=params,
                                   timeout=aiohttp.ClientTimeout(total=10)) as resp:
                if resp.status == 200:
                    return await resp.json()
                elif resp.status == 429:
                    wait = min(60, 5 * (2 ** attempt))
                    logger.warning(f"[{symbol}] Rate limited, waiting {wait}s")
                    await asyncio.sleep(wait)
                else:
                    logger.warning(f"[{symbol}] REST status {resp.status}")
                    await asyncio.sleep(2)
        except asyncio.TimeoutError:
            logger.warning(f"[{symbol}] REST timeout (attempt {attempt + 1})")
            await asyncio.sleep(2)
        except Exception as e:
            logger.error(f"[{symbol}] REST error: {e}")
            await asyncio.sleep(2)
    return []


async def collect_all_symbols(symbols: list, market: str, proxy_url: str,
                              poll_interval: float = 2.0,
                              duration_seconds: float = float("inf")):
    """Collect trades for all symbols via REST polling.

    Recreates the HTTP session every 30 minutes to prevent CLOSE_WAIT
    connection hangs from stale proxy connections.
    """
    from aiohttp_socks import ProxyConnector

    SESSION_MAX_AGE = 1800  # Recreate session every 30 min to avoid CLOSE_WAIT hangs

    def make_connector():
        return ProxyConnector.from_url(proxy_url) if proxy_url else None

    session = aiohttp.ClientSession(
        connector=make_connector(),
        timeout=aiohttp.ClientTimeout(total=15, connect=10),
    )
    session_created = time.time()

    try:
        # Initialize: get last trade ID per symbol
        last_ids = {}
        for sym in symbols:
            filepath = get_output_path(sym, market)
            last_ids[sym] = get_last_trade_id(filepath)
            if last_ids[sym] > 0:
                logger.info(f"[{sym}] Resuming from trade ID {last_ids[sym]:,}")
            else:
                logger.info(f"[{sym}] Starting fresh")

        stats = {sym: {"collected": 0, "saved": 0, "errors": 0} for sym in symbols}
        start_time = time.time()
        end_time = start_time + duration_seconds
        cycle = 0

        logger.info(f"Starting REST trade collection for {len(symbols)} symbols")
        logger.info(f"  Poll interval: {poll_interval}s")
        logger.info(f"  Proxy: {proxy_url.split('@')[-1] if proxy_url and '@' in proxy_url else proxy_url or 'none'}")

        while not shutdown_requested and time.time() < end_time:
            cycle += 1
            cycle_start = time.time()

            # Recycle session every 30 min to prevent CLOSE_WAIT hangs
            if time.time() - session_created > SESSION_MAX_AGE:
                logger.info("Recycling HTTP session (preventing CLOSE_WAIT)")
                try:
                    await session.close()
                except Exception:
                    pass
                session = aiohttp.ClientSession(
                    connector=make_connector(),
                    timeout=aiohttp.ClientTimeout(total=15, connect=10),
                )
                session_created = time.time()

            for sym in symbols:
                if shutdown_requested:
                    break

                try:
                    from_id = last_ids[sym] + 1 if last_ids[sym] > 0 else 0
                    trades = await fetch_trades(session, sym, from_id=from_id)

                    if trades:
                        # Filter new only
                        new_trades = [t for t in trades if t["a"] > last_ids[sym]]
                        if new_trades:
                            filepath = get_output_path(sym, market)
                            saved = save_trades(filepath, new_trades, sym)
                            last_ids[sym] = new_trades[-1]["a"]
                            stats[sym]["collected"] += len(new_trades)
                            stats[sym]["saved"] += saved

                except Exception as e:
                    stats[sym]["errors"] += 1
                    logger.error(f"[{sym}] Error: {e}")

            # Log progress every 30 cycles (~60s at 2s interval)
            if cycle % 30 == 0:
                elapsed = time.time() - start_time
                total = sum(s["saved"] for s in stats.values())
                logger.info(
                    f"Cycle {cycle} ({elapsed/3600:.1f}h): "
                    f"{total:,} trades saved across {len(symbols)} symbols"
                )
                for sym in symbols:
                    s = stats[sym]
                    if s["saved"] > 0:
                        logger.info(f"  [{sym}] {s['saved']:,} saved, {s['errors']} errors")

            # Rate limit: wait between cycles
            elapsed = time.time() - cycle_start
            sleep = max(0, poll_interval - elapsed)
            if sleep > 0:
                await asyncio.sleep(sleep)

        # Final summary
        elapsed = time.time() - start_time
        total = sum(s["saved"] for s in stats.values())
        logger.info(f"Collection complete: {total:,} trades in {elapsed/3600:.1f}h")
        for sym in symbols:
            s = stats[sym]
            logger.info(f"  [{sym}] {s['saved']:,} saved, {s['errors']} errors")
    finally:
        try:
            await session.close()
        except Exception:
            pass


async def main():
    parser = argparse.ArgumentParser(description="Collect trades via REST API")
    parser.add_argument("--symbols", nargs="+", default=[
        "BNBFDUSD", "BTCFDUSD", "DOGEFDUSD", "ETHFDUSD",
        "LINKFDUSD", "SOLFDUSD", "XRPFDUSD",
    ])
    parser.add_argument("--market", default="spot", choices=["spot", "futures"])
    parser.add_argument("--continuous", action="store_true")
    parser.add_argument("--hours", type=float, default=0)
    parser.add_argument("--poll-interval", type=float, default=2.0,
                       help="Seconds between REST polls (default: 2)")
    parser.add_argument("--proxy", type=str, default="",
                       help="Proxy URL (auto-loads from config/working_proxies.txt if empty)")
    args = parser.parse_args()

    if not args.continuous and args.hours <= 0:
        print("Must specify --continuous or --hours N")
        sys.exit(1)

    duration = float("inf") if args.continuous else args.hours * 3600
    proxy_url = args.proxy or load_proxy()

    signal.signal(signal.SIGINT, signal_handler)
    signal.signal(signal.SIGTERM, signal_handler)

    await collect_all_symbols(
        symbols=args.symbols,
        market=args.market,
        proxy_url=proxy_url,
        poll_interval=args.poll_interval,
        duration_seconds=duration,
    )


if __name__ == "__main__":
    asyncio.run(main())
