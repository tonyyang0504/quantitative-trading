# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

Production-ready high-frequency trading system for Binance (spot & futures) built around a **4-component signal model**: order book imbalance, volume analysis, volume confirmation, and price velocity. Includes backtesting, live execution, parameter optimization, data collection, risk management, and a web dashboard.

## Common Commands

```bash
# Install dependencies
pip install -r requirements.txt              # Core
pip install -r backend/requirements.txt      # Backend (FastAPI)

# Run backtests (multi-symbol, parallel)
python scripts/backtest_all_detailed.py

# Collect historical data
python scripts/collect_historical_data.py

# Run live trading bot
python src/execution/composite_signal_bot.py

# Start backend API server
cd backend && uvicorn server:app --reload

# Run verification suite
python verification/run_all_verification.py

# Run individual verification
python verification/verify_orderbook_imbalance.py
python verification/verify_volume_signals.py
python verification/verify_pnl_calculations.py

# Run tests
pytest
```

## Architecture

### Signal System

The core trading signal is a weighted combination of four components:

```
Combined = (OB × 0.25) + (Vol × 0.25) + (Conf × 0.25) + (Vel × 0.25)
```

- **OB** (Order Book Imbalance): `src/signals/orderbook_analysis.py` + `src/signals/book_depth_analyzer.py`
- **Vol** (Volume Surge/Imbalance): `src/signals/volume_analyzer.py` + `src/backtesting/volume_analysis.py`
- **Conf** (Volume Confirmation): Confirms OB direction with volume data
- **Vel** (Price Velocity): `src/signals/orderbook_dynamics.py`

The strategy implementation lives in `src/backtesting/composite_signal_strategy.py` (backtest) and `src/execution/composite_signal_bot.py` (live).

### Data Flow

**Live**: WebSocket → `src/data/live_data_manager.py` → Signal generation → `src/execution/` → CCXT order → `src/risk/` check

**Backtest**: HDF5 files → `src/backtesting/data_loader.py` → `composite_signal_strategy.py` → `backtest_engine.py` → results JSON

### Key Modules by Layer

| Layer | Directory | Key Files |
|-------|-----------|-----------|
| Strategy (shared) | `src/strategy/` | `composite_signal_engine.py` (CompositeSignalEngine), `config.py` (CompositeStrategyConfig) |
| Backtesting | `src/backtesting/` | `composite_signal_strategy.py`, `backtest_engine.py`, `data_loader.py` |
| Signals | `src/signals/` | `volume_analyzer.py`, `orderbook_analysis.py`, `book_depth_analyzer.py`, `orderbook_dynamics.py`, `orderbook_to_depth_converter.py` |
| Execution | `src/execution/` | `composite_signal_bot.py` |
| Data | `src/data/` | `data_store.py` (HDF5), `live_data_manager.py`, `order_state_store.py` |
| Risk | `src/risk/` | `risk_manager.py`, `position_manager.py` |
| Optimization | `src/optimization/` | `parameter_optimizer.py` (unified interface for grid/random/Optuna) |
| Utils | `src/utils/` | `config_manager.py`, `logger.py`, `hdf5_lock.py` |
| Backend | `backend/` | `server.py` (FastAPI), `live_simulation.py` (paper trading) |
| Frontend | `frontend/` | Pure HTML/JS/CSS with Chart.js — no build step |

### Data Storage

- HDF5 files in `data/` organized as `data/{orderbook,trades}/daily/binance/spot/{YEAR}/`
- Naming: `binance_spot_SYMBOL_YYYY-MM-DD.h5` or `binance_spot_trades_SYMBOL_YYYY-MM-DD.h5`
- Compression: zstandard level 3, buffered writes (10,000 records before flush)
- Backtest results: `results/backtest_analysis_*.json`
- Calibrated params: `config/calibrated_parameters.json`

### Configuration

- `.env` — API credentials (BINANCE_API_KEY, BINANCE_SECRET_KEY) and runtime params (SYMBOL, THRESHOLD, FEE_RATE, etc.)
- `config/default_config.json` — full system config (trading, risk, volume analysis, data storage, logging)
- `config/production_data_collection.json` — multi-symbol data collection (15 spot + 7 futures symbols)
- Per-task configs: `config/backtest_config.json`, `config/optimization_config.json`, etc.

### Risk Management

Implemented in `src/risk/risk_manager.py`:
- Position sizing: volatility-adjusted, max 15% per position, 60% max exposure
- Stop loss: 0.2%, trailing stop: 0.25%, profit target: 0.5%
- Circuit breaker: 8% total loss triggers 5-minute cooldown
- VaR: 95% confidence, max 3%

### Verification System

`verification/` contains signal-level unit tests using fixtures from `verification/fixtures/sample_data.py`. These validate individual signal components and P&L calculations against known data. Run all with `python verification/run_all_verification.py`.

## Conventions

- Exchange interaction via **ccxt** library
- Async order execution via `asyncio` + `ThreadPoolExecutor`
- All data persistence uses **HDF5** (h5py/tables), not CSV or SQL
- Config loaded through `src/utils/config_manager.py` which merges `.env` + JSON configs
- Logging via `structlog`
