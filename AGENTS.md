# Repository Guidelines

## Project Structure & Module Organization
Core Python code lives in `src/`: `signals/` builds market features, `strategy/` combines them, `backtesting/` and `optimization/` run research workflows, `execution/` handles live trading, and `risk/` contains sizing and limits. The API server is in `backend/` with route modules under `backend/routers/`. The dashboard is a static frontend in `frontend/` (`index.html`, `js/`, `css/`). Runtime configuration is stored in `config/`; research and operational scripts live in `scripts/`; automated tests are in `tests/`; formula checks are in `verification/`. Treat `data/`, `logs/`, and `results/` as local artifacts, not source-controlled assets.

## Build, Test, and Development Commands
Install core dependencies with `pip install -r requirements.txt`. Install API-specific packages with `pip install -r backend/requirements.txt` when working on the FastAPI server.

Common commands:
- `pytest` runs the unit test suite from `tests/` using `pytest.ini`.
- `python verification/run_all_verification.py` runs signal and P&L verification scripts.
- `python scripts/backtest_all_detailed.py` runs multi-symbol backtests.
- `python src/execution/composite_signal_bot.py` starts the live trading bot.
- `uvicorn backend.server:app --reload --port 8000` starts the backend and serves the frontend.

## Coding Style & Naming Conventions
Follow existing conventions: 4-space indentation in Python, module docstrings where useful, `snake_case` for functions/modules/config keys, `PascalCase` for classes, and descriptive test names like `test_commission_applied`. Keep modules focused by domain rather than adding generic helpers. Frontend JavaScript also uses `camelCase` function names and keeps logic split across `api.js`, `charts.js`, and `app.js`.

No formatter or linter config is checked in, so keep changes stylistically consistent with neighboring files and avoid introducing new tooling unless the repository adopts it explicitly.

## Testing Guidelines
Add tests under `tests/` for behavioral changes and keep file names in the `test_*.py` pattern. Reuse shared fixtures from `tests/conftest.py` or `verification/fixtures/` where appropriate. For signal math, data reconciliation, or execution accounting, add or update a matching script in `verification/` in addition to unit tests.

## Commit & Pull Request Guidelines
Git history is minimal and uses imperative subjects, for example: `Update README.md and requirements.txt to match current codebase`. Keep commit messages short, specific, and action-oriented.

PRs should include a concise summary, affected areas (for example `src/backtesting` or `backend/routers/results.py`), validation performed (`pytest`, verification scripts, manual API/UI checks), and screenshots only for frontend changes. Never commit `.env`, exchange credentials, or generated files from `data/`, `logs/`, or `results/`.
