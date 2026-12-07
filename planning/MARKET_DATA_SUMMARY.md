# Market Data Backend — Summary

**Status (2026-12-07):** Complete. Every finding in `market_data_review.md` is resolved
(see its "Resolution" section). 193 tests pass, 99% coverage, `ruff` clean.
**Not yet verified:** Massive mode against the live API with a real key. All Massive
tests use the real `massive` client and models with a stubbed HTTP layer.

## What Was Built

`backend/app/market/` (9 modules) provides live prices from a GBM simulator or the
Massive (Polygon.io) REST API behind one interface.

```
MarketDataSource (ABC)
├── SimulatorDataSource  →  GBM simulator (default, no API key needed)
└── MassiveDataSource    →  Massive REST poller (when MASSIVE_API_KEY is set)
        │
        ▼
   PriceCache (thread-safe, in-memory, normalized keys)
        │
        ├──→ SSE stream endpoint (/api/stream/prices)
        ├──→ Portfolio valuation
        └──→ Trade execution
```

| File | Purpose |
|------|---------|
| `tickers.py` | `normalize_ticker` / `validate_ticker` / `is_valid_ticker` — the one place symbols are cleaned |
| `models.py` | `PriceUpdate` — frozen dataclass: tick change + day change vs `reference_price` |
| `cache.py` | `PriceCache` — thread-safe store, rejects bad prices, version counter for SSE |
| `interface.py` | `MarketDataSource` ABC (+ `status()`), and `sync_tracked_tickers()` |
| `seed_prices.py` | Seed prices, per-ticker GBM params, correlation groups |
| `simulator.py` | `GBMSimulator` (Cholesky-correlated GBM + events) and `SimulatorDataSource` |
| `massive_client.py` | `MassiveDataSource` — snapshot polling, price fallbacks, end-of-day mode |
| `factory.py` | `create_market_data_source()` — picks the source from env vars |
| `stream.py` | `create_stream_router()` — SSE endpoint |

## Contract for downstream code

```python
from app.market import (
    PriceCache, create_market_data_source, create_stream_router,
    sync_tracked_tickers, validate_ticker,
)

cache = PriceCache()
source = create_market_data_source(cache)      # reads MASSIVE_API_KEY, MASSIVE_POLL_SECONDS
await source.start(tracked_tickers)            # watchlist ∪ held positions
app.include_router(create_stream_router(cache))

ticker = validate_ticker(user_input)           # ValueError on junk → return 400
price = cache.get_price(ticker)                # None ⇒ reject the trade (409)
await sync_tracked_tickers(source, watchlist | held)   # after every watchlist change / trade
source.status()                                # for /api/health and the status dot
await source.stop()
```

Rules that matter to the API, portfolio and LLM code:

- **Tickers are normalized everywhere** (`" aapl "` → `"AAPL"`). Validate input with
  `validate_ticker()` (pattern `^[A-Z][A-Z0-9]{0,5}(\.[A-Z]{1,2})?$`, so `BRK.B` is fine).
- **The tracked set is watchlist ∪ held positions.** Call `sync_tracked_tickers()` after
  every watchlist change and trade, so a held position never loses its price.
- **`cache.get_price()` returning `None` is normal** (just-added ticker, Massive before its
  first poll). Trades must be rejected with a clear 4xx; valuation must not crash.
- **`source.status()`** → `{"source", "running", "healthy", ...}`. Massive adds `mode`
  (`snapshot` / `end_of_day`), `last_error`, `last_update_at`, `consecutive_failures`.
  A bad key keeps `healthy: false` instead of looking connected with no data.

## SSE payload (frontend contract)

`GET /api/stream/prices` sends `retry: 1000`, then **one event per change holding every
tracked ticker**:

```
data: {"AAPL": {"ticker": "AAPL", "price": 190.5, "previous_price": 190.42,
       "timestamp": 1796305428.0, "change": 0.08, "change_percent": 0.042,
       "direction": "up", "reference_price": 190.0, "day_change": 0.5,
       "day_change_percent": 0.2632}, ...}
```

- At most every 500 ms, and only when something changed (Massive: once per poll).
- A ticker missing from an event is no longer tracked; `{}` means nothing is tracked.
- `timestamp` is Unix seconds (float). REST endpoints should use ISO strings.
- `change*`/`direction` are tick-to-tick (for the flash). `day_change*` are versus the
  previous close (Massive) or the session-open seed price (simulator) — show this as
  the watchlist "change %" column.
- `: ping` comments every 15 s when idle keep proxies from closing the stream.

## Decisions taken (PLAN §13)

| Item | Decision |
|---|---|
| 1 Daily change % | `reference_price` on every update; simulator = seed price (session open), Massive = previous close |
| 2, 3 SSE shape, timestamps | Documented above and in PLAN §6 |
| 4 Tracked set | watchlist ∪ positions via `sync_tracked_tickers()` (helper built; the API layer must call it) |
| 5 Ticker validation | Format check via `validate_ticker()`; unknown symbols get a **deterministic** CRC32-derived seed price ($50–300), so restarts and re-adds no longer jump. Persisting last prices in the DB (option c) is deferred. |
| 6 No price yet | Caller rejects with 4xx (contract above) |
| 17 Poll interval | `MASSIVE_POLL_SECONDS` (default 15, minimum 1) |
| 20 Shared router | Fixed |

## Test suite

193 tests in `backend/tests/market/`, ~3 s. Coverage 99% (`massive_client.py` 97%, all
other modules 100%).

| File | Covers |
|---|---|
| `test_contract.py` | Same rules run against **both** sources, plus `sync_tracked_tickers` |
| `test_massive.py` | Real `massive` client and models over a fake HTTP layer: URL, ns/ms timestamps, price fallbacks, end-of-day mode, 429/5xx/network, removal race, stop race, health |
| `test_stream.py` | SSE preamble, payload, change detection, removals, heartbeat, disconnect, cancellation, real ASGI run |
| `test_simulator_math.py` | Volatility and correlation statistics, event sizes, deterministic seeds, reproducible RNG, Cholesky repair |
| `test_simulator.py`, `test_simulator_source.py` | Simulator unit and lifecycle tests |
| `test_cache.py`, `test_models.py`, `test_tickers.py`, `test_factory.py` | Units |

## Demo

```bash
cd backend
uv run --extra dev market_data_demo.py   # rich is a dev-only dependency
```
