# Market Data Backend — Code Review

Scope: `backend/app/market/*` (8 modules, ~770 lines) and `backend/tests/market/*`, reviewed against `planning/PLAN.md` (including its §13 review notes) and the other planning docs.

## Test results

Run with `uv sync --extra dev`, then `uv run --extra dev pytest --cov=app` and `ruff check app/ tests/`.

- **73 passed, 0 failed** (about 1.8s on Python 3.14.4). `ruff check` is clean.
- Coverage is **91%** overall. `MARKET_DATA_SUMMARY.md` claims 84%, so that figure is stale.

| Module | Cover | Missing |
|---|---|---|
| cache, factory, interface, models | 100% | |
| massive_client | 94% | 85-87, 125 (`remove_ticker`/`add_ticker` log paths, `_fetch_snapshots`) |
| simulator | 98% | 149, 268-269 |
| **stream.py** | **33%** | the whole SSE endpoint and generator are untested |

- 73 deprecation warnings come from `tests/conftest.py`, which uses `asyncio.DefaultEventLoopPolicy`. It is removed in Python 3.16. The fixture is unnecessary under `pytest-asyncio` and should be deleted.

## Overall assessment

The design is clean: strategy pattern, a single cache, an immutable `PriceUpdate`, and a correct GBM with a Cholesky-correlated draw. The code is readable and well tested apart from the SSE layer. The issues below are mostly integration hazards and edge cases that will matter once the portfolio, trade and watchlist code is built on top. The summary's claim "tested, reviewed, all issues resolved" holds for the core simulator but not for `stream.py` or the §13 decisions.

## Findings

### High

**H1. `stream.py`: the router is a module-level global, so each factory call duplicates routes.** (`stream.py:17,20-26`)
I reproduced this. Calling `create_stream_router(cache)` twice gives `['/api/stream/prices', '/api/stream/prices']`. The first registered handler wins, and it is bound to the *first* cache. In tests, or any app that is rebuilt, the endpoint silently streams a stale cache. This is item 20 in PLAN §13 and is still unfixed. Fix: create `APIRouter(...)` inside the factory.

**H2. The SSE endpoint has no tests (33% coverage).**
Nothing checks the `retry:` preamble, the payload shape, version-based change detection, disconnect handling or cancellation. This is the frontend contract. Add tests with `httpx.AsyncClient` and an ASGI transport, or call `_generate_events` directly with a fake `Request` whose `is_disconnected` is stubbed.

**H3. Tickers are never normalized in the simulator or the cache.**
`MassiveDataSource` upper-cases and strips, but `SimulatorDataSource` and `GBMSimulator` do not. I reproduced `GBMSimulator(['aapl','AAPL'])`, which tracks two independent tickers and gives `aapl` a random $50–300 price. Cache keys are also case-sensitive. A lookup for `aapl` misses, and the chat or watchlist path will create duplicate series. Normalize in one place, preferably at the `MarketDataSource` boundary, and make both implementations behave the same.

**H4. Unknown tickers get a random price that changes on every restart.** (`simulator.py:151`)
This is the PLAN §13.2 item 5 problem, and it is still open. P&L jumps on restart for any non-seed ticker. `SEED_PRICES.get(ticker, random.uniform(...))` also evaluates the random call eagerly every time. Decide on one of: a known universe, a deterministic hash-based price, or persisting prices in the DB. Combined with H3, any typo is tradable.

### Medium

**M1. Massive timestamp unit is probably wrong.** (`massive_client.py:103`)
The code divides `last_trade.timestamp` by 1000, treating it as milliseconds. In Polygon/Massive snapshots, `lastTrade.t` is a **nanosecond** SIP timestamp. If so, timestamps will be off by 10^6 (about year 50000). The mocks in `test_massive.py` encode the same assumption, so the tests cannot catch it. Verify against `planning/MASSIVE_API.md` and a real response, and consider falling back to `time.time()` when the value is implausible.

**M2. Massive `remove_ticker` races with an in-flight poll.** (`massive_client.py:72-76,97-108`)
`_fetch_snapshots` runs in a thread using the old `self._tickers` list. If a ticker is removed during the fetch, the result is written to the cache after `cache.remove()` and the ghost price persists. It is then streamed forever, because the cache only forgets on an explicit remove. Fix: filter the snapshots against the current `self._tickers` before writing.

**M3. Massive snapshot results are not normalized or validated.**
`snap.ticker` is written to the cache as-is. A `None` price or a zero price from a pre-market ticker passes through. `last_trade` can also be `None` for illiquid tickers, which is caught only by the `AttributeError` handler and logged as a warning on every poll. Check `price > 0` explicitly.

**M4. `PriceCache.update` uses `timestamp or time.time()`.** (`cache.py:30`)
I confirmed that `timestamp=0.0` is silently replaced by the current time. Use `if timestamp is None`.

