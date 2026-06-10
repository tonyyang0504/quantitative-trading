"""
Market data endpoints: symbols, klines, and WebSocket proxy.
"""

import asyncio
import gzip
import json
import logging
import queue
import threading
import time
import uuid

import requests
import websocket as ws_client

from typing import Dict, Tuple
from urllib.parse import urlparse

from fastapi import APIRouter, Response, WebSocket, WebSocketDisconnect

from backend.state import proxy_config

logger = logging.getLogger(__name__)

router = APIRouter(tags=["market"])

# Track active WebSocket connections
active_ws_connections: Dict[str, asyncio.Task] = {}

# Pre-gzipped response-bytes cache for /api/symbols, keyed by `market`.
# Each entry is (timestamp, gzip_bytes); served directly on a hit so JSON
# serialization and GZipMiddleware recompression no longer run on the event
# loop per request.
_SYMBOLS_CACHE_TTL = 300  # seconds
_symbols_response_cache: Dict[str, Tuple[float, bytes]] = {}


def _gzip_json_response(payload: bytes) -> Response:
    """Build a Response from pre-gzipped JSON bytes, bypassing GZipMiddleware."""
    return Response(
        content=payload,
        media_type="application/json",
        headers={
            "Content-Encoding": "gzip",
            "Vary": "Accept-Encoding",
        },
    )


@router.get("/api/symbols")
def get_symbols(market: str = "all"):
    """
    Get all available Binance trading symbols.
    Args:
        market: 'futures', 'spot', or 'all' (default)
    Uses proxy if configured.
    """
    # Serve pre-gzipped bytes on a fresh cache hit (sub-ms, no event-loop
    # serialize/gzip work).
    cached = _symbols_response_cache.get(market)
    if cached is not None and (time.monotonic() - cached[0]) < _SYMBOLS_CACHE_TTL:
        return _gzip_json_response(cached[1])

    try:
        proxies = None
        if proxy_config["enabled"]:
            proxy_url = proxy_config.get("http_proxy") or proxy_config.get("https_proxy")
            if proxy_url:
                proxies = {"http": proxy_url, "https": proxy_url}

        result = {
            "status": "success",
            "futures": [],
            "spot": []
        }

        # Fetch Futures symbols
        if market in ["all", "futures"]:
            try:
                futures_url = "https://fapi.binance.com/fapi/v1/exchangeInfo"
                logger.info(f"Fetching futures symbols from {futures_url} with proxy: {proxies}")

                # Try with proxy first, fallback to direct if fails
                try:
                    response = requests.get(futures_url, proxies=proxies, timeout=15)
                    data = response.json()
                except Exception as proxy_err:
                    if proxies:
                        logger.warning(f"Proxy failed, trying direct connection: {proxy_err}")
                        response = requests.get(futures_url, timeout=15)
                        data = response.json()
                    else:
                        raise

                for s in data.get("symbols", []):
                    if s.get("status") == "TRADING" and s.get("contractType") == "PERPETUAL":
                        result["futures"].append({
                            "symbol": s["symbol"],
                            "baseAsset": s["baseAsset"],
                            "quoteAsset": s["quoteAsset"],
                            "pricePrecision": s["pricePrecision"],
                            "quantityPrecision": s["quantityPrecision"],
                            "market": "futures"
                        })

                result["futures"].sort(key=lambda x: (0 if x["quoteAsset"] == "USDT" else 1, x["baseAsset"]))
                logger.info(f"Loaded {len(result['futures'])} futures symbols")
            except Exception as e:
                logger.error(f"Failed to fetch futures symbols: {e}")
                result["futures_error"] = str(e)

        # Fetch Spot symbols
        if market in ["all", "spot"]:
            try:
                spot_url = "https://api.binance.com/api/v3/exchangeInfo"
                logger.info(f"Fetching spot symbols from {spot_url} with proxy: {proxies}")

                # Try with proxy first, fallback to direct if fails
                try:
                    response = requests.get(spot_url, proxies=proxies, timeout=15)
                    data = response.json()
                except Exception as proxy_err:
                    if proxies:
                        logger.warning(f"Proxy failed for spot, trying direct connection: {proxy_err}")
                        response = requests.get(spot_url, timeout=15)
                        data = response.json()
                    else:
                        raise

                # Filter for major quote assets only
                allowed_quotes = ["USDT", "USDC", "FDUSD", "BUSD", "BTC", "ETH"]

                for s in data.get("symbols", []):
                    if s.get("status") == "TRADING" and s.get("quoteAsset") in allowed_quotes:
                        result["spot"].append({
                            "symbol": s["symbol"],
                            "baseAsset": s["baseAsset"],
                            "quoteAsset": s["quoteAsset"],
                            "pricePrecision": s.get("quotePrecision", 8),
                            "quantityPrecision": s.get("baseAssetPrecision", 8),
                            "market": "spot"
                        })

                result["spot"].sort(key=lambda x: (
                    0 if x["quoteAsset"] == "USDT" else
                    1 if x["quoteAsset"] == "USDC" else
                    2 if x["quoteAsset"] == "FDUSD" else 3,
                    x["baseAsset"]
                ))
                logger.info(f"Loaded {len(result['spot'])} spot symbols")
            except Exception as e:
                logger.error(f"Failed to fetch spot symbols: {e}")
                result["spot_error"] = str(e)

        result["futuresCount"] = len(result["futures"])
        result["spotCount"] = len(result["spot"])
        result["totalCount"] = result["futuresCount"] + result["spotCount"]

        # Serialize + gzip once, cache the bytes, and return them directly so
        # subsequent requests skip both JSON serialization and GZipMiddleware.
        gzip_bytes = gzip.compress(json.dumps(result).encode("utf-8"), 6)
        _symbols_response_cache[market] = (time.monotonic(), gzip_bytes)
        return _gzip_json_response(gzip_bytes)

    except Exception as e:
        logger.error(f"Failed to fetch symbols: {e}")
        return {
            "status": "error",
            "message": str(e),
            "futures": [],
            "spot": []
        }


