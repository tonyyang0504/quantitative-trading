# Quantitative Trading System

Production-ready high-frequency trading system for Binance (spot & futures) built around a **4-component signal model**.

## Signal Model

```
Combined = (OB x 0.25) + (Vol x 0.25) + (Conf x 0.25) + (Vel x 0.25)
```

| Component | Source | Description |
|-----------|--------|-------------|
| **OB** (Order Book Imbalance) | `src/signals/orderbook_analysis.py`, `book_depth_analyzer.py` | Multi-level depth imbalance with dynamic level selection |
| **Vol** (Volume Signal) | `src/signals/volume_analyzer.py` | 10 signal types: surges, institutional, accumulation, exhaustion |
| **Conf** (Volume Confirmation) | `src/strategy/composite_signal_engine.py` | Volume direction confirms order book signal |
| **Vel** (Price Velocity) | `src/signals/orderbook_dynamics.py` | Order flow direction from level fill tracking |

## Project Structure

```
quantitative_trading/
├── src/
│   ├── strategy/          # Shared signal engine & config (pure computation)
│   ├── signals/           # Signal generators (orderbook, volume, depth)
│   ├── backtesting/       # Backtest engine, strategy, data loader, calibrator
│   ├── execution/         # Live trading bot (ccxt + WebSocket)
│   ├── data/              # HDF5 data store, live data manager, collectors
│   ├── risk/              # Risk manager, position manager
│   ├── optimization/      # Grid/random/Optuna optimizer, walk-forward
│   └── utils/             # Config, logging, rate limiter, HDF5 locking
├── backend/               # FastAPI server with 8 route modules
├── frontend/              # Vanilla HTML/JS/CSS dashboard (no build step)
├── config/                # JSON configs + calibrated parameters
├── scripts/               # Data collection, backtest runners, analysis
├── tests/                 # pytest unit tests
├── verification/          # Signal-level formula verification
├── data/                  # HDF5 data files (git-ignored)
├── logs/                  # Log files (git-ignored)
└── results/               # Backtest results JSON (git-ignored)
```

## Quick Start

### Install

```bash
pip install -r requirements.txt
```

### Configure

Copy `.env.example` to `.env` and set your Binance API credentials:

```bash
BINANCE_API_KEY=your_api_key
BINANCE_SECRET_KEY=your_secret_key
SYMBOL=BNB/FDUSD
```

### Run

```bash
# Collect historical data
python scripts/collect_historical_data.py

# Run backtests (multi-symbol, parallel)
python scripts/backtest_all_detailed.py

# Start live trading bot
python src/execution/composite_signal_bot.py

# Start web dashboard
cd backend && uvicorn server:app --reload
# Open frontend/index.html in browser

# Run tests
pytest

# Run verification suite
python verification/run_all_verification.py
```

## Architecture

### Data Flow

**Live Trading:**
```
WebSocket --> DataManager --> VolumeAnalyzer + OrderBookDynamics
         --> CompositeSignalEngine (signal combination)
         --> RiskManager (position sizing, circuit breaker)
         --> ccxt (limit entry + OCO exit orders)
```

**Backtesting:**
```
HDF5 files --> DataLoader --> CompositeSignalStrategy
           --> CompositeSignalEngine (same shared logic)
           --> BacktestEngine (simulated execution)
           --> Results JSON
```

### Risk Management

Implemented in `src/risk/risk_manager.py`:

- **Position sizing**: Volatility-adjusted, max 15% per position, 60% max exposure
- **Stop loss**: 0.2% / **Trailing stop**: 0.25% / **Profit target**: 0.5%
- **Circuit breaker**: 8% total loss triggers 5-minute cooldown
- **Daily loss limit**: 5% / **Max drawdown**: 10%
- **VaR**: 95% confidence, max 3%

### Data Storage

- HDF5 files with daily rotation in `data/{orderbook,trades}/daily/binance/spot/{YEAR}/`
- Naming: `binance_spot_SYMBOL_YYYY-MM-DD.h5`
- Buffered writes (10,000 records per flush), background writer thread

### Configuration

| File | Purpose |
|------|---------|
| `.env` | API keys, symbol, fee rate |
| `config/default_config.json` | Full system config |
| `config/backtest_config.json` | Backtest parameters |
| `config/trading_parameters.json` | Live trading parameters |
| `config/calibrated_parameters.json` | Optimized signal model |
| `config/production_data_collection.json` | Multi-symbol collection (15 spot + 7 futures) |

### Optimization

Unified interface in `src/optimization/parameter_optimizer.py`:

- Grid search, random search, Latin hypercube sampling
- Bayesian optimization (Optuna TPE, CMA-ES)
- Walk-forward analysis for out-of-sample validation
- Multi-objective: Sharpe, Sortino, Calmar, win rate

### Web Dashboard

Frontend at `frontend/index.html` (pure HTML/JS/CSS with Chart.js):

- Live market data with real-time signal visualization
- Backtest configuration and execution
- Parameter optimization interface
- Results analysis with equity curves
- Data management and collection status
- System settings

Backend API at `backend/server.py` (FastAPI):

- 8 route modules: backtest, config, data, live_signal, market, optimization, proxy, results

## Testing

```bash
# Unit tests
pytest tests/ -v

# Verification (formula-level validation)
python verification/run_all_verification.py
```

Verification covers: orderbook imbalance, volume signals, signal combination, P&L calculations, orderbook dynamics.

## Important Notes

- **Never commit `.env`** -- contains API keys (excluded by `.gitignore`)
- **Dry run by default** -- set `DRY_RUN=false` in `.env` for real trading
- **Testnet first** -- set `testnet: true` in `config/default_config.json`
- **Data files are git-ignored** -- `data/`, `logs/`, `results/` are local only
