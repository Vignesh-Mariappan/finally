# FinAlly — Team Build Contract

**Status:** Binding for the agent team building the rest of the platform (written 2026-12-08).
This resolves the open items of PLAN.md §13.2–13.4 using that section's recommendations.
Where this file and PLAN.md disagree, **this file wins**. If you need to change the contract,
message the lead and every affected teammate first — never change a shape silently.

---

## 1. Team, ownership, and boundaries

Each file has exactly one owner. Edit only files you own; ask the owner for anything else.

| Member (agent name) | Owns |
|---|---|
| `db-engineer` | `backend/app/db/**`, `backend/tests/db/**` |
| `backend-engineer` | `backend/app/main.py`, `backend/app/config.py`, `backend/app/context.py`, `backend/app/api/**`, `backend/app/services/**`, `backend/tests/api/**`, `backend/tests/services/**`, `backend/tests/conftest.py`, `backend/pyproject.toml` + `uv.lock`, `backend/CLAUDE.md`, `backend/README.md` |
| `llm-engineer` | `backend/app/llm/**`, `backend/tests/llm/**` |
| `frontend-engineer` | `frontend/**` |
| `devops-engineer` | `Dockerfile`, `.dockerignore`, `scripts/**`, `db/.gitkeep`, `.env.example`, root `.gitignore`, root `README.md` |
| `integration-tester` | `test/**` (Playwright project, `docker-compose.test.yml`), `planning/E2E_REPORT.md` |
| lead | `planning/TEAM_CONTRACT.md`, `backend/app/market/**` (done — do not modify; report bugs to lead) |

- Need a new Python dependency? Ask `backend-engineer` to `uv add` it (one owner of the lockfile).
- **Do not `git commit`, push, or create branches.** The lead handles git.
- Everyone writes unit tests for their own code. `integration-tester` owns E2E.

### Environment notes for every agent
- Run uv with `UV_CACHE_DIR=$TMPDIR/uv-cache` (the sandbox blocks `~/.cache/uv`). Backend is pinned to Python 3.12.
- Backend tests: `cd backend && UV_CACHE_DIR=$TMPDIR/uv-cache uv run --extra dev pytest -q`; lint: `uv run --extra dev ruff check app/ tests/`.
- The Docker socket and binding local ports may be blocked by the sandbox; if so, rerun that one command with the sandbox disabled.
- `.env` at the repo root has `OPENROUTER_API_KEY`. Never print, log, or copy its value.

---

## 2. Backend layout and runtime wiring

```
backend/app/
  config.py      # Settings from env (python-dotenv loads repo-root .env as a fallback only)
  context.py     # AppContext dataclass shared by all services
  main.py        # create_app(); lifespan; routers; static files mounted LAST at "/"
  market/        # done
  db/            # schema.sql, connection + init/seed, repositories
  services/      # portfolio.py (trade, valuation, watchlist, snapshots)
  api/           # portfolio.py, watchlist.py, health.py routers
  llm/           # client, schemas, prompt, mock, chat service, chat router
```

### Env vars (read in `config.py`)
| Var | Default | Notes |
|---|---|---|
| `FINALLY_DB_PATH` | `<repo>/db/finally.db` | Docker sets `/app/db/finally.db` |
| `FINALLY_STATIC_DIR` | `<repo>/backend/static` | Docker sets `/app/static`; if dir is missing, skip mounting (API still works) |
| `OPENROUTER_API_KEY` | — | Missing + not mock → chat returns 503; app still starts |
| `LLM_MOCK` | `false` | `"true"` (case-insensitive) → deterministic mock |
| `MASSIVE_API_KEY`, `MASSIVE_POLL_SECONDS` | — | Consumed by `app.market` factory |
| `SNAPSHOT_INTERVAL_SECONDS` | `30` | Lets tests speed the loop up |

Env vars are the source of truth; `.env` is loaded with `load_dotenv(override=False)` for local dev only.

### `AppContext` (`app/context.py`, owned by backend-engineer)
```python
@dataclass
class AppContext:
    db_path: str
    price_cache: PriceCache
    market_source: MarketDataSource
    user_id: str = "default"
```
Stored on `app.state.ctx`. Routers get it through a dependency `get_ctx(request) -> AppContext`.

### Lifespan (in `main.py`)
1. `init_db(db_path)` (create tables + seed if needed).
2. Build cache + `create_market_data_source(cache)`; `await source.start(watchlist ∪ held tickers)`.
3. Record one portfolio snapshot at startup (after the first prices arrive or immediately with avg-cost fallback).
4. Start the snapshot loop (`SNAPSHOT_INTERVAL_SECONDS`).
5. On shutdown: cancel the loop, `await source.stop()`.

