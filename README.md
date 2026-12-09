# FinAlly — AI Trading Workstation

A visually stunning AI-powered trading workstation that streams live market data, simulates portfolio trading, and integrates an LLM chat assistant that can analyze positions and execute trades via natural language.

Built entirely by coding agents as a capstone project for an agentic AI coding course.

## Features

- **Live price streaming** via SSE with green/red flash animations
- **Simulated portfolio** — $10k virtual cash, market orders, instant fills
- **Portfolio visualizations** — heatmap (treemap), P&L chart, positions table
- **AI chat assistant** — analyzes holdings, suggests and auto-executes trades
- **Watchlist management** — track tickers manually or via AI
- **Dark terminal aesthetic** — Bloomberg-inspired, data-dense layout

## Quick Start

Requires [Docker](https://www.docker.com/products/docker-desktop/).

```bash
cp .env.example .env          # then set OPENROUTER_API_KEY (optional, enables AI chat)
./scripts/start_mac.sh        # macOS / Linux
```

```powershell
Copy-Item .env.example .env
.\scripts\start_windows.ps1   # Windows PowerShell
```

Open **http://localhost:8000**. The start script builds the image on first run, waits for the app to report healthy, then opens your browser.

To stop: `./scripts/stop_mac.sh` (or `.\scripts\stop_windows.ps1`). Your portfolio is kept in the `finally-data` Docker volume and survives restarts and rebuilds.

### Scripts

| Script | What it does |
|---|---|
| `scripts/start_mac.sh [--build] [--no-open]` | Builds the `finally` image if missing (or always with `--build`), replaces any existing `finally` container, runs it on port 8000 with the `finally-data` volume and `--env-file .env`, waits for `/api/health`, prints the URL, opens the browser unless `--no-open`. Creates `.env` from `.env.example` if missing. |
| `scripts/stop_mac.sh` | Removes the `finally` container; keeps the volume. |
| `scripts/start_windows.ps1 [-Build] [-NoOpen]` | PowerShell equivalent (also accepts `--build` / `--no-open`). |
| `scripts/stop_windows.ps1` | PowerShell equivalent of `stop_mac.sh`. |

All scripts are idempotent. `FINALLY_PORT`, `FINALLY_IMAGE`, `FINALLY_CONTAINER` and `FINALLY_VOLUME` override the defaults (`8000`, `finally`, `finally`, `finally-data`).

To wipe all data: `./scripts/stop_mac.sh && docker volume rm finally-data`.

### Plain Docker

```bash
docker build -t finally .
docker run -d --name finally -p 8000:8000 -v finally-data:/app/db --env-file .env finally
```

## Environment Variables

Set these in `.env` at the repo root (see [.env.example](.env.example)). Real environment variables take precedence over `.env`.

| Variable | Default | Description |
|---|---|---|
| `OPENROUTER_API_KEY` | — | OpenRouter key for AI chat. Without it the app runs normally but `/api/chat` returns 503. |
| `MASSIVE_API_KEY` | — | Massive (Polygon.io) key for real market data. Empty → built-in GBM simulator. |
| `MASSIVE_POLL_SECONDS` | `15` | Massive poll interval (minimum 1). |
| `LLM_MOCK` | `false` | `true` → deterministic mock assistant (E2E tests; no API key needed). |
| `SNAPSHOT_INTERVAL_SECONDS` | `30` | How often portfolio value snapshots are recorded for the P&L chart. |
| `FINALLY_DB_PATH` | `db/finally.db` (Docker: `/app/db/finally.db`) | SQLite file location. Created and seeded on first start. |
| `FINALLY_STATIC_DIR` | `backend/static` (Docker: `/app/static`) | Built frontend served at `/`. If missing, only the API is served. |
| `FINALLY_EXTRA_CA_CERT` | — | Host path to extra CA certificate(s) to trust (see below). Read by the start scripts. |

### Behind a TLS-inspecting proxy (optional)

If your network re-signs HTTPS traffic with its own root CA, outbound calls from the container (OpenRouter, Massive) fail with `CERTIFICATE_VERIFY_FAILED`, and chat replies with "couldn't reach my analysis engine". To fix it, export that root CA as a PEM file and point `FINALLY_EXTRA_CA_CERT` at it, either in your shell or in `.env`:

```bash
FINALLY_EXTRA_CA_CERT=/path/to/extra-ca.pem ./scripts/start_mac.sh
```

The start scripts mount the file read-only at `/etc/finally/extra-ca.pem`. At startup the container appends it to a copy of the default (certifi) bundle and sets `SSL_CERT_FILE` / `REQUESTS_CA_BUNDLE`. Include only the extra root certificate(s), not a whole system keychain dump, and never commit the file. With plain `docker run`, add `-v /path/to/extra-ca.pem:/etc/finally/extra-ca.pem:ro -e FINALLY_EXTRA_CA_CERT=/etc/finally/extra-ca.pem`.

## Architecture

One Docker container, one port (8000):

```
Browser ──HTTP/SSE──▶ FastAPI (uvicorn, port 8000)
                       ├── /api/health, /api/portfolio*, /api/watchlist*, /api/chat*
                       ├── /api/stream/prices        SSE price stream
                       ├── /                         Next.js static export (/app/static)
                       ├── market data               GBM simulator or Massive REST poller → in-memory price cache
                       ├── LLM                       LiteLLM → OpenRouter (Cerebras), structured outputs
                       └── SQLite                    /app/db/finally.db on the finally-data volume
```

- **Frontend**: Next.js (TypeScript, Tailwind, static export), Lightweight Charts.
- **Backend**: FastAPI (Python 3.12, uv), SSE streaming, background snapshot loop.
- **Database**: SQLite, created and seeded on startup ($10,000 cash, 10 default tickers).
- **Image**: multi-stage build — `node:20-slim` builds `frontend/out`, `python:3.12-slim` + uv runs the backend as an unprivileged user, with a `HEALTHCHECK` on `/api/health`.

The full specification lives in [planning/PLAN.md](planning/PLAN.md); the binding team contract (API shapes, ownership) is [planning/TEAM_CONTRACT.md](planning/TEAM_CONTRACT.md).

## Development

### Backend

```bash
cd backend
uv sync --extra dev                                   # install deps incl. test/lint tools
uv run --extra dev pytest -q                          # unit tests
uv run --extra dev ruff check app/ tests/             # lint
uv run uvicorn app.main:app --reload --port 8000      # API on http://localhost:8000
uv run market_data_demo.py                            # terminal demo of the price simulator
```

Locally the DB is `db/finally.db` and `.env` is read from the repo root. To serve a built frontend from the dev backend, point `FINALLY_STATIC_DIR` at `../frontend/out`.

### Frontend

```bash
cd frontend
npm install
npm run dev          # http://localhost:3000, proxies /api/* to http://localhost:8000
npm run build        # static export into frontend/out/
```

Run the backend alongside `npm run dev` for live data.

### End-to-end tests

Playwright tests live in `test/` (details in [test/README.md](test/README.md)):

```bash
./test/run-e2e.sh docker   # production image (LLM_MOCK=true, throwaway DB) + Playwright container
./test/run-e2e.sh local    # local uvicorn on a temp DB; needs frontend/out built
./test/run-e2e.sh remote   # against an app already running at $BASE_URL (default http://localhost:8000)
```

The docker mode wraps `docker compose -f test/docker-compose.test.yml up --build --abort-on-container-exit --exit-code-from playwright`. Use `LLM_MOCK=true` for deterministic chat responses.

## Project Structure

```
finally/
├── frontend/            # Next.js app (static export → frontend/out)
├── backend/             # FastAPI uv project
│   ├── app/market/      # Simulator, Massive client, price cache, SSE
│   ├── app/db/          # SQLite schema, seed, repositories
│   ├── app/services/    # Trading, valuation, watchlist, snapshots
│   ├── app/api/         # REST routers
│   ├── app/llm/         # Chat: LiteLLM client, prompt, mock, router
│   └── tests/           # pytest suite
├── test/                # Playwright E2E + docker-compose.test.yml
├── scripts/             # start/stop scripts (mac/Linux + Windows)
├── db/                  # Local SQLite location (volume mount target in Docker)
├── planning/            # Specification and team contracts
├── Dockerfile           # Multi-stage build (Node → Python)
└── .env.example         # Configuration template
```

## License

See [LICENSE](LICENSE).
