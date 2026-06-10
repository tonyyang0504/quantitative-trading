#!/usr/bin/env python3
"""
Backend API Server for Backtesting System

FastAPI-based REST API that connects the HTML frontend to the backtesting system.
Split into modular routers — this file handles app setup and router registration.

Usage:
    python backend/server.py
    # or
    uvicorn backend.server:app --reload --port 8000
"""

import gzip
import logging
import os
import sys

import uvicorn

from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

# Load environment variables from .env file
load_dotenv()

# Add project root to path
sys.path.insert(0, str(Path(__file__).parent.parent))

# Setup logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

# Suppress noisy asyncio/uvicorn warnings for transient network errors
logging.getLogger("asyncio").setLevel(logging.ERROR)
logging.getLogger("uvicorn.error").setLevel(logging.WARNING)

# ========================
# FastAPI App
# ========================

app = FastAPI(
    title="Quantitative Trading Backtest API",
    description="REST API for backtesting and parameter optimization",
    version="1.0.0"
)

# CORS middleware for frontend access
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

# GZip compression for large JSON responses
app.add_middleware(GZipMiddleware, minimum_size=500)

# ========================
# Import & Register Routers
# ========================

from backend.routers.backtest import router as backtest_router
from backend.routers.optimization import router as optimization_router
from backend.routers.live_signal import router as live_signal_router
from backend.routers.data import router as data_router
from backend.routers.results import router as results_router
from backend.routers.config import router as config_router
from backend.routers.proxy import router as proxy_router
from backend.routers.market import router as market_router

app.include_router(backtest_router)
app.include_router(optimization_router)
app.include_router(live_signal_router)
app.include_router(data_router)
app.include_router(results_router)
app.include_router(config_router)
app.include_router(proxy_router)
app.include_router(market_router)

# ========================
# Health Check
# ========================

from datetime import datetime

@app.get("/health")
async def health_check():
    """Check API health status."""
    return {
        "status": "healthy",
        "version": "1.0.0",
        "timestamp": datetime.now().isoformat()
    }

# ========================
# Static Files (Frontend)
# ========================

frontend_path = Path(__file__).parent.parent / "frontend"
if frontend_path.exists():
    app.mount("/css", StaticFiles(directory=frontend_path / "css"), name="css")
    app.mount("/js", StaticFiles(directory=frontend_path / "js"), name="js")


_index_path = Path(__file__).parent.parent / "frontend" / "index.html"
_INDEX_HTML_GZIP = (
    gzip.compress(_index_path.read_bytes(), compresslevel=9)
    if _index_path.exists() else None
)


@app.get("/")
async def serve_frontend(request: Request):
    """Serve the frontend HTML (precompressed, cached in memory)."""
    if _INDEX_HTML_GZIP is None:
        return {"message": "Frontend not found. Place index.html in frontend/"}
    if "gzip" in request.headers.get("accept-encoding", ""):
        return Response(
            content=_INDEX_HTML_GZIP,
            media_type="text/html",
            headers={"Content-Encoding": "gzip", "Vary": "Accept-Encoding"},
        )
    return FileResponse(_index_path)  # fallback for non-gzip clients


# ========================
# Backward Compatibility Exports
# ========================

# Re-export shared state so existing code that imports from server.py still works
from backend.state import proxy_config, tasks, results, live_strategies, live_strategy_lock, executor  # noqa: F401, E402

# Re-export models
from backend.models import (  # noqa: F401, E402
    BacktestParams, OptimizationParams, ConfigSaveRequest,
    LiveStrategyParams, LiveSignalRequest, LiveSignalResponse,
    UpdateParamsRequest, ProxySettings,
)

# Re-export key helpers
from backend.routers.backtest import create_strategy_from_config  # noqa: F401, E402

# ========================
# Main Entry Point
# ========================

if __name__ == "__main__":
    print("=" * 60)
    print("Quantitative Trading Backtest API")
    print("=" * 60)
    port = int(os.environ.get("PORT", 8002))
    print(f"Starting server at http://localhost:{port}")
    print(f"API docs available at http://localhost:{port}/docs")
    print("=" * 60)

    uvicorn.run(app, host="0.0.0.0", port=port)
