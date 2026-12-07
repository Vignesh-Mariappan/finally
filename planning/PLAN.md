# FinAlly — AI Trading Workstation

## Project Specification

## 1. Vision

FinAlly (Finance Ally) is a visually stunning AI-powered trading workstation that streams live market data, lets users trade a simulated portfolio, and integrates an LLM chat assistant that can analyze positions and execute trades on the user's behalf. It looks and feels like a modern Bloomberg terminal with an AI copilot.

This is the capstone project for an agentic AI coding course. It is built entirely by Coding Agents demonstrating how orchestrated AI agents can produce a production-quality full-stack application. Agents interact through files in `planning/`.

## 2. User Experience

### First Launch

The user runs a single Docker command (or a provided start script). A browser opens to `http://localhost:8000`. No login, no signup. They immediately see:

- A watchlist of 10 default tickers with live-updating prices in a grid
- $10,000 in virtual cash
- A dark, data-rich trading terminal aesthetic
- An AI chat panel ready to assist

### What the User Can Do

- **Watch prices stream** — prices flash green (uptick) or red (downtick) with subtle CSS animations that fade
- **View sparkline mini-charts** — price action beside each ticker in the watchlist, accumulated on the frontend from the SSE stream since page load (sparklines fill in progressively)
- **Click a ticker** to see a larger detailed chart in the main chart area
- **Buy and sell shares** — market orders only, instant fill at current price, no fees, no confirmation dialog
- **Monitor their portfolio** — a heatmap (treemap) showing positions sized by weight and colored by P&L, plus a P&L chart tracking total portfolio value over time
- **View a positions table** — ticker, quantity, average cost, current price, unrealized P&L, % change
- **Chat with the AI assistant** — ask about their portfolio, get analysis, and have the AI execute trades and manage the watchlist through natural language
- **Manage the watchlist** — add/remove tickers manually or via the AI chat

### Visual Design

- **Dark theme**: backgrounds around `#0d1117` or `#1a1a2e`, muted gray borders, no pure black
- **Price flash animations**: brief green/red background highlight on price change, fading over ~500ms via CSS transitions
- **Connection status indicator**: a small colored dot (green = connected, yellow = reconnecting, red = disconnected) visible in the header
- **Professional, data-dense layout**: inspired by Bloomberg/trading terminals — every pixel earns its place
- **Responsive but desktop-first**: optimized for wide screens, functional on tablet

### Color Scheme
- Accent Yellow: `#ecad0a`
- Blue Primary: `#209dd7`
- Purple Secondary: `#753991` (submit buttons)

## 3. Architecture Overview

### Single Container, Single Port

```
┌─────────────────────────────────────────────────┐
│  Docker Container (port 8000)                   │
│                                                 │
│  FastAPI (Python/uv)                            │
│  ├── /api/*          REST endpoints             │
│  ├── /api/stream/*   SSE streaming              │
│  └── /*              Static file serving         │
│                      (Next.js export)            │
│                                                 │
│  SQLite database (volume-mounted)               │
│  Background task: market data polling/sim        │
└─────────────────────────────────────────────────┘
```

- **Frontend**: Next.js with TypeScript, built as a static export (`output: 'export'`), served by FastAPI as static files
- **Backend**: FastAPI (Python), managed as a `uv` project
- **Database**: SQLite, single file at `db/finally.db`, volume-mounted for persistence
- **Real-time data**: Server-Sent Events (SSE) — simpler than WebSockets, one-way server→client push, works everywhere
- **AI integration**: LiteLLM → OpenRouter (Cerebras for fast inference), with structured outputs for trade execution
- **Market data**: Environment-variable driven — simulator by default, real data via Massive API if key provided

### Why These Choices

| Decision | Rationale |
|---|---|
| SSE over WebSockets | One-way push is all we need; simpler, no bidirectional complexity, universal browser support |
| Static Next.js export | Single origin, no CORS issues, one port, one container, simple deployment |
| SQLite over Postgres | No auth = no multi-user = no need for a database server; self-contained, zero config |
| Single Docker container | Students run one command; no docker-compose for production, no service orchestration |
| uv for Python | Fast, modern Python project management; reproducible lockfile; what students should learn |
| Market orders only | Eliminates order book, limit order logic, partial fills — dramatically simpler portfolio math |

---

## 4. Directory Structure