**M5. `PriceCache.update` rounds the price to 2dp and can store `0.0`.** (`cache.py:36`)
I reproduced that `update('B', 0.004)` stores `0.0`. A tiny price makes `change_percent` return 0 through the divide-by-zero guard. This is unlikely for real tickers. The bigger issue is that rounding in the cache means `previous_price` and `price` are rounded separately, so direction and flat detection depend on the rounding. That is acceptable for display but should be documented. Reject non-positive or NaN prices at the cache boundary.

**M6. `PriceCache.version` is read without the lock.** (`cache.py:64-67`)
This is safe under the CPython GIL for an int read. But `version` and `get_all()` are two separate lock acquisitions in `stream.py:75-78`, so the version read can be older than the snapshot. This is harmless: the result is at worst one redundant send. Document it, or add `get_all_versioned()`.

**M7. Remove-then-add race and cache seeding in the simulator.**
`SimulatorDataSource.add_ticker` before `start()` is silently ignored (`if self._sim`), and `remove_ticker` is also a no-op for `_sim` but still touches the cache. The ABC says `start` must be called once, but nothing enforces it. A second `start()` leaks the first task. Raise or guard instead of failing silently.

**M8. `Cholesky` can fail for some correlation sets.** (`simulator.py:172`)
The current constants (0.3/0.5/0.6) with TSLA special-casing are positive definite, so it works. But the matrix is built pairwise from group rules, so there is no guarantee for arbitrary groupings, and `np.linalg.cholesky` raises `LinAlgError`. That would propagate out of `add_ticker` and break the add-to-watchlist API. Wrap it with a fallback, such as a diagonal-boosted matrix or independent draws.

**M9. The Massive free-tier poll interval is not configurable.** (`factory.py:28`)
This is §13.3 item 17 and is still open. `MASSIVE_POLL_SECONDS` should be read in the factory, because paid tiers and the free tier need different values.

**M10. A failed first poll in `MassiveDataSource.start()` leaves the cache empty for up to 15s.**
`_poll_once` swallows the error. A bad API key (401) logs an error every 15s indefinitely, and the app silently looks "connected" with no data. Surface a health or status flag (such as `last_success_at`) that `/api/health` and the connection indicator can use.

### Low / nits

- **L1.** `step()` calls `round(price, 2)` per ticker, and the cache rounds again. The simulator keeps full precision internally, which is right. The double rounding is redundant, so pick one.
- **L2.** `GBMSimulator._pairwise_correlation` reads `CORRELATION_GROUPS` inside an O(n²) loop and rebuilds the tech and finance lookups on each call. This is negligible at n < 50.
- **L3.** The comment in `step()` says "~0.1% chance … event every ~50 seconds". With 10 tickers at 2 ticks/s that is 20 draws/s × 0.001, so about one event every 50s. That is correct, but the SSE docs claim "2-5% moves" without saying events are applied after the GBM step.
- **L4.** `stream.py` sends `Connection: keep-alive`, which is a hop-by-hop header and ignored or disallowed under HTTP/2. It is harmless. Also, with no keep-alive comment (`: ping`) during quiet periods, proxies may close idle streams. In Massive mode the cache changes only every 15s.
- **L5.** SSE sends the full map of all tickers on every version change. The simulator bumps the version for every ticker on every tick, so each tick is one event (fine). Under Massive, a single-ticker change resends everything. That is acceptable, but the contract in PLAN §6 still describes per-ticker events. Update PLAN §6 (§13.1 item 2).
- **L6.** `PriceUpdate.change_percent` is tick-to-tick, not daily, so the watchlist "daily change %" has no data source (§13.1 item 1). This is a design decision still to be made, not a bug.
- **L7.** `MarketDataSource.get_tickers` is sync but `add_ticker`/`remove_ticker` are `async` even though they do no I/O. This is fine for API symmetry.
- **L8.** `market_data_demo.py` and the `rich` dependency are in the main dependency list. Move `rich` to the dev extra so the production image does not carry it.
- **L9.** `README.md` and `MARKET_DATA_SUMMARY.md` are out of date: coverage is 91% (not 84%) and stream coverage is not mentioned. Several planning docs are duplicated between `planning/` and `planning/archive/` (`MARKET_INTERFACE.md`, `MARKET_SIMULATOR.md`, `MASSIVE_API.md`), and `market_data_design.md` and `MARKET_DATA_DESIGN.md` coexist. Consolidate them.
- **L10.** `tests/conftest.py` event-loop-policy fixture produces 73 deprecation warnings and is unneeded with `asyncio_mode = "auto"`.

## Gaps against PLAN.md still to resolve before building on this layer

1. Add the `sync_tracked_tickers()` rule (watchlist ∪ held positions) from §13.2 item 4. Currently `remove_ticker` unconditionally deletes the cache entry, which would break the valuation of a held position.
2. Trade price when the cache has no price (§13.2 item 6): `cache.get_price()` returns `None`, so the caller must reject the trade explicitly.
3. Decide on session-open price and "daily change %" (§13.1 item 1).
4. Define the SSE payload and timestamp formats in PLAN §6 (§13.1 items 2-3).
5. Add `MASSIVE_POLL_SECONDS` (M9).

## Suggested priority