@router.get("/api/klines/{market}/{symbol}")
async def get_klines(market: str, symbol: str, interval: str = "15m", limit: int = 500):
    """
    Get kline/candlestick data from Binance.

    Args:
        market: 'futures' or 'spot'
        symbol: Trading symbol (e.g., BTCUSDT)
        interval: Kline interval (1m, 5m, 15m, 1h, 4h, 1d)
        limit: Number of klines to fetch (max 1500)
    """
    try:
        proxies = None
        if proxy_config["enabled"]:
            proxy_url = proxy_config.get("http_proxy") or proxy_config.get("https_proxy")
            if proxy_url:
                proxies = {"http": proxy_url, "https": proxy_url}

        # Choose API based on market
        if market == "spot":
            api_url = f"https://api.binance.com/api/v3/klines"
        else:
            api_url = f"https://fapi.binance.com/fapi/v1/klines"

        params = {
            "symbol": symbol.upper(),
            "interval": interval,
            "limit": min(limit, 1500)
        }

        # Try with proxy first, fallback to direct if fails
        try:
            response = requests.get(api_url, params=params, proxies=proxies, timeout=15)
            data = response.json()
        except Exception as proxy_err:
            if proxies:
                logger.warning(f"Proxy failed for klines, trying direct connection: {proxy_err}")
                response = requests.get(api_url, params=params, timeout=15)
                data = response.json()
            else:
                raise

        # Check for error response from Binance
        if isinstance(data, dict) and "code" in data:
            return {
                "status": "error",
                "message": data.get("msg", "Unknown Binance API error"),
                "klines": []
            }

        # Transform to simpler format for frontend
        # Binance format: [openTime, open, high, low, close, volume, closeTime, quoteVolume, trades, ...]
        klines = []
        for k in data:
            klines.append({
                "time": int(k[0]) // 1000,  # Convert to seconds for lightweight-charts
                "open": float(k[1]),
                "high": float(k[2]),
                "low": float(k[3]),
                "close": float(k[4]),
                "volume": float(k[5])
            })

        return {
            "status": "success",
            "symbol": symbol,
            "interval": interval,
            "market": market,
            "count": len(klines),
            "klines": klines
        }

    except Exception as e:
        logger.error(f"Failed to fetch klines: {e}")
        return {
            "status": "error",
            "message": str(e),
            "klines": []
        }