Router order: `/api/health`, `/api/portfolio*`, `/api/watchlist*`, `/api/chat*`, `/api/stream/prices`, then `StaticFiles(directory=static, html=True)` mounted at `/` **last**.

---

## 3. Database layer (`app/db`, owned by db-engineer)

stdlib `sqlite3`, one short-lived connection per operation (`connect(db_path)` sets
`row_factory=sqlite3.Row`, `PRAGMA foreign_keys=ON`, `journal_mode=WAL`, `busy_timeout=5000`).
Functions are **synchronous**; services call them directly (they are fast). All timestamps
stored as ISO 8601 UTC strings (`datetime.now(timezone.utc).isoformat()`).

Schema per PLAN §7 (UUID text ids, `user_id` default `"default"`, UNIQUE `(user_id, ticker)` on
`watchlist` and `positions`; `users_profile.id` is the user id). Add indexes on
`portfolio_snapshots(user_id, recorded_at)` and `chat_messages(user_id, created_at)`.
Seed: profile `default` with cash 10000.0, watchlist AAPL, GOOGL, MSFT, AMZN, TSLA, NVDA, META, JPM, V, NFLX
(in that order). `init_db` is idempotent and creates the parent directory if missing.

Required API (`from app.db import ...`):
```python
def init_db(db_path: str) -> None
def get_cash(db_path, user_id="default") -> float
def list_watchlist(db_path, user_id="default") -> list[dict]          # [{ticker, added_at}] ordered by added_at, then rowid
def add_watchlist(db_path, ticker, user_id="default") -> dict          # raises AlreadyExistsError
def remove_watchlist(db_path, ticker, user_id="default") -> None       # raises NotFoundError
def list_positions(db_path, user_id="default") -> list[dict]           # [{ticker, quantity, avg_cost, updated_at}]
def get_position(db_path, ticker, user_id="default") -> dict | None
def apply_trade(db_path, ticker, side, quantity, price, user_id="default") -> dict
    # ONE transaction (BEGIN IMMEDIATE): checks cash / shares, updates cash, upserts or deletes the
    # position, inserts the trade row. Returns the trade {id, ticker, side, quantity, price, executed_at}.
    # Raises InsufficientCashError / InsufficientSharesError (subclasses of TradeRejectedError, with a
    # human-readable message). Rules in §4.
def list_trades(db_path, user_id="default", limit=100) -> list[dict]
def record_snapshot(db_path, total_value, user_id="default") -> dict
def list_snapshots(db_path, user_id="default", limit=1000) -> list[dict]   # oldest→newest, the most recent `limit`
def add_chat_message(db_path, role, content, actions: dict | None = None, user_id="default") -> dict
def list_chat_messages(db_path, user_id="default", limit=20) -> list[dict] # oldest→newest, the most recent `limit`; actions decoded
```
Errors live in `app/db/errors.py`: `DBError` → `NotFoundError`, `AlreadyExistsError`, `TradeRejectedError` → `InsufficientCashError`, `InsufficientSharesError`.

---

## 4. Trading rules (enforced in services + `apply_trade`)

- `ticker`: `validate_ticker()` from `app.market` → 400 on `ValueError`.
- `side`: `"buy"` or `"sell"` after `.strip().lower()` → else 400.
- `quantity`: finite, `> 0`, rounded to 4 decimals; if it rounds to 0 → 400. Max 1,000,000 → else 400.
- Price: `cache.get_price(ticker)`; `None` → **409** `"No price available yet for XYZ; try again in a moment"`.
- Buy: cost = qty × price; reject if `cost > cash + 1e-9` (400, "Insufficient cash: need $X, have $Y").
  New avg_cost = (q·a + dq·p)/(q + dq).
- Sell: reject if `qty > held + 1e-9` (400, "Insufficient shares: have N AAPL"). avg_cost **unchanged**.
  If the remaining quantity `< 1e-6`, delete the position row.
- Trading a ticker that is not on the watchlist is allowed (it becomes tracked via positions).
- After every successful trade: `sync_tracked_tickers(source, watchlist ∪ held)` and record a snapshot.
- LLM multi-trade responses run **in order, independently**; each gets its own success or failure.

Services (`app/services/portfolio.py`, backend-engineer) — the LLM layer calls these, never the DB directly for trades/watchlist:
```python
class ServiceError(Exception):  status_code: int; detail: str
async def execute_trade(ctx, ticker, side, quantity) -> dict        # {"trade": {...}, "portfolio": {...}}
def get_portfolio(ctx) -> dict                                       # shape in §5
async def add_ticker(ctx, ticker) -> dict                            # watchlist item (shape in §5)
async def remove_ticker(ctx, ticker) -> None
def get_watchlist(ctx) -> list[dict]
def record_portfolio_snapshot(ctx) -> dict
```