1. Fix H1 and H3, and add the SSE tests (H2). These are small and prevent real bugs.
2. Verify the Massive timestamp units (M1), then fix M2, M3 and M4.
3. Decide on H4 (ticker universe) together with the §13.2 items.
4. Clean up the nits and refresh the docs.

---

## Resolution (2026-12-07)

All findings are addressed on branch `claude/market-data-review-fixes`. Result: **193 tests pass** (was 73), coverage **99%** (was 91%; `stream.py` 33% → 100%), `ruff` clean, no warnings under `-W error`. The suite passed 9 runs in a row. A live uvicorn smoke test streamed prices, reported health, and synced tickers.

| # | Fix | Test(s) |
|---|---|---|
| H1 | `APIRouter` built inside `create_stream_router()` | `test_stream.py::TestRouterFactory` |
| H2 | SSE layer fully tested: preamble, payload, change detection, removals, heartbeat, disconnect, cancellation, real ASGI run | `test_stream.py` |
| H3 | New `tickers.py` (`normalize_ticker`, `validate_ticker`). Used by the cache (normalized keys), both sources, and `sync_tracked_tickers` | `test_tickers.py`, `test_contract.py`, `TestNormalization` |
| H4 | Decided: format validation plus a deterministic CRC32 seed price for unknown symbols (stable across restarts and re-adds). DB persistence is deferred | `TestDeterministicSeeds` |
| M1 | Confirmed nanoseconds (`last_trade.sip_timestamp`, there is no `.timestamp`). Adopted the `MARKET_INTERFACE.md` §6 implementation: `"stocks"` string (the enum built a wrong URL), price fallback chain, end-of-day mode for Basic keys, `retries=0`, `massive>=2.8.0` (locked 2.13.0) | `test_massive.py` uses the **real** client and models over fake HTTP; mutation-checked against the enum, ms and retries bugs |
| M2 | Tracked set re-read after the request; also no writes if `stop()` ran during the request | `test_removal_during_poll_…`, `test_no_writes_after_stop_during_poll` |
| M3 | Snapshot tickers normalized; zero, negative, NaN and missing prices skipped; `last_trade is None` handled without a warning | `TestExtractPrice` |
| M4 | `timestamp is None` check | `test_zero_timestamp_is_kept` |
| M5 | Cache rejects non-positive, NaN and inf prices (`ValueError`). Sub-dollar prices keep 4 dp, so they never round to 0. Rounding semantics documented | `test_rejects_invalid_prices`, `test_sub_dollar_…` |
| M6 | `version` read under the lock; `get_all_versioned()` used by SSE | `test_get_all_versioned_is_consistent` |
| M7 | `start()` twice raises `RuntimeError` for both sources. The simulator remembers adds made before `start()` and writes nothing after `stop()` | `TestSimulatorDataSourceReviewFixes`, `test_contract.py` |
| M8 | Cholesky failure → eigenvalue-clipped repair → independent draws; never raises | `TestCholeskyRobustness` |
| M9 | `MASSIVE_POLL_SECONDS` (default 15, min 1, bad values fall back) | `TestPollInterval` |
| M10 | `MarketDataSource.status()`: `running`, `healthy`, `last_update_at`, plus Massive's `mode`, `last_error` and `consecutive_failures`. Repeated errors drop to debug level after 3 | `test_unhealthy_when_first_poll_fails`, `test_status` |
| L1 | The simulator keeps full precision; rounding happens once, in the cache | `test_step_returns_full_precision`, `test_cache_prices_rounded_once` |
| L2 | Sector lookup precomputed once | (covered by the correlation tests) |
| L3 | Event ordering documented in the simulator docstring and PLAN §6 | — |
| L4 | `Connection` header removed; `: ping` heartbeat every 15 s | `test_heartbeat_when_idle`, ASGI header test |
| L5 | PLAN §6 now documents the exact all-tickers payload. `remove()` bumps the version, so removals are streamed | `test_removal_is_streamed` |
| L6 | `reference_price`, `day_change` and `day_change_percent` on every update | `TestDayChange`, `test_session_open_reference` |
| L7 | No change (kept for API symmetry, as the review suggested) | — |
| L8 | `rich` moved to the `dev` extra | — |
| L9 | Summary, README and CLAUDE.md refreshed. `market_data_design.md` archived as `archive/MARKET_DATA_DESIGN_V2.md`, and `archive/README.md` marks every archived doc as superseded | — |
| L10 | `tests/conftest.py` deleted | `-W error` run is clean |

**Gaps against PLAN.md:** 1 → `sync_tracked_tickers()` (the API layer must call it). 2 → contract documented (`None` ⇒ 409). 3 → `reference_price`. 4 → PLAN §6. 5 → M9.

**Still open (outside this layer, or needs a human):**
- Run Massive mode once against the live API with a real key. No automated test can prove what the live API returns.
- The watchlist, trade and LLM code (not built yet) must call `validate_ticker()` and `sync_tracked_tickers()`, and reject trades when `get_price()` is `None`.
- Persisting last prices across restarts (PLAN §13.2 item 5, option c) is deferred to the DB work.