```
finally/
├── frontend/                 # Next.js TypeScript project (static export)
├── backend/                  # FastAPI uv project (Python)
│   └── db/                   # Schema definitions, seed data, migration logic
├── planning/                 # Project-wide documentation for agents
│   ├── PLAN.md               # This document
│   └── ...                   # Additional agent reference docs
├── scripts/
│   ├── start_mac.sh          # Launch Docker container (macOS/Linux)
│   ├── stop_mac.sh           # Stop Docker container (macOS/Linux)
│   ├── start_windows.ps1     # Launch Docker container (Windows PowerShell)
│   └── stop_windows.ps1      # Stop Docker container (Windows PowerShell)
├── test/                     # Playwright E2E tests + docker-compose.test.yml
├── db/                       # Volume mount target (SQLite file lives here at runtime)
│   └── .gitkeep              # Directory exists in repo; finally.db is gitignored
├── Dockerfile                # Multi-stage build (Node → Python)
├── docker-compose.yml        # Optional convenience wrapper
├── .env                      # Environment variables (gitignored, .env.example committed)
└── .gitignore
```

### Key Boundaries

- **`frontend/`** is a self-contained Next.js project. It knows nothing about Python. It talks to the backend via `/api/*` endpoints and `/api/stream/*` SSE endpoints. Internal structure is up to the Frontend Engineer agent.
- **`backend/`** is a self-contained uv project with its own `pyproject.toml`. It owns all server logic including database initialization, schema, seed data, API routes, SSE streaming, market data, and LLM integration. Internal structure is up to the Backend/Market Data agents.
- **`backend/db/`** contains schema SQL definitions and seed logic. The backend lazily initializes the database on first request — creating tables and seeding default data if the SQLite file doesn't exist or is empty.
- **`db/`** at the top level is the runtime volume mount point. The SQLite file (`db/finally.db`) is created here by the backend and persists across container restarts via Docker volume.
- **`planning/`** contains project-wide documentation, including this plan. All agents reference files here as the shared contract.
- **`test/`** contains Playwright E2E tests and supporting infrastructure (e.g., `docker-compose.test.yml`). Unit tests live within `frontend/` and `backend/` respectively, following each framework's conventions.
- **`scripts/`** contains start/stop scripts that wrap Docker commands.

---

## 5. Environment Variables

```bash
# Required: OpenRouter API key for LLM chat functionality
OPENROUTER_API_KEY=your-openrouter-api-key-here

# Optional: Massive (Polygon.io) API key for real market data
# If not set, the built-in market simulator is used (recommended for most users)
MASSIVE_API_KEY=

# Optional: Massive poll interval in seconds (default 15, minimum 1)
# Starter: 15, Developer: 5-15, Advanced: 2-5. Basic (free) keys switch to hourly end-of-day closes.
MASSIVE_POLL_SECONDS=15

# Optional: Set to "true" for deterministic mock LLM responses (testing)
LLM_MOCK=false
```

### Behavior

- If `MASSIVE_API_KEY` is set and non-empty → backend uses Massive REST API for market data
- If `MASSIVE_API_KEY` is absent or empty → backend uses the built-in market simulator
- If `LLM_MOCK=true` → backend returns deterministic mock LLM responses (for E2E tests)
- The backend reads `.env` from the project root (mounted into the container or read via docker `--env-file`)

---

## 6. Market Data

### Two Implementations, One Interface

Both the simulator and the Massive client implement the same abstract interface. The backend selects which to use based on the environment variable. All downstream code (SSE streaming, price cache, frontend) is agnostic to the source.

### Simulator (Default)

- Generates prices using geometric Brownian motion (GBM) with configurable drift and volatility per ticker
- Updates at ~500ms intervals
- Correlated moves across tickers (e.g., tech stocks move together)
- Occasional random "events" — sudden 2-5% moves on a ticker for drama, applied after the GBM step (~0.1% chance per ticker per tick)
- Starts from realistic seed prices (e.g., AAPL ~$190, GOOGL ~$175, etc.). Any other valid symbol gets a deterministic seed price ($50–300) derived from its name, so restarts and re-adds never make P&L jump
- Runs as an in-process background task — no external dependencies

### Massive API (Optional)