---

## 5. REST API (all JSON; errors are `{"detail": "<message>"}`; REST timestamps are ISO 8601)

### `GET /api/health` → 200
```json
{"status": "ok", "market": {"source": "simulator", "running": true, "healthy": true},
 "llm": {"mock": false, "configured": true}}
```

### `GET /api/portfolio` → 200
```json
{
  "cash_balance": 8095.0,
  "positions_value": 1905.0,
  "total_value": 10000.0,
  "total_cost_basis": 1900.0,
  "total_unrealized_pnl": 5.0,
  "total_unrealized_pnl_pct": 0.2632,
  "positions": [
    {"ticker": "AAPL", "quantity": 10.0, "avg_cost": 190.0, "current_price": 190.5,
     "market_value": 1905.0, "cost_basis": 1900.0, "unrealized_pnl": 5.0,
     "unrealized_pnl_pct": 0.2632, "weight": 1.0, "updated_at": "2026-12-08T10:00:00+00:00"}
  ]
}
```
- `*_pct` values are **percent** (0.2632 means 0.2632%), matching SSE `change_percent`.
- If no price is cached, `current_price` is `null` and valuation falls back to `avg_cost`.
- `weight` = market_value / positions_value (0 when there are no positions). Positions are sorted by market_value, largest first.

### `POST /api/portfolio/trade` body `{"ticker": "AAPL", "quantity": 10, "side": "buy"}`
→ 200 `{"trade": {"id", "ticker", "side", "quantity", "price", "executed_at"}, "portfolio": <GET /api/portfolio shape>}`
Errors: 400 (validation, insufficient cash or shares), 409 (no price), 422 (malformed body).

### `GET /api/portfolio/history?limit=1000` → 200
`{"snapshots": [{"recorded_at": "...", "total_value": 10000.0}, ...]}` oldest→newest, `1 ≤ limit ≤ 5000`.

### `GET /api/watchlist` → 200
```json
{"tickers": [{"ticker": "AAPL", "added_at": "...", "price": 190.5, "previous_price": 190.42,
  "change": 0.08, "change_percent": 0.042, "direction": "up",
  "reference_price": 190.0, "day_change": 0.5, "day_change_percent": 0.2632}]}
```
Price fields are `null` when the cache has no price yet. Order = watchlist order.

### `POST /api/watchlist` body `{"ticker": "PYPL"}` → 201 with one watchlist item (same shape as above)
Errors: 400 invalid ticker or watchlist full (max 50), 409 already present (`"PYPL is already in the watchlist"`).
Calls `sync_tracked_tickers` afterwards.

### `DELETE /api/watchlist/{ticker}` → 204
404 if not in the watchlist. Calls `sync_tracked_tickers` afterwards (a held position stays priced).

### `POST /api/chat` body `{"message": "Buy 5 AAPL"}` (1–2000 chars, else 422) → 200
```json
{
  "id": "uuid", "role": "assistant", "created_at": "...",
  "message": "Done — bought 5 AAPL at $190.50.",
  "actions": {
    "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 5, "status": "executed",
                "price": 190.5, "error": null}],
    "watchlist_changes": [{"ticker": "PYPL", "action": "add", "status": "failed",
                           "error": "PYPL is already in the watchlist"}]
  }
}
```
- `status` ∈ `"executed" | "failed"`; `price` only for executed trades; `error` only for failed.
- Both arrays are always present (possibly empty).
- No API key and not mock → **503** `{"detail": "AI assistant is not configured (OPENROUTER_API_KEY missing)"}`.
- LLM call or parse failure → 200 with a friendly assistant message, empty actions (logged server-side); never a 500.
- The user message is stored before the LLM call; the assistant message is stored with `actions` after execution.

### `GET /api/chat/history?limit=50` → 200
`{"messages": [{"id", "role", "content", "actions", "created_at"}]}` oldest→newest (`actions` null for user messages).
The frontend uses this to restore the chat on page load.

---

## 6. LLM (`app/llm`, owned by llm-engineer)

- Use the `cerebras-inference` skill: LiteLLM, model `openrouter/openai/gpt-oss-120b`,
  `extra_body={"provider": {"order": ["cerebras"]}}`, `reasoning_effort="low"`, Pydantic structured output.
  Run the blocking `completion` in a thread (`asyncio.to_thread`), timeout ~30s.
