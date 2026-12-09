# Backend — Developer Guide

## Project Setup

```bash
cd backend
uv sync --extra dev   # Install all dependencies including test/lint tools
```

## Application layout

```bash
uv run uvicorn app.main:app --port 8000   # dev server (simulator, repo-root .env as fallback)
```

- **`app/main.py`** — `create_app(settings=None, market_source_factory=None)` and module-level `app`. Lifespan: `init_db` → `source.start(watchlist ∪ held)` → wait ≤2s for held tickers' prices → startup snapshot → snapshot loop (`SNAPSHOT_INTERVAL_SECONDS`) → on shutdown cancel loop, `source.stop()`. Router order: health, portfolio, watchlist, chat, SSE stream, then `StaticFiles` at `/` (only if `FINALLY_STATIC_DIR` exists). A `ServiceError` handler maps to `{"detail": ...}` with its status code.
- **`app/config.py`** — `get_settings()` re-reads env on every call (tests can `monkeypatch.setenv`); loads repo-root `.env` once with `override=False`. Fields: `db_path`, `static_dir`, `openrouter_api_key`, `llm_mock`, `snapshot_interval_seconds`, `llm_configured`.
- **`app/context.py`** — `AppContext(db_path, price_cache, market_source, user_id="default")` on `app.state.ctx`; routers use `Depends(get_ctx)`.
- **`app/services/portfolio.py`** — the only path for trades and watchlist changes (REST and LLM both use it): `execute_trade`, `add_ticker`, `remove_ticker` (async), `get_portfolio`, `get_watchlist`, `get_portfolio_history`, `record_portfolio_snapshot`, `tracked_tickers`, `sync_tracking`. Raises `ServiceError(status_code, detail)`. Trades and watchlist changes always re-sync the tracked set; trades also record a snapshot. A trade on an untracked ticker (neither watchlist nor held) first starts tracking it: the simulator prices it instantly; with Massive the first call is a 409 and the ticker stays tracked so a retry succeeds. If the trade is rejected, it is dropped again.
- **`app/api/`** — thin routers (`create_*_router()`); no business logic.
- **`app/db/`** — sync sqlite3 repository (see `planning/TEAM_CONTRACT.md` §3). **`app/llm/`** — chat router + `handle_chat`.

Rules and response shapes are binding in `planning/TEAM_CONTRACT.md` (§4 trading rules, §5 REST API).

### Testing the app

`tests/conftest.py` provides `settings` (tmp DB, no static dir), `app` (built with `FakeMarketSource`, which never invents prices), `ctx`, `source`, `client` (lifespan started, the 10 default tickers priced via `DEFAULT_PRICES`), `set_price`, and `service_ctx` (a started context without an app, for calling services directly). Set prices with `ctx.price_cache.update(ticker, price)`.

## Market Data API

The market data subsystem lives in `app/market/`. Use these imports:

```python
from app.market import PriceCache, PriceUpdate, MarketDataSource, create_market_data_source
```

### Core Types

- **`PriceUpdate`** — Immutable dataclass: `ticker`, `price`, `previous_price`, `timestamp` (Unix seconds), `reference_price`, plus properties `change`, `change_percent`, `direction` ("up"/"down"/"flat") — tick-to-tick — and `day_change`, `day_change_percent` (vs `reference_price`: previous close in Massive mode, session-open seed price in simulator mode). `to_dict()` for JSON.

- **`PriceCache`** — Thread-safe in-memory store. Ticker keys are normalized (`"aapl"` == `"AAPL"`). Key methods:
  - `update(ticker, price, timestamp=None, reference_price=None) -> PriceUpdate` — raises `ValueError` for non-positive/NaN prices
  - `get(ticker) -> PriceUpdate | None`, `get_price(ticker) -> float | None` — `None` means "no price yet": reject trades with a 4xx
  - `get_all() -> dict[str, PriceUpdate]`, `get_all_versioned() -> (version, dict)`
  - `remove(ticker)`
  - `version` property — monotonic counter, bumped on every update and removal (for SSE change detection)

- **`MarketDataSource`** — Abstract interface implemented by `SimulatorDataSource` and `MassiveDataSource`. Lifecycle: `start(tickers)` -> `add_ticker()` / `remove_ticker()` -> `stop()`. `start()` twice raises `RuntimeError`; `add_ticker()` raises `ValueError` for malformed symbols. `status()` returns `{"source", "running", "healthy", ...}` for `/api/health`.

- **`create_market_data_source(cache)`** — Factory. Returns `MassiveDataSource` if `MASSIVE_API_KEY` is set (poll interval from `MASSIVE_POLL_SECONDS`, default 15), otherwise `SimulatorDataSource`.

- **`sync_tracked_tickers(source, wanted)`** — Makes the source track exactly `wanted`. The tracked set must be **watchlist ∪ held positions**; call this after every watchlist change and trade.

- **`validate_ticker(s)`** / **`normalize_ticker(s)`** / **`is_valid_ticker(s)`** — Use `validate_ticker` on all user/LLM input (raises `ValueError`).

### SSE Streaming

```python
from app.market import create_stream_router

router = create_stream_router(price_cache)  # Fresh APIRouter per call
# Endpoint: GET /api/stream/prices (text/event-stream)
# Payload: one event with ALL tickers: data: {"AAPL": {...PriceUpdate.to_dict()}, ...}
```

See `planning/MARKET_DATA_SUMMARY.md` for the full SSE contract.

### Seed Data

Default tickers: AAPL, GOOGL, MSFT, AMZN, TSLA, NVDA, META, JPM, V, NFLX. Seed prices and per-ticker volatility/drift params are in `app/market/seed_prices.py`.

## Running Tests

```bash
uv run --extra dev pytest -v              # All tests
uv run --extra dev pytest --cov=app       # With coverage
uv run --extra dev ruff check app/ tests/ # Lint
```

## Demo

```bash
uv run --extra dev market_data_demo.py   # Live terminal dashboard (rich is a dev dependency)
```