- REST API polling (not WebSocket) — simpler, works on all tiers
- Polls for the union of all watched tickers on a configurable interval
- Interval from `MASSIVE_POLL_SECONDS` (default 15s). Starter: 15s; Developer: 5-15s; Advanced: 2-5s
- Basic (free) keys have no snapshot access: the source detects this and switches to hourly end-of-day closes (prices are real but do not move)
- A bad key never falls back to the simulator; `source.status()` reports it so `/api/health` and the connection dot can show it
- Parses REST response into the same format as the simulator

### Shared Price Cache

- A single background task (simulator or Massive poller) writes to an in-memory price cache
- The cache holds the latest price, previous price, timestamp and reference price (previous close for Massive, session-open seed price for the simulator) for each ticker
- Ticker symbols are normalized (trimmed, upper-cased) everywhere and validated with `validate_ticker()` at API boundaries
- The set of priced tickers is **watchlist ∪ held positions**, kept in sync by `sync_tracked_tickers()` after every watchlist change and trade
- SSE streams read from this cache and push updates to connected clients
- This architecture supports future multi-user scenarios without changes to the data layer

### SSE Streaming

- Endpoint: `GET /api/stream/prices`
- Long-lived SSE connection; client uses native `EventSource` API
- The first message is `retry: 1000`. After that, **one event per change holds a map of every tracked ticker**, at most every ~500ms and only when the cache changed (in Massive mode, once per poll):

```
data: {"AAPL": {"ticker": "AAPL", "price": 190.5, "previous_price": 190.42, "timestamp": 1796305428.0,
       "change": 0.08, "change_percent": 0.042, "direction": "up",
       "reference_price": 190.0, "day_change": 0.5, "day_change_percent": 0.2632}, "MSFT": {...}}
```

- `change`, `change_percent`, `direction` are tick-to-tick (drive the flash). `day_change*` are versus `reference_price` (drive the watchlist change % column)
- A ticker missing from an event is no longer tracked; `{}` means nothing is tracked
- **Timestamps:** SSE uses Unix seconds (float). All REST endpoints and DB columns use ISO 8601 strings
- `: ping` comments are sent every 15s when idle so proxies keep the connection open
- Client handles reconnection automatically (EventSource has built-in retry)

---

## 7. Database

### SQLite with Lazy Initialization

The backend checks for the SQLite database on startup (or first request). If the file doesn't exist or tables are missing, it creates the schema and seeds default data. This means:

- No separate migration step
- No manual database setup
- Fresh Docker volumes start with a clean, seeded database automatically

### Schema

All tables include a `user_id` column defaulting to `"default"`. This is hardcoded for now (single-user) but enables future multi-user support without schema migration.

**users_profile** — User state (cash balance)
- `id` TEXT PRIMARY KEY (default: `"default"`)
- `cash_balance` REAL (default: `10000.0`)
- `created_at` TEXT (ISO timestamp)

**watchlist** — Tickers the user is watching
- `id` TEXT PRIMARY KEY (UUID)
- `user_id` TEXT (default: `"default"`)
- `ticker` TEXT
- `added_at` TEXT (ISO timestamp)
- UNIQUE constraint on `(user_id, ticker)`

**positions** — Current holdings (one row per ticker per user)
- `id` TEXT PRIMARY KEY (UUID)
- `user_id` TEXT (default: `"default"`)
- `ticker` TEXT
- `quantity` REAL (fractional shares supported)
- `avg_cost` REAL
- `updated_at` TEXT (ISO timestamp)
- UNIQUE constraint on `(user_id, ticker)`

**trades** — Trade history (append-only log)
- `id` TEXT PRIMARY KEY (UUID)
- `user_id` TEXT (default: `"default"`)
- `ticker` TEXT
- `side` TEXT (`"buy"` or `"sell"`)
- `quantity` REAL (fractional shares supported)
- `price` REAL
- `executed_at` TEXT (ISO timestamp)

**portfolio_snapshots** — Portfolio value over time (for P&L chart). Recorded every 30 seconds by a background task, and immediately after each trade execution.
- `id` TEXT PRIMARY KEY (UUID)
- `user_id` TEXT (default: `"default"`)
- `total_value` REAL
- `recorded_at` TEXT (ISO timestamp)

**chat_messages** — Conversation history with LLM
- `id` TEXT PRIMARY KEY (UUID)
- `user_id` TEXT (default: `"default"`)
- `role` TEXT (`"user"` or `"assistant"`)
- `content` TEXT
- `actions` TEXT (JSON — trades executed, watchlist changes made; null for user messages)
- `created_at` TEXT (ISO timestamp)

### Default Seed Data

