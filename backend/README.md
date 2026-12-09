# FinAlly Backend

FastAPI backend for the FinAlly AI Trading Workstation: REST API, SSE price stream,
SQLite persistence, LLM chat, and static hosting of the exported Next.js frontend —
all on port 8000.

## Quick start

```bash
cd backend
uv sync --extra dev
uv run uvicorn app.main:app --port 8000        # http://localhost:8000/api/health
```

The repo-root `.env` is loaded as a fallback (real environment variables win).

## Structure

- `app/main.py` - `create_app()` + module-level `app`; lifespan, routers, static mount
- `app/config.py` - `Settings` / `get_settings()` from environment variables
- `app/context.py` - `AppContext` (db path, price cache, market source, user id) + `get_ctx`
- `app/services/portfolio.py` - trading, valuation, watchlist and snapshot logic (`ServiceError`)
- `app/api/` - `health.py`, `portfolio.py`, `watchlist.py` routers
- `app/db/` - SQLite schema, init/seed, repository functions
- `app/llm/` - LLM chat (LiteLLM → OpenRouter), mock mode, `/api/chat` router
- `app/market/` - Market data subsystem (simulator / Massive, price cache, SSE stream)
- `tests/` - `api/`, `services/`, `db/`, `llm/`, `market/`; shared fixtures in `conftest.py`

## API

| Method | Path | Notes |
|---|---|---|
| GET | `/api/health` | `{status, market: source.status(), llm: {mock, configured}}` |
| GET | `/api/portfolio` | Cash, positions with live P&L, totals |
| POST | `/api/portfolio/trade` | `{ticker, quantity, side}` → `{trade, portfolio}`; 400 / 409 (no price) / 422 |
| GET | `/api/portfolio/history?limit=1000` | `{snapshots: [{recorded_at, total_value}]}`, 1 ≤ limit ≤ 5000 |
| GET | `/api/watchlist` | `{tickers: [...]}` with live price fields (null when unpriced) |
| POST | `/api/watchlist` | `{ticker}` → 201 item; 400 invalid/full (50), 409 duplicate |
| DELETE | `/api/watchlist/{ticker}` | 204; 404 if absent, 400 if malformed |
| POST | `/api/chat` | `{message}` → assistant message with executed `actions`; 503 if unconfigured |
| GET | `/api/chat/history?limit=50` | `{messages: [...]}` |
| GET | `/api/stream/prices` | SSE, all tracked tickers per event |

Errors are always `{"detail": "<message>"}`. Full shapes: `planning/TEAM_CONTRACT.md` §5.

## Environment Variables

| Var | Default | Notes |
|---|---|---|
| `FINALLY_DB_PATH` | `<repo>/db/finally.db` | Created and seeded on first start |
| `FINALLY_STATIC_DIR` | `<repo>/backend/static` | Mounted at `/` only if it exists |
| `OPENROUTER_API_KEY` | — | Missing and not mock → `/api/chat` returns 503 |
| `LLM_MOCK` | `false` | `true` → deterministic mock responses |
| `SNAPSHOT_INTERVAL_SECONDS` | `30` | Portfolio snapshot loop interval |
| `MASSIVE_API_KEY` | — | Set → real market data from Massive; otherwise the simulator |
| `MASSIVE_POLL_SECONDS` | `15` | Massive poll interval (minimum 1). Basic (free) keys switch to hourly end-of-day closes |

## Tests and lint

```bash
uv run --extra dev pytest -q                          # all tests (~10 s)
uv run --extra dev pytest --cov=app --cov-report=html # coverage
uv run --extra dev ruff check app/ tests/             # lint
uv run --extra dev ruff format .                      # format
```