- Structured output model: `{message: str, trades: list[{ticker, side, quantity}] = [], watchlist_changes: list[{ticker, action: "add"|"remove"}] = []}`.
- Context: cash, total value, positions with P&L, watchlist with live prices + day change %.
  History: the **last 20** messages from `chat_messages`; assistant turns include a compact summary of their `actions` results so the model sees past failures.
- No second LLM call after execution — the response's `actions` carries per-item results.
- Exposes `create_chat_router() -> APIRouter` (prefix `/api/chat`, uses `get_ctx` from `app.context`) and `async def handle_chat(ctx, message) -> dict`.

### Mock mode (`LLM_MOCK=true`) — deterministic, for E2E tests
Match on the lowercased, trimmed message, first rule wins:
| Pattern | Response |
|---|---|
| `buy <qty> <ticker>` (e.g. `buy 5 aapl`) | trade buy, message `"Mock: buying <qty> <TICKER>."` |
| `sell <qty> <ticker>` | trade sell, message `"Mock: selling <qty> <TICKER>."` |
| `add <ticker>` / `watch <ticker>` | watchlist add, message `"Mock: adding <TICKER> to your watchlist."` |
| `remove <ticker>` / `unwatch <ticker>` | watchlist remove, message `"Mock: removing <TICKER> from your watchlist."` |
| anything else | no actions, message `"Mock: I'm FinAlly, your AI trading assistant. You have $<cash, 2dp, thousands sep> in cash."` |
Mock responses run through exactly the same execution and persistence path as real ones.

---

## 7. Frontend (owned by frontend-engineer)

- Next.js + TypeScript, `output: 'export'`, App Router, Tailwind, build output in `frontend/out/`.
  For `npm run dev`, proxy `/api/*` to `http://localhost:8000` with `rewrites()` only when `NODE_ENV=development` (rewrites are invalid in export builds).
- Charts: **Lightweight Charts** for the main ticker chart and the P&L chart; sparklines as inline SVG;
  treemap via a small squarified layout (no extra chart library).
- Header total value = cash + Σ(qty × live SSE price, else avg_cost); refetch `/api/portfolio` after
  every trade, chat response with actions, and every 15s. Refetch the watchlist after chat watchlist actions.
- Connection dot: green = `EventSource` open and data within 5s; yellow = connecting/reconnecting; red = closed or `/api/health` reports market `healthy: false`.
- Stable `data-testid` hooks for E2E (use exactly these):
  `header-total-value`, `header-cash`, `connection-status` (with `data-status="connected|reconnecting|disconnected"`),
  `watchlist`, `watchlist-row-<TICKER>`, `watchlist-price-<TICKER>`, `watchlist-add-input`, `watchlist-add-button`, `watchlist-remove-<TICKER>`,
  `main-chart`, `selected-ticker`,
  `trade-ticker-input`, `trade-quantity-input`, `trade-buy-button`, `trade-sell-button`, `trade-error`,
  `positions-table`, `position-row-<TICKER>`, `heatmap`, `heatmap-cell-<TICKER>`, `pnl-chart`,
  `chat-panel`, `chat-input`, `chat-send-button`, `chat-loading`, `chat-message` (each message, with `data-role`), `chat-action` (each inline action, with `data-status`).
- Price flash: add `flash-up` / `flash-down` class on change, remove after ~500ms.

---

## 8. Docker, scripts, E2E (devops-engineer, integration-tester)

- Multi-stage Dockerfile per PLAN §11: `node:20-slim` builds `frontend/out`; `python:3.12-slim` + uv,
  `uv sync --frozen --no-dev`, copy `frontend/out` → `/app/static`, `ENV FINALLY_DB_PATH=/app/db/finally.db FINALLY_STATIC_DIR=/app/static`,
  `EXPOSE 8000`, `HEALTHCHECK` on `/api/health`, CMD `uvicorn app.main:app --host 0.0.0.0 --port 8000`.
  `app.main` must expose a module-level `app = create_app()`.
- Image name `finally`, container name `finally`, volume `finally-data:/app/db`, `--env-file .env`.
- **No root `docker-compose.yml`** (PLAN §13.4); compose lives only in `test/docker-compose.test.yml`.
- Scripts: `scripts/start_mac.sh`, `stop_mac.sh`, `start_windows.ps1`, `stop_windows.ps1` — idempotent; start supports `--build` and prints the URL.
- E2E: `test/docker-compose.test.yml` runs the app (`LLM_MOCK=true`, no persistent volume) plus a
  `mcr.microsoft.com/playwright` container running the specs against `http://app:8000`. Also support
  running locally (`BASE_URL=http://localhost:8000 npx playwright test`).

## 9. Out of scope
Auth, multiple users, limit orders, trade-history UI, chat token streaming, DB migrations beyond create-if-missing, portfolio reset, Terraform/cloud deploy.