- One user profile: `id="default"`, `cash_balance=10000.0`
- Ten watchlist entries: AAPL, GOOGL, MSFT, AMZN, TSLA, NVDA, META, JPM, V, NFLX

---

## 8. API Endpoints

### Market Data
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/stream/prices` | SSE stream of live price updates |

### Portfolio
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/portfolio` | Current positions, cash balance, total value, unrealized P&L |
| POST | `/api/portfolio/trade` | Execute a trade: `{ticker, quantity, side}` |
| GET | `/api/portfolio/history` | Portfolio value snapshots over time (for P&L chart) |

### Watchlist
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/watchlist` | Current watchlist tickers with latest prices |
| POST | `/api/watchlist` | Add a ticker: `{ticker}` |
| DELETE | `/api/watchlist/{ticker}` | Remove a ticker |

### Chat
| Method | Path | Description |
|--------|------|-------------|
| POST | `/api/chat` | Send a message, receive complete JSON response (message + executed actions) |

### System
| Method | Path | Description |
|--------|------|-------------|
| GET | `/api/health` | Health check (for Docker/deployment) |

---

## 9. LLM Integration

When writing code to make calls to LLMs, use cerebras-inference skill to use LiteLLM via OpenRouter to the `openrouter/openai/gpt-oss-120b` model with Cerebras as the inference provider. Structured Outputs should be used to interpret the results.

There is an OPENROUTER_API_KEY in the .env file in the project root.

### How It Works

When the user sends a chat message, the backend:

1. Loads the user's current portfolio context (cash, positions with P&L, watchlist with live prices, total portfolio value)
2. Loads recent conversation history from the `chat_messages` table
3. Constructs a prompt with a system message, portfolio context, conversation history, and the user's new message
4. Calls the LLM via LiteLLM → OpenRouter, requesting structured output, using the cerebras-inference skill
5. Parses the complete structured JSON response
6. Auto-executes any trades or watchlist changes specified in the response
7. Stores the message and executed actions in `chat_messages`
8. Returns the complete JSON response to the frontend (no token-by-token streaming — Cerebras inference is fast enough that a loading indicator is sufficient)

### Structured Output Schema

The LLM is instructed to respond with JSON matching this schema:

```json
{
  "message": "Your conversational response to the user",
  "trades": [
    {"ticker": "AAPL", "side": "buy", "quantity": 10}
  ],
  "watchlist_changes": [
    {"ticker": "PYPL", "action": "add"}
  ]
}
```

- `message` (required): The conversational text shown to the user
- `trades` (optional): Array of trades to auto-execute. Each trade goes through the same validation as manual trades (sufficient cash for buys, sufficient shares for sells)
- `watchlist_changes` (optional): Array of watchlist modifications

### Auto-Execution

Trades specified by the LLM execute automatically — no confirmation dialog. This is a deliberate design choice:
- It's a simulated environment with fake money, so the stakes are zero
- It creates an impressive, fluid demo experience
- It demonstrates agentic AI capabilities — the core theme of the course

If a trade fails validation (e.g., insufficient cash), the error is included in the chat response so the LLM can inform the user.

### System Prompt Guidance

The LLM should be prompted as "FinAlly, an AI trading assistant" with instructions to:
- Analyze portfolio composition, risk concentration, and P&L
- Suggest trades with reasoning
- Execute trades when the user asks or agrees
- Manage the watchlist proactively
- Be concise and data-driven in responses
- Always respond with valid structured JSON

### LLM Mock Mode

When `LLM_MOCK=true`, the backend returns deterministic mock responses instead of calling OpenRouter. This enables:
- Fast, free, reproducible E2E tests
- Development without an API key
- CI/CD pipelines

---

## 10. Frontend Design

### Layout

The frontend is a single-page application with a dense, terminal-inspired layout. The specific component architecture and layout system is up to the Frontend Engineer, but the UI should include these elements:

- **Watchlist panel** — grid/table of watched tickers with: ticker symbol, current price (flashing green/red on change), change % (`day_change_percent` from SSE: vs previous close with Massive, vs session open with the simulator), and a sparkline mini-chart (accumulated from SSE since page load)
- **Main chart area** — larger chart for the currently selected ticker, with at minimum price over time. Clicking a ticker in the watchlist selects it here.
- **Portfolio heatmap** — treemap visualization where each rectangle is a position, sized by portfolio weight, colored by P&L (green = profit, red = loss)
- **P&L chart** — line chart showing total portfolio value over time, using data from `portfolio_snapshots`
- **Positions table** — tabular view of all positions: ticker, quantity, avg cost, current price, unrealized P&L, % change
- **Trade bar** — simple input area: ticker field, quantity field, buy button, sell button. Market orders, instant fill.
- **AI chat panel** — docked/collapsible sidebar. Message input, scrolling conversation history, loading indicator while waiting for LLM response. Trade executions and watchlist changes shown inline as confirmations.
- **Header** — portfolio total value (updating live), connection status indicator, cash balance

### Technical Notes

- Use `EventSource` for SSE connection to `/api/stream/prices`
- Canvas-based charting library preferred (Lightweight Charts or Recharts) for performance
- Price flash effect: on receiving a new price, briefly apply a CSS class with background color transition, then remove it
- All API calls go to the same origin (`/api/*`) — no CORS configuration needed
- Tailwind CSS for styling with a custom dark theme

---

## 11. Docker & Deployment

### Multi-Stage Dockerfile

```
Stage 1: Node 20 slim
  - Copy frontend/
  - npm install && npm run build (produces static export)

Stage 2: Python 3.12 slim
  - Install uv
  - Copy backend/
  - uv sync (install Python dependencies from lockfile)
  - Copy frontend build output into a static/ directory
  - Expose port 8000
  - CMD: uvicorn serving FastAPI app
```

FastAPI serves the static frontend files and all API routes on port 8000.

### Docker Volume

The SQLite database persists via a named Docker volume:

```bash
docker run -v finally-data:/app/db -p 8000:8000 --env-file .env finally
```

The `db/` directory in the project root maps to `/app/db` in the container. The backend writes `finally.db` to this path.

### Start/Stop Scripts

**`scripts/start_mac.sh`** (macOS/Linux):
- Builds the Docker image if not already built (or if `--build` flag passed)
- Runs the container with the volume mount, port mapping, and `.env` file
- Prints the URL to access the app
- Optionally opens the browser

**`scripts/stop_mac.sh`** (macOS/Linux):
- Stops and removes the running container
- Does NOT remove the volume (data persists)

**`scripts/start_windows.ps1`** / **`scripts/stop_windows.ps1`**: PowerShell equivalents for Windows.

All scripts should be idempotent — safe to run multiple times.

### Optional Cloud Deployment

The container is designed to deploy to AWS App Runner, Render, or any container platform. A Terraform configuration for App Runner may be provided in a `deploy/` directory as a stretch goal, but is not part of the core build.

---

## 12. Testing Strategy

### Unit Tests (within `frontend/` and `backend/`)

**Backend (pytest)**:
- Market data: simulator generates valid prices, GBM math is correct, Massive API response parsing works, both implementations conform to the abstract interface
- Portfolio: trade execution logic, P&L calculations, edge cases (selling more than owned, buying with insufficient cash, selling at a loss)
- LLM: structured output parsing handles all valid schemas, graceful handling of malformed responses, trade validation within chat flow
- API routes: correct status codes, response shapes, error handling

**Frontend (React Testing Library or similar)**:
- Component rendering with mock data
- Price flash animation triggers correctly on price changes
- Watchlist CRUD operations
- Portfolio display calculations
- Chat message rendering and loading state

### E2E Tests (in `test/`)

**Infrastructure**: A separate `docker-compose.test.yml` in `test/` that spins up the app container plus a Playwright container. This keeps browser dependencies out of the production image.

**Environment**: Tests run with `LLM_MOCK=true` by default for speed and determinism.

**Key Scenarios**:
- Fresh start: default watchlist appears, $10k balance shown, prices are streaming
- Add and remove a ticker from the watchlist
- Buy shares: cash decreases, position appears, portfolio updates
- Sell shares: cash increases, position updates or disappears
- Portfolio visualization: heatmap renders with correct colors, P&L chart has data points
- AI chat (mocked): send a message, receive a response, trade execution appears inline
- SSE resilience: disconnect and verify reconnection

---

## 13. Review: Questions, Clarifications & Simplifications

*Added by doc review (2026-11-24). Items are cross-checked against the completed market data code in `backend/app/market/`. Each item should be resolved (decided and folded into the relevant section above) or explicitly deferred before the dependent component is built.*

### 13.1 Contradictions with the Built Market Data Layer

1. **"Daily change %" has no data source.** §10 asks for a daily change % in the watchlist, but `PriceUpdate.change_percent` is tick-to-tick (vs. the previous ~500ms price), and neither the simulator nor the cache tracks a session open. **Decide:** (a) measure change vs. the price at backend start (or page load), and call it "session change" in the UI; or (b) add an `open_price` to the cache, set on first sighting of each ticker. Option (a) on the frontend needs no backend change.
   **Resolved:** option (b) — every `PriceUpdate` carries `reference_price` and `day_change_percent` (Massive: previous close; simulator: session-open seed price). Folded into §6 and §10.
2. **The SSE event shape is different from what §6 describes.** §6 says "each SSE event contains ticker, price, …". The actual stream sends **one event per tick holding a map of all tickers**: `data: {"AAPL": {...}, "GOOGL": {...}}`. It only sends when the cache version changes, and it includes `change` and `change_percent`. Update §6 to document this exact payload, since it is the frontend contract.
   **Resolved:** §6 now documents the exact payload.
3. **The timestamp format is inconsistent.** SSE timestamps are Unix seconds (float), but every DB column is an ISO string. State which format each API returns (ISO is recommended for REST, Unix is fine for SSE) so the frontend doesn't need to guess.
   **Resolved:** SSE = Unix seconds; REST and DB = ISO 8601 (§6).

### 13.2 Unspecified Behavior (Needs a Decision)

4. **What happens to a held position whose ticker is removed from the watchlist?** If removing the ticker also removes it from the market data source and cache, the position has no price, so the portfolio value and heatmap break. **Recommendation:** the set of priced tickers = watchlist ∪ held positions. Removing a ticker from the watchlist only stops tracking it if no position is held. Selling a position to zero stops tracking it only if it isn't on the watchlist. Put this rule in one place, e.g. a `sync_tracked_tickers()` helper.
   **Resolved (market layer):** `sync_tracked_tickers(source, watchlist | held)` is built and tested. The watchlist and trade endpoints must call it.
5. **Ticker validation.** The simulator accepts any string and gives an unknown ticker a random seed price of $50–300 (`random.uniform`). So `ZZZZ` or a typo becomes tradable, and its price **resets to a new random value on every restart**, which makes P&L jump. **Decide:** (a) allow any `^[A-Z]{1,5}$` ticker and accept this behavior; (b) restrict the simulator to a known universe, such as `SEED_PRICES` plus a curated list of about 50 tickers; or (c) store the last known price in the DB on restart. (b) is the simplest and the most predictable for the demo and the LLM.
   **Resolved:** a variant of (a) — `validate_ticker()` enforces `^[A-Z][A-Z0-9]{0,5}(\.[A-Z]{1,2})?$`, and unknown symbols get a deterministic CRC32-based seed price, so restarts and re-adds no longer jump. A curated universe was rejected because Massive mode must accept any real symbol. Persisting last prices (c) is deferred.
6. **Trade price when the cache has no price yet.** For example, a ticker was just added, or Massive mode hasn't completed its first poll. Specify that the trade is rejected with a 4xx and a clear message.
   **Resolved (contract):** `cache.get_price()` returns `None`; the trade endpoint must answer 409 with a clear message.
7. **Trade validation rules aren't fully listed.** Spell them out: quantity > 0; is there a minimum or step for fractional shares (e.g., 0.0001)?; side ∈ {buy, sell}; ticker normalized to uppercase. When a sell brings quantity to ~0, delete the position row (use a float epsilon). Also, is `avg_cost` left unchanged on a sell? (It should be, under standard average-cost accounting.)
8. **Atomicity of LLM multi-trade responses.** If the LLM returns 3 trades and #2 fails, do #1 and #3 still run? **Recommendation:** run them in order, independently, and report per-trade success or failure in `actions`. That's simpler than all-or-nothing and matches "the error is included in the chat response".
9. **The LLM error feedback loop is vague.** "The error is included in the chat response so the LLM can inform the user" implies a second LLM call after execution. **Simplify:** skip the second call. Return the LLM's `message` plus a structured `actions` result list (with per-item errors), and let the frontend show failures inline. The LLM then sees those results in the conversation history on the next turn.
10. **Chat history window.** "Recent conversation history" needs a number. **Recommendation:** the last 20 messages. Also say whether the stored `actions` JSON is passed back to the LLM, which is useful context.
11. **`/api/portfolio` response shape.** Define the JSON now, because the frontend, the LLM context builder and the E2E tests all depend on it. For example: `{cash_balance, total_value, positions: [{ticker, quantity, avg_cost, current_price, market_value, unrealized_pnl, unrealized_pnl_pct}], total_unrealized_pnl}`. Do the same for `/api/watchlist`, `/api/portfolio/history`, `/api/chat` and the error format (e.g., `{"detail": "..."}`, FastAPI's default).
12. **Portfolio snapshot retention.** One snapshot every 30s is about 2,900 rows per day, forever. That's fine for SQLite, but the P&L chart endpoint should probably limit or downsample the data (e.g., `?limit=`). Also: should a snapshot be recorded on startup, so the chart isn't empty for the first 30s?
13. **Mock LLM behavior.** E2E tests depend on `LLM_MOCK=true`, but its responses aren't defined. Specify a small deterministic mapping, e.g., a message containing "buy" → `{"trades":[{"ticker":"AAPL","side":"buy","quantity":1}]}`, "add" → a watchlist add, anything else → a plain message. That makes the E2E chat scenario writable.
14. **Header portfolio value "updating live".** Is it recomputed on the frontend from SSE prices × positions, or by polling `/api/portfolio`? **Recommendation:** compute it on the frontend from SSE and positions, and refetch the portfolio after every trade or chat action.

### 13.3 Smaller Clarifications

15. **The `users_profile` table** has no `user_id` column (its `id` acts as the user ID), which goes against the claim that "all tables include a `user_id` column". Fix the wording.
16. **Env loading inside Docker.** `--env-file` already injects the variables, so the backend shouldn't also need to read `.env` from the project root (there is no project root in the container). Specify: env vars are the source of truth, with `python-dotenv` only as a fallback for local dev.
17. **Massive poll interval** should be configurable through an env var (e.g., `MASSIVE_POLL_SECONDS`, default 15). §5 doesn't list it.
   **Resolved:** `MASSIVE_POLL_SECONDS` (default 15, minimum 1), listed in §5.
18. **A missing `OPENROUTER_API_KEY`** while `LLM_MOCK=false` should not crash startup. The chat endpoint should return a clear error, so the rest of the app still works without a key.
19. **Static serving and SPA routing.** With `output: 'export'` and a single page, mount `StaticFiles(html=True)` at `/` **after** the API routers so it can't shadow `/api/*`.
20. **Code issue (not plan):** `stream.py` creates `router` at module level, and `create_stream_router()` adds routes to that shared object. Calling the factory twice (e.g., in tests) registers duplicate routes. Move `APIRouter(...)` inside the factory.
   **Resolved:** the router is created inside the factory.

### 13.4 Opportunities to Simplify

- **Drop the `docker-compose.yml`** at the root. The start scripts already wrap `docker run`, so a second way to launch adds docs and maintenance for no gain. Keep the compose file only in `test/`.
- **Drop the separate `start/stop_windows.ps1`** unless Windows students are a known audience. Alternatively, note that `docker run` works the same in PowerShell, and document the one-liner instead.
- **Use one charting library.** Pick Lightweight Charts for the main chart and the P&L chart, and draw sparklines as plain inline SVG polylines, with no library. Building the treemap from a simple squarified algorithm (or Recharts `Treemap`) is the only other visual. Avoid pulling in both Recharts and Lightweight Charts.
- **Skip the `watchlist` UUID `id`.** `(user_id, ticker)` is already unique and can be the primary key. The same applies to `positions`. This removes UUID generation and lookup indirection. Keep UUIDs only on the append-only tables (`trades`, `chat_messages`, `portfolio_snapshots`).
- **Consider dropping the trade-time snapshot.** Take snapshots only from the 30s background loop, and skip the "immediately after each trade" rule. With a 30s cadence the chart still updates quickly, and it removes a cross-module dependency between trading and snapshots. (Minor; keep it if the trade-time snapshot is wanted for the demo.)
- **The frontend unit test scope** in §12 is broad for a capstone. Focus on pure logic (P&L math, the flash-trigger hook, SSE parsing) and leave rendering to the Playwright E2E tests.
- **Explicitly out of scope (state it, so agents don't build it):** auth, multiple users, limit orders, trade history UI, chat streaming, DB migrations beyond create-if-missing, and resetting the portfolio. Or decide whether a "reset portfolio" button is wanted, since it's very handy for demos.
