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

## Architecture

Single Docker container serving everything on port 8000:

- **Frontend**: Next.js (static export) with TypeScript and Tailwind CSS
- **Backend**: FastAPI (Python/uv) with SSE streaming
- **Database**: SQLite with lazy initialization
- **AI**: LiteLLM → OpenRouter (Cerebras inference) with structured outputs
- **Market data**: Built-in GBM simulator (default) or Massive API (optional)

## Project Status

| Component | Status |
|---|---|
| Market data (simulator, Massive client, price cache, SSE stream) | ✅ Complete — 73 tests passing ([summary](planning/MARKET_DATA_SUMMARY.md)) |
| Backend API (portfolio, watchlist, chat, DB) | ⏳ Not started |
| Frontend (Next.js) | 🚧 Scaffolding — `frontend/src/` created |
| Docker image, start/stop scripts | ⏳ Not started |
| E2E tests (Playwright) | ⏳ Not started |

The full specification lives in [planning/PLAN.md](planning/PLAN.md).

## Quick Start

> The Docker image is not built yet. Until it is, use the backend development commands below.

```bash
# Configure
# Create a .env file in the project root containing OPENROUTER_API_KEY=...

# Run with Docker (once the Dockerfile exists)
docker build -t finally .
docker run -v finally-data:/app/db -p 8000:8000 --env-file .env finally

# Open http://localhost:8000
```

## Development

### Backend

```bash
cd backend
uv sync --extra dev          # Install dependencies, including test/lint tools
uv run pytest                # Run the test suite
uv run market_data_demo.py   # Live terminal demo of the price simulator
uv run ruff check .          # Lint
```

See [backend/README.md](backend/README.md) and [backend/CLAUDE.md](backend/CLAUDE.md) for the market data API.

### Frontend

Source code goes in `frontend/src/`. The Next.js project (TypeScript, Tailwind, static export) is still to be scaffolded.

## Environment Variables

| Variable | Required | Description |
|---|---|---|
| `OPENROUTER_API_KEY` | Yes | OpenRouter API key for AI chat |
| `MASSIVE_API_KEY` | No | Massive (Polygon.io) key for real market data; omit to use simulator |
| `LLM_MOCK` | No | Set `true` for deterministic mock LLM responses (testing) |

## Project Structure

```
finally/
├── frontend/
│   ├── src/                     # Next.js app source (to be built)
│   └── 10x-frontend-reviewer/   # Claude Code plugin: auto code review hook
├── backend/                     # FastAPI uv project (market data complete)
│   ├── app/market/              # Simulator, Massive client, price cache, SSE
│   └── tests/                   # pytest suite
├── planning/                    # Project documentation and agent contracts
├── .claude/                     # Project agents, commands, and skills
├── .claude-plugin/              # Plugin marketplace manifest
├── test/                        # Playwright E2E tests (planned)
├── db/                          # SQLite volume mount (planned)
└── scripts/                     # Start/stop helpers (planned)
```

## Claude Code Tooling

This repo ships a small plugin marketplace (`.claude-plugin/marketplace.json`) with one plugin:

- **10x-frontend-reviewer** — a `Stop` hook that, after each Claude turn with uncommitted changes, runs a headless review of the diff against `planning/PLAN.md` and `CLAUDE.md` and writes the findings to `planning/REVIEW.md`.

It also includes a `reviewer` agent (`.claude/agents/`) and a `/doc-review` command (`.claude/commands/`) for reviewing planning documents.

## License

See [LICENSE](LICENSE).