@router.websocket("/ws/market/{market}/{symbol}")
async def websocket_market_proxy(websocket: WebSocket, market: str, symbol: str, kline_interval: str = "15m"):
    """
    WebSocket proxy for Binance market data.
    Connects to Binance streams and forwards data to the client.
    Uses websocket-client library which properly supports HTTP proxies.

    Args:
        market: 'futures' or 'spot'
        symbol: Trading symbol (e.g., BTCUSDT)
        kline_interval: Kline interval (1m, 5m, 15m, 1h, 4h, 1d)
    """
    await websocket.accept()
    connection_id = str(uuid.uuid4())[:8]
    logger.info(f"[WS-{connection_id}] Client connected for {market}/{symbol}")

    # Message queue for thread communication
    msg_queue: queue.Queue = queue.Queue()
    stop_event = threading.Event()

    try:
        # Build Binance WebSocket URL based on market type
        symbol_lower = symbol.lower()
        kline_stream = f"{symbol_lower}@kline_{kline_interval}"

        if market == "spot":
            binance_url = f"wss://stream.binance.com:9443/stream?streams={symbol_lower}@trade/{symbol_lower}@depth20/{symbol_lower}@ticker/{kline_stream}"
        else:  # futures (default)
            binance_url = f"wss://fstream.binance.com/stream?streams={symbol_lower}@trade/{symbol_lower}@depth20/{symbol_lower}@ticker/{kline_stream}"

        logger.info(f"[WS-{connection_id}] Connecting to Binance {market}: {binance_url}")

        # Proxy settings
        proxy_host = None
        proxy_port = None
        proxy_auth = None

        if proxy_config["enabled"]:
            proxy_url = proxy_config.get("http_proxy") or proxy_config.get("https_proxy")
            if proxy_url:
                parsed = urlparse(proxy_url)
                proxy_host = parsed.hostname
                proxy_port = parsed.port
                if parsed.username and parsed.password:
                    proxy_auth = (parsed.username, parsed.password)
                logger.info(f"[WS-{connection_id}] Using HTTP proxy: {proxy_host}:{proxy_port}")

        # Send initial connection status
        await websocket.send_json({
            "type": "status",
            "status": "connecting",
            "message": f"Connected to Binance via proxy: {proxy_config['enabled']}"
        })

        def binance_receiver():
            """Thread to receive from Binance and put in queue"""
            try:
                logger.info(f"[WS-{connection_id}] Thread starting, connecting to Binance...")

                ws = ws_client.create_connection(
                    binance_url,
                    http_proxy_host=proxy_host,
                    http_proxy_port=proxy_port,
                    http_proxy_auth=proxy_auth,
                    timeout=30
                )

                logger.info(f"[WS-{connection_id}] Binance connected in thread!")
                msg_queue.put({"_connected": True})

                msg_count = 0
                while not stop_event.is_set():
                    try:
                        ws.settimeout(0.5)
                        data = ws.recv()
                        if data:
                            parsed = json.loads(data)
                            msg_count += 1
                            if msg_count <= 3:
                                logger.info(f"[WS-{connection_id}] Binance msg #{msg_count}")
                            msg_queue.put(parsed)
                    except ws_client.WebSocketTimeoutException:
                        continue
                    except Exception as e:
                        if not stop_event.is_set():
                            logger.error(f"[WS-{connection_id}] Recv error: {e}")
                            msg_queue.put({"_error": str(e)})
                        break

                ws.close()

            except Exception as e:
                logger.error(f"[WS-{connection_id}] Thread error: {e}")
                msg_queue.put({"_error": str(e)})
            finally:
                msg_queue.put({"_done": True})

        # Start receiver thread
        thread = threading.Thread(target=binance_receiver, daemon=True)
        thread.start()

        # Main loop: forward messages to client
        loop = asyncio.get_event_loop()

        while True:
            try:
                # Get message from queue (with timeout to stay responsive)
                data = await loop.run_in_executor(
                    None,
                    lambda: msg_queue.get(timeout=0.5)
                )

                # Handle control messages
                if isinstance(data, dict):
                    if data.get("_done"):
                        logger.info(f"[WS-{connection_id}] Thread finished")
                        break
                    if data.get("_error"):
                        await websocket.send_json({"type": "error", "message": data["_error"]})
                        break
                    if data.get("_connected"):
                        logger.info(f"[WS-{connection_id}] Sending connected status to client")
                        continue

                # Forward market data to client
                await websocket.send_json(data)

            except queue.Empty:
                # No message, just loop again
                continue
            except WebSocketDisconnect:
                logger.info(f"[WS-{connection_id}] Client disconnected")
                break
            except Exception as e:
                logger.error(f"[WS-{connection_id}] Forward error: {e}")
                break

    except Exception as e:
        logger.error(f"[WS-{connection_id}] Error: {e}")
        try:
            await websocket.send_json({
                "type": "error",
                "message": str(e)
            })
        except:
            pass
    finally:
        stop_event.set()
        try:
            await websocket.close()
        except:
            pass
        logger.info(f"[WS-{connection_id}] Connection closed")
