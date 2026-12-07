# Market Data Backend — Implementation Design

The complete, implementation-ready design for `backend/app/market/`: the unified interface, the price cache, the GBM simulator, the Massive API poller, SSE streaming, and how the rest of the backend uses them. Every code block is a full file or a verbatim excerpt you can drop in.

*Written 2026-12-03. Supersedes `archive/MARKET_DATA_DESIGN.md`. Turns the findings in `MARKET_INTERFACE.md`, `MARKET_SIMULATOR.md` and `MASSIVE_API.md` into code. Those three stay the reference for **why**; this document is the reference for **what to build**.*

**How this was verified.** Every module and test below was run as a package in a copy of `backend/`:

- **117 tests pass**: the 60 existing non-Massive tests, unchanged, plus 57 new ones. The 13 old Massive tests are replaced (§17, step 5).
- The Massive tests use the **real** `massive` client and models, with only the HTTP transport faked. They pass on both `massive` 2.2.0 (the locked version) and 2.12.1 (the latest on PyPI).
- The section 14 wiring was run under uvicorn, and `curl` was used on the SSE stream, the 400 path and the 409 path.
- `ruff check` is clean.

**What was not verified:** no call was made to the live Massive API. Before you call Massive mode done, run the manual check in section 16.7.

---

## Table of Contents

0. [Read this first: what is wrong today](#0-read-this-first-what-is-wrong-today)
1. [Decisions this design makes](#1-decisions-this-design-makes)
2. [Architecture and file map](#2-architecture-and-file-map)
3. [Contracts other agents depend on](#3-contracts-other-agents-depend-on)
4. [`tickers.py`: normalization and validation](#4-tickerspy)
5. [`models.py`: `PriceUpdate`](#5-modelspy)
6. [`cache.py`: `PriceCache`](#6-cachepy)
7. [`interface.py`: `MarketDataSource`](#7-interfacepy)
8. [`seed_prices.py`: additions](#8-seed_pricespy)
9. [`simulator.py`: GBM simulator](#9-simulatorpy)
10. [`massive_client.py`: Massive poller](#10-massive_clientpy)
11. [`factory.py`: choosing the source](#11-factorypy)
12. [`stream.py`: SSE endpoint](#12-streampy)
13. [`tracking.py` and `__init__.py`](#13-trackingpy-and-__init__py)
14. [Integrating with the FastAPI app](#14-integrating-with-the-fastapi-app)
15. [Configuration](#15-configuration)
16. [Testing](#16-testing)
17. [Migration plan from the current code](#17-migration-plan-from-the-current-code)
18. [Remaining risks and open decisions](#18-remaining-risks-and-open-decisions)

---

## 0. Read this first: what is wrong today

`MARKET_DATA_SUMMARY.md` says the component is "complete, tested, reviewed". The simulator path is solid. **The Massive path cannot produce one price on any plan**, and 73 green tests hide it, because they mock the exact layer that is broken.

| # | Severity | Problem in the built code | Fixed in |
|---|---|---|---|
| 1 | Blocker | `market_type=SnapshotMarketType.STOCKS` builds `/v2/snapshot/locale/global/markets/SnapshotMarketType.STOCKS/tickers`. Still broken in `massive` 2.12.1. | §10, `"stocks"` |
| 2 | Blocker | It reads `snap.last_trade.timestamp`, which does not exist (the field is `sip_timestamp`, in **ns**), so every ticker is skipped | §10, `extract_quote` |
| 3 | Blocker (Starter) | `last_trade` is `None` without the trades entitlement | §10, fallback chain |
| 4 | Blocker (free) | Basic keys get 403 on snapshots | §10, end-of-day mode |
| 5 | High | `massive` 2.2.0 never applies its timeouts, so a stalled socket hangs a worker thread forever | §15, `massive>=2.12.1` |
| 6 | High | `start()` awaits the first poll with no bound, so a slow API blocks app startup | §10, `START_TIMEOUT` |
| 7 | Medium | A ticker removed during an in-flight poll is written back to the cache | §10, re-check tracked set |
| 8 | Medium | The simulator doesn't normalize, so `aapl` becomes a second ticker at a random price | §4, §9 |
| 9 | Medium | Unknown tickers get a new random price on every restart or re-add, so P&L jumps | §8, `seed_price()` |
| 10 | Medium | `event_probability=0.001` makes long-run volatility 21–31% for **every** ticker, which drowns out sigma and correlation | §9, 0.0002 |
| 11 | Medium | SSE: removing a ticker doesn't bump `version`, and an empty cache is never sent, so clients keep showing ghosts | §6, §12 |
| 12 | Medium | SSE sends nothing during long idle gaps (Massive end-of-day mode = 1 hour), so proxies and load balancers drop the stream | §12, heartbeat |
| 13 | Low | `timestamp or time.time()` treats `0.0` as missing | §6 |
| 14 | Low | The module-level `APIRouter` in `stream.py` registers duplicate routes on a second factory call | §12 |
| 15 | Low | No daily change data exists, but PLAN §10 asks for "daily change %" | §5, `reference_price` |

The lesson for the tests: **never mock the object whose shape you're unsure of.** Section 16 fakes HTTP only, so URL and field-name mistakes fail loudly.

---

## 1. Decisions this design makes

This design resolves PLAN §13 items that block market data, rather than leaving them open. Override any of them here before building.

| PLAN §13 item | Decision |
|---|---|
| 1. Daily change % | `PriceUpdate.reference_price`. Massive sets it from `prevDay.c` (a true daily change). The simulator uses the first price seen, i.e. the price at backend start. The UI label is "Day %". This is additive to the SSE payload. |
| 2. SSE payload | Documented exactly in §3.2: one event is a map of **all** tracked tickers, sent only on change, plus a heartbeat. |
| 3. Timestamps | SSE and `PriceUpdate` use Unix seconds (float). REST endpoints outside `app.market` should return ISO 8601 strings. |
| 4. Tracked set | **watchlist ∪ held positions**, enforced in one place: `sync_tracked_tickers()` (§13). |
| 5. Ticker validation | **Syntax** is enforced here: `^[A-Z]{1,5}(\.[A-Z])?$`. Seed prices for unknown symbols are **deterministic** (crc32). Whether to restrict the simulator to a known universe is **left to the API layer** (§18.1). |
| 6. No price yet | `cache.get()` returns `None`. The API layer answers **409** `{"detail": "No price available yet for X"}` (§14.3). |
| 17. Poll interval | `MASSIVE_POLL_SECONDS`, default 15, floor 1, and an invalid value warns and uses the default. |
| 20. Shared router | Fixed: a new `APIRouter` per factory call. |

Decisions that are new here, not in PLAN:

- **Lifecycle is strict.** `add_ticker`/`remove_ticker` raise `RuntimeError` unless the source is running. `start()` twice raises. A silent no-op before `start()` (today's simulator behavior) hides wiring bugs.
- **`start()` is lenient, API calls are strict.** `start()` skips and logs invalid symbols, so one bad DB row can't stop boot. `add_ticker()` raises `InvalidTickerError`, so the API returns a 400.
- **A bad Massive key never falls back to the simulator.** Showing invented prices to someone who configured real data is worse than an empty, logged failure.
- **`PriceCache.update()` rejects prices ≤ 0.** A zero price would make `day_change_percent` divide by zero and value positions at $0. Every source already treats 0 as missing.

---

## 2. Architecture and file map

```
         MASSIVE_API_KEY set?  (factory.py)
          yes │               │ no
              ▼               ▼
   MassiveDataSource    SimulatorDataSource ──► GBMSimulator (pure model)
   (REST poll, thread)  (asyncio task, 500 ms)
              │               │
              └──── write ────┘
                      ▼
                 PriceCache  ◄──── version counter
          ┌───────────┼──────────────┬──────────────────┐
          ▼           ▼              ▼                  ▼
   SSE /api/stream  Portfolio     Trade price       LLM context
   (stream.py)      valuation     (409 if None)     builder

   Watchlist / trade routes ──► sync_tracked_tickers() ──► source.add/remove_ticker
```

Rules:

1. **Sources push, everyone else reads the cache.** No route calls a source for a price.
2. **Only the factory knows which source is running.**
3. **One function owns ticker syntax** (`normalize_ticker`), and **one function owns the tracked set** (`sync_tracked_tickers`).

| File | Status | Contents |
|---|---|---|
| `tickers.py` | **new** | `normalize_ticker`, `normalize_tickers_lenient`, `InvalidTickerError` |
| `models.py` | changed | `PriceUpdate` + `reference_price`, `day_change`, `day_change_percent` |
| `cache.py` | changed | `reference_price` handling, version bump on remove, `is None` timestamp, price > 0 |
| `interface.py` | changed | Same 5 methods; the contract is written down |
| `seed_prices.py` | changed | + `seed_price()`, `ticker_params()` |
| `simulator.py` | changed | Injectable RNG, normalization, strict lifecycle, events 0.0002 |
| `massive_client.py` | **rewritten** | Fallback chain, end-of-day mode, race fixes, bounded start |
| `factory.py` | changed | `MASSIVE_POLL_SECONDS` |
| `stream.py` | changed | Router per call, immediate snapshot, empty map, heartbeat |
| `tracking.py` | **new** | `sync_tracked_tickers` |
| `__init__.py` | changed | Exports the new public names |

---

## 3. Contracts other agents depend on

### 3.1 Python API (import only from `app.market`)

```python
from app.market import (
    InvalidTickerError,       # ValueError subclass -> map to HTTP 400
    MarketDataSource,         # start / stop / add_ticker / remove_ticker / get_tickers
    PriceCache,               # get / get_price / get_all / version
    PriceUpdate,              # frozen dataclass, to_dict()
    create_market_data_source,
    create_stream_router,
    normalize_ticker,         # use in every route that accepts a ticker
    sync_tracked_tickers,     # call after watchlist changes and trades
)
```

### 3.2 SSE wire format: `GET /api/stream/prices`

```
retry: 1000

data: {"AAPL":{"ticker":"AAPL","price":190.01,"previous_price":190.0,"timestamp":1796308551.66,"change":0.01,"change_percent":0.0053,"direction":"up","reference_price":190.0,"day_change":0.01,"day_change_percent":0.0053},"AMZN":{...}}

: ping

data: {}
```

(This is the real output captured from the running server, shortened.)

| Rule | Frontend consequence |
|---|---|
| The first `data:` frame arrives **immediately** on connect, with every ticker | Render on connect; there's no blank first 500 ms |
| Every `data:` frame is the **complete** set of tracked tickers, sorted by symbol | Replace state with the frame; a ticker missing from it was removed |
| `data: {}` is valid | It means nothing is tracked; clear the grid |
| Frames are sent only when something changed, checked every 0.5 s | Simulator: ~2/s. Massive: one per poll (15 s, or 1 h in end-of-day mode). **Don't assume a rhythm.** |
| `: ping` comment lines every 15 s when idle | `EventSource` ignores them; they keep proxies from closing the stream |
| `previous_price`/`change`/`direction` are **tick-to-tick** | Use `direction` (or compare to the last price shown) for the flash |
| `reference_price`/`day_change`/`day_change_percent` are vs. the day baseline | Use them for the "Day %" column. They can be `null`. |
| `timestamp` is Unix **seconds** (float) | `new Date(ts * 1000)` |

### 3.3 Error mapping for routes that take a ticker

| Situation | Raised / returned by `app.market` | HTTP |
|---|---|---|
| Bad symbol syntax | `InvalidTickerError` | 400 `{"detail": "Invalid ticker symbol: 'x y'"}` |
| Tracked but not priced yet (Massive before the first poll) | `cache.get()` → `None` | 409 `{"detail": "No price available yet for X"}` |
| Source not running (startup/shutdown race) | `RuntimeError` | 503 (or let it 500; it is very rare) |

---

## 4. `tickers.py`

**New file.** The one definition of a valid symbol, used by both sources, the tracker and every API route. The pattern accepts common US share classes such as `BRK.B`, and rejects digits, `$`, `-` and anything longer than 5 letters.

```python
"""Ticker symbol normalization and validation: the one place that defines a valid symbol."""

from __future__ import annotations

import logging
import re

logger = logging.getLogger(__name__)

# 1-5 letters, optionally a one-letter share class: AAPL, V, BRK.B
TICKER_PATTERN = re.compile(r"^[A-Z]{1,5}(\.[A-Z])?$")


class InvalidTickerError(ValueError):
    """Raised for a symbol that cannot be a US common stock ticker."""


def normalize_ticker(raw: str) -> str:
    """Trim and uppercase a symbol, then validate it. Raises InvalidTickerError."""
    if not isinstance(raw, str):
        raise InvalidTickerError(f"Ticker must be a string, got {type(raw).__name__}")
    ticker = raw.strip().upper()
    if not TICKER_PATTERN.fullmatch(ticker):
        raise InvalidTickerError(f"Invalid ticker symbol: {raw!r}")
    return ticker


def normalize_tickers_lenient(raw: list[str]) -> list[str]:
    """For source start(): skip (and log) invalid symbols instead of raising.

    One bad row in the database must not stop the app from booting.
    """
    out: list[str] = []
    for item in raw:
        try:
            ticker = normalize_ticker(item)
        except InvalidTickerError as e:
            logger.warning("Skipping ticker: %s", e)
            continue
        if ticker not in out:
            out.append(ticker)
    return out
```

---

## 5. `models.py`

`PriceUpdate` gains an optional `reference_price` and two derived properties. Every existing field and property is unchanged, so the frontend contract only grows.

```python
"""Data models for market data."""

from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Literal

Direction = Literal["up", "down", "flat"]


@dataclass(frozen=True, slots=True)
class PriceUpdate:
    """Immutable snapshot of one ticker's price. The only price type that leaves app.market."""

    ticker: str
    price: float
    previous_price: float  # price at the previous update (== price on the first update)
    timestamp: float = field(default_factory=time.time)  # Unix seconds, UTC
    reference_price: float | None = None  # "daily change" baseline; see PriceCache.update

    @property
    def change(self) -> float:
        """Tick-to-tick absolute change (vs. previous_price)."""
        return round(self.price - self.previous_price, 4)

    @property
    def change_percent(self) -> float:
        """Tick-to-tick percent change (vs. previous_price)."""
        if self.previous_price == 0:
            return 0.0
        return round((self.price - self.previous_price) / self.previous_price * 100, 4)

    @property
    def direction(self) -> Direction:
        if self.price > self.previous_price:
            return "up"
        if self.price < self.previous_price:
            return "down"
        return "flat"

    @property
    def day_change(self) -> float | None:
        """Change vs. reference_price, or None if there is no reference."""
        if self.reference_price is None:
            return None
        return round(self.price - self.reference_price, 4)

    @property
    def day_change_percent(self) -> float | None:
        if not self.reference_price:  # None or 0
            return None
        return round((self.price - self.reference_price) / self.reference_price * 100, 4)

    def to_dict(self) -> dict:
        """Serialize for JSON / SSE. Field names are the frontend contract."""
        return {
            "ticker": self.ticker,
            "price": self.price,
            "previous_price": self.previous_price,
            "timestamp": self.timestamp,
            "change": self.change,
            "change_percent": self.change_percent,
            "direction": self.direction,
            "reference_price": self.reference_price,
            "day_change": self.day_change,
            "day_change_percent": self.day_change_percent,
        }
```

Why the reference sits on the update, not in a separate map: the SSE payload, the REST payload and the LLM context all serialize `PriceUpdate.to_dict()`. One object means one place to get the day change right.

---

## 6. `cache.py`

```python
"""Thread-safe in-memory price cache."""

from __future__ import annotations

import time
from threading import Lock

from .models import PriceUpdate


class PriceCache:
    """Latest price per ticker. Sources write; SSE, portfolio and trades read.

    Every mutation (update or an effective remove) bumps `version`, which SSE uses
    to skip sending when nothing changed.
    """

    def __init__(self) -> None:
        self._prices: dict[str, PriceUpdate] = {}
        self._lock = Lock()
        self._version = 0

    def update(
        self,
        ticker: str,
        price: float,
        timestamp: float | None = None,
        reference_price: float | None = None,
    ) -> PriceUpdate:
        """Record a price. Computes previous_price; keeps the reference sticky.

        reference_price rules:
          - given  -> use it (a source may refresh it at any time, e.g. a new prevDay close)
          - absent -> keep the existing one; on the first update, use this price
        """
        if price <= 0:
            raise ValueError(f"Price must be positive, got {price} for {ticker}")
        with self._lock:
            ts = time.time() if timestamp is None else timestamp
            prev = self._prices.get(ticker)
            previous_price = prev.price if prev else price
            if reference_price is None:
                reference_price = prev.reference_price if prev else price
            update = PriceUpdate(
                ticker=ticker,
                price=round(price, 2),
                previous_price=round(previous_price, 2),
                timestamp=ts,
                reference_price=round(reference_price, 2),
            )
            self._prices[ticker] = update
            self._version += 1
            return update

    def get(self, ticker: str) -> PriceUpdate | None:
        with self._lock:
            return self._prices.get(ticker)

    def get_price(self, ticker: str) -> float | None:
        update = self.get(ticker)
        return update.price if update else None

    def get_all(self) -> dict[str, PriceUpdate]:
        """Shallow copy; safe to iterate while sources keep writing."""
        with self._lock:
            return dict(self._prices)

    def remove(self, ticker: str) -> None:
        with self._lock:
            if self._prices.pop(ticker, None) is not None:
                self._version += 1  # so SSE clients see the ticker disappear

    @property
    def version(self) -> int:
        with self._lock:
            return self._version

    def __len__(self) -> int:
        with self._lock:
            return len(self._prices)

    def __contains__(self, ticker: object) -> bool:
        with self._lock:
            return ticker in self._prices
```

What changed and why:

- **`reference_price` is sticky.** The simulator never passes it, so the first price (the start price) becomes the baseline for the life of the process. Massive passes `prevDay.c` on every poll, so its baseline rolls over when a new trading day starts.
- **`remove()` bumps `version`** (only when something was actually removed). Otherwise, with no other writes (Massive with the market closed), SSE clients would never see the removal.
- **`timestamp is None`**, not `or`, so `0.0` is a valid timestamp.
- **`version` reads under the lock.** Free under the GIL, and correct on free-threaded Python (3.13t+).
- **Price ≤ 0 raises.** Sources treat 0 as missing before calling `update`, so this only fires on a real bug, and the source's loop logs it.

---

## 7. `interface.py`

The same five methods. The contract that both implementations must keep is now in the docstring, and `test_contract.py` (§16.3) runs it against both.

```python
"""Abstract interface for market data sources."""

from __future__ import annotations

from abc import ABC, abstractmethod


class MarketDataSource(ABC):
    """Contract for market data providers. Both implementations MUST:

    1. start(tickers) is called once. It normalizes tickers, skips (and logs) invalid
       ones, fills the cache when it can, and starts a background task. A second call
       raises RuntimeError.
    2. stop() is idempotent. After it returns, the source never writes to the cache.
    3. add_ticker / remove_ticker normalize their argument (raising InvalidTickerError
       for a bad symbol) and raise RuntimeError unless the source is running.
    4. add_ticker on a tracked ticker is a no-op. remove_ticker on an untracked one is
       a no-op apart from clearing any stale cache entry.
    5. remove_ticker clears the cache entry, and it stays cleared: an in-flight
       fetch must not write it back.
    6. The background task logs errors and keeps going; it never dies on an exception.
    7. get_tickers() returns a copy, in insertion order.
    """

    @abstractmethod
    async def start(self, tickers: list[str]) -> None: ...

    @abstractmethod
    async def stop(self) -> None: ...

    @abstractmethod
    async def add_ticker(self, ticker: str) -> None: ...

    @abstractmethod
    async def remove_ticker(self, ticker: str) -> None: ...

    @abstractmethod
    def get_tickers(self) -> list[str]: ...
```

---

## 8. `seed_prices.py`

Keep the existing `SEED_PRICES`, `TICKER_PARAMS`, `DEFAULT_PARAMS`, `CORRELATION_GROUPS` and correlation constants unchanged. Add `import zlib` at the top, fix the TSLA comment, and append:

```python
TSLA_CORR = 0.3  # TSLA is in no group; listed explicitly so the intent is obvious

# Unknown tickers get a deterministic price in [UNKNOWN_MIN, UNKNOWN_MAX]
UNKNOWN_MIN_PRICE = 50.0
UNKNOWN_MAX_PRICE = 300.0


def seed_price(ticker: str) -> float:
    """Starting price for a ticker. Stable across restarts and re-adds.

    Uses crc32, not hash(): Python randomizes str hashes per process.
    """
    if ticker in SEED_PRICES:
        return SEED_PRICES[ticker]
    span_cents = int((UNKNOWN_MAX_PRICE - UNKNOWN_MIN_PRICE) * 100) + 1
    return round(UNKNOWN_MIN_PRICE + (zlib.crc32(ticker.encode()) % span_cents) / 100, 2)


def ticker_params(ticker: str) -> dict[str, float]:
    """GBM parameters (sigma, mu) for a ticker, as a fresh dict."""
    return dict(TICKER_PARAMS.get(ticker, DEFAULT_PARAMS))
```

`seed_price("ZZZZ")` returns the same value in every process, on every restart and every re-add. That removes the "P&L jumps on restart" bug **for the seed**. Simulated drift since the start is still lost on restart, for every ticker (§18.2).

---

## 9. `simulator.py`

The model (`GBMSimulator`) stays a pure, synchronous class, so tests can step it thousands of times without asyncio. The math is unchanged:

```
S(t+dt) = S(t) · exp((μ − σ²/2)·dt + σ·√dt·Z),    Z = L · z,   L = cholesky(corr)
```

Changes:

| Change | Why |
|---|---|
| `rng: np.random.Generator` for **all** randomness, including events | A reproducible path from one seed. Today two global RNGs are mixed. |
| `DEFAULT_EVENT_PROBABILITY = 0.0002` | ~1 shock / 4 min across 10 tickers. Long-run volatility is now driven by sigma, not by shocks (`MARKET_SIMULATOR.md` §3). |
| `dt` derived from `update_interval` | If someone sets a 1 s tick, volatility per wall-clock second stays right. |
| `seed_price()` / `ticker_params()` | Deterministic unknown tickers |
| Normalization in `start`/`add`/`remove` | `aapl` == `AAPL` |
| `get_price()` returns the rounded price | The cache would round anyway, so the value matches what SSE shows |
| Strict lifecycle (`_require_running`) | Loud wiring bugs instead of silent no-ops |
| Loop sleeps **before** stepping | `start()` already wrote the seed prices, so the first tick isn't a double write |
| `GBMSimulator.DEFAULT_DT` / `TRADING_SECONDS_PER_YEAR` kept as class attributes; `_pairwise_correlation` keeps its name | The existing tests and the demo keep working |

```python
"""GBM-based market simulator."""

from __future__ import annotations

import asyncio
import logging
import math

import numpy as np

from .cache import PriceCache
from .interface import MarketDataSource
from .seed_prices import (
    CORRELATION_GROUPS,
    CROSS_GROUP_CORR,
    INTRA_FINANCE_CORR,
    INTRA_TECH_CORR,
    TSLA_CORR,
    seed_price,
    ticker_params,
)
from .tickers import normalize_ticker, normalize_tickers_lenient

logger = logging.getLogger(__name__)

TRADING_SECONDS_PER_YEAR = 252 * 6.5 * 3600  # 5,896,800
DEFAULT_INTERVAL = 0.5  # seconds between ticks
DEFAULT_DT = DEFAULT_INTERVAL / TRADING_SECONDS_PER_YEAR  # ~8.48e-8 trading years
DEFAULT_EVENT_PROBABILITY = 0.0002  # per ticker per tick: ~1 event / 4 min over 10 tickers
EVENT_MIN, EVENT_MAX = 0.02, 0.05  # shock size range (2-5%)


class GBMSimulator:
    """Correlated geometric Brownian motion. Pure model: no asyncio, no I/O, no cache.

        S(t+dt) = S(t) * exp((mu - sigma^2/2) * dt + sigma * sqrt(dt) * Z),  Z = L @ z

    L is the Cholesky factor of the sector correlation matrix. Callers pass
    already-normalized tickers.
    """

    TRADING_SECONDS_PER_YEAR = TRADING_SECONDS_PER_YEAR
    DEFAULT_DT = DEFAULT_DT

    def __init__(
        self,
        tickers: list[str],
        dt: float = DEFAULT_DT,
        event_probability: float = DEFAULT_EVENT_PROBABILITY,
        rng: np.random.Generator | None = None,
    ) -> None:
        if dt < 0:
            raise ValueError("dt must be >= 0")
        if not 0.0 <= event_probability <= 1.0:
            raise ValueError("event_probability must be in [0, 1]")
        self._dt = dt
        self._event_prob = event_probability
        self._rng = rng if rng is not None else np.random.default_rng()
        self._tickers: list[str] = []
        self._prices: dict[str, float] = {}  # full precision; only output is rounded
        self._params: dict[str, dict[str, float]] = {}
        self._cholesky: np.ndarray | None = None
        for ticker in tickers:
            self._add_internal(ticker)
        self._rebuild_cholesky()

    # --- public ---

    def step(self) -> dict[str, float]:
        """Advance every ticker one tick. Returns {ticker: price rounded to cents}."""
        n = len(self._tickers)
        if n == 0:
            return {}
        z = self._rng.standard_normal(n)
        if self._cholesky is not None:
            z = self._cholesky @ z
        sqrt_dt = math.sqrt(self._dt)
        out: dict[str, float] = {}
        for i, ticker in enumerate(self._tickers):
            mu, sigma = self._params[ticker]["mu"], self._params[ticker]["sigma"]
            price = self._prices[ticker] * math.exp(
                (mu - 0.5 * sigma * sigma) * self._dt + sigma * sqrt_dt * z[i]
            )
            if self._event_prob and self._rng.random() < self._event_prob:
                shock = self._rng.uniform(EVENT_MIN, EVENT_MAX)
                sign = 1.0 if self._rng.random() < 0.5 else -1.0
                price *= 1.0 + sign * shock
                logger.debug("Event on %s: %+.1f%%", ticker, sign * shock * 100)
            self._prices[ticker] = price
            out[ticker] = round(price, 2)
        return out

    def add_ticker(self, ticker: str) -> None:
        if ticker in self._prices:
            return
        self._add_internal(ticker)
        self._rebuild_cholesky()

    def remove_ticker(self, ticker: str) -> None:
        if ticker not in self._prices:
            return
        self._tickers.remove(ticker)
        del self._prices[ticker]
        del self._params[ticker]
        self._rebuild_cholesky()

    def get_price(self, ticker: str) -> float | None:
        price = self._prices.get(ticker)
        return None if price is None else round(price, 2)

    def get_tickers(self) -> list[str]:
        return list(self._tickers)

    # --- internals ---

    def _add_internal(self, ticker: str) -> None:
        if ticker in self._prices:
            return
        self._tickers.append(ticker)
        self._prices[ticker] = seed_price(ticker)
        self._params[ticker] = ticker_params(ticker)

    def _rebuild_cholesky(self) -> None:
        n = len(self._tickers)
        if n <= 1:
            self._cholesky = None
            return
        corr = np.eye(n)
        for i in range(n):
            for j in range(i + 1, n):
                rho = self._pairwise_correlation(self._tickers[i], self._tickers[j])
                corr[i, j] = corr[j, i] = rho
        self._cholesky = np.linalg.cholesky(corr)  # raises LinAlgError if not PD

    @staticmethod
    def _pairwise_correlation(t1: str, t2: str) -> float:
        if t1 == "TSLA" or t2 == "TSLA":
            return TSLA_CORR
        tech, finance = CORRELATION_GROUPS["tech"], CORRELATION_GROUPS["finance"]
        if t1 in tech and t2 in tech:
            return INTRA_TECH_CORR
        if t1 in finance and t2 in finance:
            return INTRA_FINANCE_CORR
        return CROSS_GROUP_CORR


class SimulatorDataSource(MarketDataSource):
    """Steps a GBMSimulator every `update_interval` seconds and writes to the cache.

    step() and the cache writes contain no `await`, so add/remove can never
    interleave with a tick: no lock needed around the model.
    """

    def __init__(
        self,
        price_cache: PriceCache,
        update_interval: float = DEFAULT_INTERVAL,
        event_probability: float = DEFAULT_EVENT_PROBABILITY,
        rng: np.random.Generator | None = None,
    ) -> None:
        if update_interval <= 0:
            raise ValueError("update_interval must be > 0")
        self._cache = price_cache
        self._interval = update_interval
        self._event_prob = event_probability
        self._rng = rng
        self._sim: GBMSimulator | None = None
        self._task: asyncio.Task | None = None
        self._started = False
        self._running = False

    async def start(self, tickers: list[str]) -> None:
        if self._started:
            raise RuntimeError("SimulatorDataSource.start() called twice")
        self._started = True
        valid = normalize_tickers_lenient(tickers)
        # dt follows the real tick length so volatility per wall-clock second is right
        self._sim = GBMSimulator(
            valid,
            dt=self._interval / TRADING_SECONDS_PER_YEAR,
            event_probability=self._event_prob,
            rng=self._rng,
        )
        for ticker in valid:
            self._write(ticker, self._sim.get_price(ticker))
        self._running = True
        self._task = asyncio.create_task(self._run_loop(), name="simulator-loop")
        logger.info("Simulator started: %d tickers, %.2fs ticks", len(valid), self._interval)

    async def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def add_ticker(self, ticker: str) -> None:
        ticker = normalize_ticker(ticker)
        sim = self._require_running()
        if ticker in sim.get_tickers():
            return
        sim.add_ticker(ticker)
        self._write(ticker, sim.get_price(ticker))  # priced immediately
        logger.info("Simulator: added %s", ticker)

    async def remove_ticker(self, ticker: str) -> None:
        ticker = normalize_ticker(ticker)
        self._require_running().remove_ticker(ticker)
        self._cache.remove(ticker)
        logger.info("Simulator: removed %s", ticker)

    def get_tickers(self) -> list[str]:
        return self._sim.get_tickers() if self._sim else []

    def _require_running(self) -> GBMSimulator:
        if not self._running or self._sim is None:
            raise RuntimeError("SimulatorDataSource is not running")
        return self._sim

    def _write(self, ticker: str, price: float | None) -> None:
        if price is not None:
            self._cache.update(ticker=ticker, price=price)

    async def _run_loop(self) -> None:
        while True:
            await asyncio.sleep(self._interval)  # start() already wrote seed prices
            try:
                if self._running and self._sim:
                    for ticker, price in self._sim.step().items():
                        self._cache.update(ticker=ticker, price=price)
            except Exception:
                logger.exception("Simulator step failed")
```

**Why no lock around the model:** `step()` plus the cache writes run with no `await` between them, and so do `add_ticker`/`remove_ticker`. On one event loop, they cannot interleave.

**Positive definiteness:** the correlation matrix uses only 0.3/0.5/0.6 off the diagonal, and the default 10 tickers have a minimum eigenvalue of 0.4. If you add a group with a higher correlation, or any negative one, run `np.linalg.eigvalsh(corr).min() > 0` for the full watchlist. `cholesky` raises `LinAlgError` otherwise, and `add_ticker` would then fail.

---

## 10. `massive_client.py`

A full rewrite. Read `MASSIVE_API.md` §3–§8 for the API facts it relies on.

### 10.1 Behavior

```
start(tickers)
  └─ first poll, bounded by START_TIMEOUT (15 s), so app startup never hangs
poll loop
  ├─ snapshot mode:  GET /v2/snapshot/locale/us/markets/stocks/tickers?tickers=A,B,...
  │     every poll_interval (default 15 s), or 2 s after an add_ticker (coalesced)
  │     403 NOT_AUTHORIZED ──► switch to end-of-day mode (permanently, this process)
  └─ end-of-day mode: GET /v2/aggs/grouped/locale/us/market/stocks/{date}
        walk back over weekends (free) and holidays/unreleased dates (≤ 4 requests)
        every hour; 60 s after a failure; 60 s after an add_ticker (5 req/min budget)
```

| Plan | What the user sees |
|---|---|
| Advanced | Real-time `lastTrade` prices |
| Developer | `lastTrade`, 15 min delayed |
| Starter | Latest minute bar close (`min.c`), 15 min delayed |
| Basic (free) | Previous close. **Prices don't move**: no flashes, flat sparklines (§18.3). |
| Invalid key | Empty cache. One error log, then one every 20 failures. |

Price selection, where 0 counts as missing (snapshot data is cleared at 3:30 AM ET and refills from about 4 AM):

`lastTrade.p` (ns timestamp) → `min.c` (ms timestamp) → `day.c` → `prevDay.c`

### 10.2 Code

```python
"""Massive (formerly Polygon.io) REST poller for real market data."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from massive import RESTClient
from massive.exceptions import BadResponse
from massive.rest.models import TickerSnapshot

from .cache import PriceCache
from .interface import MarketDataSource
from .tickers import normalize_ticker, normalize_tickers_lenient

logger = logging.getLogger(__name__)
EASTERN = ZoneInfo("America/New_York")


class Quote(NamedTuple):
    price: float
    timestamp: float | None  # Unix seconds; None -> cache uses "now"
    reference: float | None  # previous close, for day change


def extract_quote(snap: TickerSnapshot) -> Quote | None:
    """Best available price from a v2 snapshot. Zero counts as missing.

    lastTrade.p (Developer+) -> min.c (Starter) -> day.c -> prevDay.c
    """
    trade, minute, day, prev = snap.last_trade, snap.min, snap.day, snap.prev_day
    reference = prev.close if prev and prev.close else None
    if trade and trade.price:
        ts = trade.sip_timestamp
        return Quote(trade.price, ts / 1e9 if ts else None, reference)  # nanoseconds
    if minute and minute.close:
        ts = minute.timestamp
        return Quote(minute.close, ts / 1e3 if ts else None, reference)  # milliseconds
    if day and day.close:
        return Quote(day.close, None, reference)
    if reference:
        return Quote(reference, None, reference)
    return None


def is_not_authorized(exc: BadResponse) -> bool:
    """BadResponse carries only the body text, no status code. Parse it."""
    try:
        return json.loads(str(exc)).get("status") == "NOT_AUTHORIZED"
    except (ValueError, AttributeError):
        return False


class MassiveDataSource(MarketDataSource):
    """Polls one Massive endpoint for the whole ticker set and writes to the cache.

    Mode is discovered, not configured: the first NOT_AUTHORIZED on the snapshot
    endpoint (Basic/free plan) switches to end-of-day closes for the process lifetime.
    """

    EOD_INTERVAL = 3600.0  # end-of-day data changes once a day
    EOD_RETRY = 60.0  # after a failed end-of-day poll, don't wait a full hour
    EOD_ADD_DELAY = 60.0  # one EOD poll can cost several requests; respect 5/min
    ADD_COALESCE = 2.0  # snapshot mode: let several adds share one request
    EOD_MAX_LOOKBACK = 4  # weekdays tried per poll; stays under 5 requests/min
    START_TIMEOUT = 15.0  # don't let a slow first poll block app startup
    LOG_EVERY_N_FAILURES = 20  # after the first failure, log every Nth (no log spam)

    def __init__(
        self, api_key: str, price_cache: PriceCache, poll_interval: float = 15.0
    ) -> None:
        if poll_interval <= 0:
            raise ValueError("poll_interval must be > 0")
        self._api_key = api_key
        self._cache = price_cache
        self._interval = poll_interval
        self._tickers: list[str] = []
        self._task: asyncio.Task | None = None
        self._client: RESTClient | None = None
        self._eod_mode = False
        self._wake = asyncio.Event()
        self._failures = 0
        self._started = False
        self._running = False

    # --- MarketDataSource ---

    async def start(self, tickers: list[str]) -> None:
        if self._started:
            raise RuntimeError("MassiveDataSource.start() called twice")
        self._started = True
        # retries=0: the poll loop IS the retry; client retries burn quota on 429.
        self._client = RESTClient(api_key=self._api_key, retries=0)
        self._tickers = normalize_tickers_lenient(tickers)
        self._running = True
        try:
            await asyncio.wait_for(self._poll_once(), self.START_TIMEOUT)
        except asyncio.TimeoutError:
            logger.warning("First Massive poll exceeded %.0fs; continuing", self.START_TIMEOUT)
        self._task = asyncio.create_task(self._poll_loop(), name="massive-poller")
        logger.info("Massive poller started: %d tickers, %.1fs", len(self._tickers), self._interval)

    async def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        self._client = None

    async def add_ticker(self, ticker: str) -> None:
        ticker = normalize_ticker(ticker)
        self._require_running()
        if ticker not in self._tickers:
            self._tickers.append(ticker)
            self._wake.set()  # poll soon instead of waiting a full interval
            logger.info("Massive: added %s (priced at next poll)", ticker)

    async def remove_ticker(self, ticker: str) -> None:
        ticker = normalize_ticker(ticker)
        self._require_running()
        self._tickers = [t for t in self._tickers if t != ticker]
        self._cache.remove(ticker)
        logger.info("Massive: removed %s", ticker)

    def get_tickers(self) -> list[str]:
        return list(self._tickers)

    @property
    def eod_mode(self) -> bool:
        return self._eod_mode

    # --- internals ---

    def _require_running(self) -> None:
        if not self._running:
            raise RuntimeError("MassiveDataSource is not running")

    async def _poll_loop(self) -> None:
        ok = True
        while True:
            if not self._eod_mode:
                timeout = self._interval
            else:
                timeout = self.EOD_INTERVAL if ok else self.EOD_RETRY
            try:
                await asyncio.wait_for(self._wake.wait(), timeout)
                woken = True
            except asyncio.TimeoutError:
                woken = False
            if woken:
                await asyncio.sleep(self.EOD_ADD_DELAY if self._eod_mode else self.ADD_COALESCE)
            self._wake.clear()
            ok = await self._poll_once()

    async def _poll_once(self) -> bool:
        """One fetch-and-write cycle. Returns False if the fetch failed."""
        tickers = self.get_tickers()
        if not tickers or not self._client:
            return True
        try:
            quotes = await self._fetch(tickers)
        except Exception as e:  # network, 401, 429, 5xx: the loop retries
            self._failures += 1
            if self._failures == 1 or self._failures % self.LOG_EVERY_N_FAILURES == 0:
                logger.error("Massive poll failed (%d in a row): %s", self._failures, e)
            return False
        if self._failures:
            logger.info("Massive poll recovered after %d failures", self._failures)
            self._failures = 0
        if not self._running:
            return True  # stop() raced the request: never write after stop
        tracked = set(self._tickers)  # re-read: a removal may have raced the request
        for ticker, q in quotes.items():
            if ticker in tracked:
                self._cache.update(
                    ticker, q.price, timestamp=q.timestamp, reference_price=q.reference
                )
        missing = (tracked & set(tickers)) - quotes.keys()
        if missing:
            logger.warning("No Massive price for: %s", ", ".join(sorted(missing)))
        return True

    async def _fetch(self, tickers: list[str]) -> dict[str, Quote]:
        if not self._eod_mode:
            try:
                return await asyncio.to_thread(self._fetch_snapshots, tickers)
            except BadResponse as e:
                if not is_not_authorized(e):
                    raise
                logger.warning("Plan has no snapshot access; switching to end-of-day closes")
                self._eod_mode = True
        return await asyncio.to_thread(self._fetch_eod, tickers)

    def _fetch_snapshots(self, tickers: list[str]) -> dict[str, Quote]:
        # The string "stocks", NOT SnapshotMarketType.STOCKS: the enum builds
        # /locale/global/markets/SnapshotMarketType.STOCKS/ (bug in massive <= 2.12.1).
        snaps = self._client.get_snapshot_all(market_type="stocks", tickers=tickers)
        out: dict[str, Quote] = {}
        for snap in snaps:
            q = extract_quote(snap)
            if snap.ticker and q is not None:
                out[snap.ticker] = q
        return out

    def _fetch_eod(self, tickers: list[str]) -> dict[str, Quote]:
        """Latest grouped-daily closes. One request returns every US stock."""
        day: date = datetime.now(EASTERN).date()
        wanted = set(tickers)
        for _ in range(self.EOD_MAX_LOOKBACK):
            day -= timedelta(days=1)
            while day.weekday() >= 5:  # skip weekends without spending a request
                day -= timedelta(days=1)
            try:
                bars = self._client.get_grouped_daily_aggs(day.isoformat())
            except BadResponse as e:
                if is_not_authorized(e):  # date not released to this plan yet
                    continue
                raise
            if bars:  # [] on market holidays
                return {
                    b.ticker: Quote(b.close, b.timestamp / 1e3 if b.timestamp else None, None)
                    for b in bars
                    if b.ticker in wanted and b.close
                }
        return {}
```

### 10.3 Why each defensive piece exists

| Piece | Failure it prevents |
|---|---|
| `retries=0` | urllib3 retries on 429 by default, and each retry burns rate-limit quota. The loop is the retry. |
| `asyncio.to_thread` | The client is synchronous. Calling it directly would freeze SSE for every user during each request. |
| `get_tickers()` copy passed to the thread | The list can't change under the request |
| `tracked = set(self._tickers)` re-read **after** the await | A ticker removed mid-request isn't written back |
| `if not self._running: return` after the await | No cache writes after `stop()`, even if the request finished first |
| `START_TIMEOUT` | A hung DNS or TLS handshake can't block uvicorn startup. (The thread itself is only bounded by the client timeout, which is why `massive>=2.12.1` matters.) |
| `_failures` counter | A bad key at 15 s polls would otherwise log 5,760 errors a day |
| `missing` warning | A typo or delisted symbol is visible in logs, not silently unpriced |
| `EOD_RETRY` / `EOD_ADD_DELAY` | Without them, a 429 at boot leaves the cache empty for an hour, and rapid adds would break the 5/min limit |

---

## 11. `factory.py`

```python
"""Selects the market data source from the environment."""

from __future__ import annotations

import logging
import os

from .cache import PriceCache
from .interface import MarketDataSource
from .massive_client import MassiveDataSource
from .simulator import SimulatorDataSource

logger = logging.getLogger(__name__)

DEFAULT_POLL_SECONDS = 15.0
MIN_POLL_SECONDS = 1.0


def _poll_seconds() -> float:
    raw = os.environ.get("MASSIVE_POLL_SECONDS", "").strip()
    if not raw:
        return DEFAULT_POLL_SECONDS
    try:
        value = float(raw)
    except ValueError:
        logger.warning("MASSIVE_POLL_SECONDS=%r is not a number; using %s", raw, DEFAULT_POLL_SECONDS)
        return DEFAULT_POLL_SECONDS
    if value < MIN_POLL_SECONDS:
        logger.warning("MASSIVE_POLL_SECONDS=%s too low; using %s", value, MIN_POLL_SECONDS)
        return MIN_POLL_SECONDS
    return value


def create_market_data_source(price_cache: PriceCache) -> MarketDataSource:
    """Massive if MASSIVE_API_KEY is non-blank, else the simulator. Returned unstarted.

    A bad key does NOT fall back to the simulator: silently showing invented prices to
    someone who configured real data would be worse than an empty, logged failure.
    """
    api_key = os.environ.get("MASSIVE_API_KEY", "").strip()
    if api_key:
        interval = _poll_seconds()
        logger.info("Market data source: Massive (poll every %.1fs)", interval)
        return MassiveDataSource(api_key=api_key, price_cache=price_cache, poll_interval=interval)
    logger.info("Market data source: GBM simulator")
    return SimulatorDataSource(price_cache=price_cache)
```

| `MASSIVE_API_KEY` | `MASSIVE_POLL_SECONDS` | Result |
|---|---|---|
| unset / empty / whitespace | ignored | Simulator |
| set | unset | Massive, 15 s |
| set | `5` | Massive, 5 s |
| set | `0.1` | Massive, 1 s (floor) and a warning |
| set | `abc` | Massive, 15 s and a warning |

---

## 12. `stream.py`

```python
"""SSE endpoint: GET /api/stream/prices."""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections.abc import AsyncGenerator
from typing import Protocol

from fastapi import APIRouter, Request
from fastapi.responses import StreamingResponse

from .cache import PriceCache

logger = logging.getLogger(__name__)

PUSH_INTERVAL = 0.5  # seconds between cache checks
HEARTBEAT_INTERVAL = 15.0  # comment line so proxies don't close an idle stream
RETRY_MS = 1000  # EventSource reconnect delay


class _Disconnectable(Protocol):
    async def is_disconnected(self) -> bool: ...


def create_stream_router(price_cache: PriceCache) -> APIRouter:
    """Build the SSE router. A new APIRouter per call, so tests can call it freely."""
    router = APIRouter(prefix="/api/stream", tags=["streaming"])

    @router.get("/prices")
    async def stream_prices(request: Request) -> StreamingResponse:
        return StreamingResponse(
            price_events(price_cache, request),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )

    return router


def format_prices_event(price_cache: PriceCache) -> str:
    data = {t: u.to_dict() for t, u in sorted(price_cache.get_all().items())}
    return f"data: {json.dumps(data, separators=(',', ':'))}\n\n"


async def price_events(
    price_cache: PriceCache,
    request: _Disconnectable,
    interval: float = PUSH_INTERVAL,
    heartbeat: float = HEARTBEAT_INTERVAL,
) -> AsyncGenerator[str, None]:
    """Yield SSE frames until the client disconnects.

    - First frame: retry directive. Second: a full snapshot, immediately.
    - Afterwards: a full snapshot whenever cache.version changed (checked every
      `interval`), including when it changed to empty, so removals propagate.
    - A `: ping` comment if nothing was sent for `heartbeat` seconds.
    """
    yield f"retry: {RETRY_MS}\n\n"
    last_version = price_cache.version
    yield format_prices_event(price_cache)
    last_sent = time.monotonic()
    try:
        while not await request.is_disconnected():
            await asyncio.sleep(interval)
            version = price_cache.version
            if version != last_version:
                last_version = version
                yield format_prices_event(price_cache)
                last_sent = time.monotonic()
            elif time.monotonic() - last_sent >= heartbeat:
                yield ": ping\n\n"
                last_sent = time.monotonic()
    except asyncio.CancelledError:
        pass  # client went away mid-sleep; Starlette cancels the generator
```

Design notes:

- **Poll the version, don't subscribe.** One integer compare per client per 0.5 s is cheaper and simpler than a pub/sub fan-out, and it naturally coalesces bursts (the simulator writes 10 tickers per tick, so a client gets one frame, not 10).
- **Full snapshot every frame**, not deltas. With ≤ 50 tickers a frame is about 10 KB. Deltas would require the client to handle gaps, reconnects and ordering, which isn't worth it at this size.
- **`price_events` takes anything with `is_disconnected()`**, so tests drive it with a 5-line fake and no ASGI server.
- **Shutdown:** uvicorn waits for open streaming responses before running the lifespan shutdown. Run it with `--timeout-graceful-shutdown 5` so an open browser tab can't delay container stop to the Docker 10 s kill.

---

## 13. `tracking.py` and `__init__.py`

```python
"""Keeps the source's ticker set equal to watchlist ∪ held positions."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Iterable

from .interface import MarketDataSource
from .tickers import normalize_tickers_lenient

_lock = asyncio.Lock()


async def sync_tracked_tickers(
    source: MarketDataSource, load_wanted: Callable[[], Iterable[str]]
) -> tuple[set[str], set[str]]:
    """Diff the source against what should be tracked; add/remove the difference.

    `load_wanted` reads watchlist ∪ open positions from the DB. It is called inside
    the lock so two concurrent callers (manual trade + chat trade) can't apply
    stale sets in the wrong order. Returns (added, removed).

    Call after: watchlist add/remove, and any trade (a sell to zero may untrack;
    a buy of an unwatched ticker must track).
    """
    async with _lock:
        wanted = set(normalize_tickers_lenient(list(load_wanted())))
        current = set(source.get_tickers())
        added, removed = wanted - current, current - wanted
        for ticker in sorted(added):
            await source.add_ticker(ticker)
        for ticker in sorted(removed):
            await source.remove_ticker(ticker)
        return added, removed
```

The tracked set is computed **inside the lock**. If two coroutines each read the DB first and then synced, the one with the older read could finish last and drop a ticker that is still held.

Call it after:

| Event | Why |
|---|---|
| Watchlist add | Start pricing the new ticker |
| Watchlist remove | Stop pricing it, **unless a position is held** |
| Any trade | A buy of an unwatched ticker must be priced; a sell to zero of an unwatched ticker should stop |
| Each LLM action batch | Same, once after all actions run |

```python
"""Market data subsystem for FinAlly. Import from here, not from submodules."""

from .cache import PriceCache
from .factory import create_market_data_source
from .interface import MarketDataSource
from .models import PriceUpdate
from .stream import create_stream_router
from .tickers import InvalidTickerError, normalize_ticker
from .tracking import sync_tracked_tickers

__all__ = [
    "InvalidTickerError",
    "MarketDataSource",
    "PriceCache",
    "PriceUpdate",
    "create_market_data_source",
    "create_stream_router",
    "normalize_ticker",
    "sync_tracked_tickers",
]
```

---

## 14. Integrating with the FastAPI app

### 14.1 App factory and lifespan

The cache and the (unstarted) source are built in `create_app()`, because the SSE router needs the cache at construction time. The source is started in the lifespan, once the DB is ready. A factory (rather than module globals) gives every test a fresh cache and source.

```python
"""Wiring example from market_data_design.md section 14."""

from __future__ import annotations

import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from pydantic import BaseModel

from app.market import (
    InvalidTickerError,
    PriceCache,
    create_market_data_source,
    create_stream_router,
    normalize_ticker,
    sync_tracked_tickers,
)

logging.basicConfig(level=logging.INFO)

# Stand-ins for the DB layer (owned by the backend agent, not app.market)
WATCHLIST = {"AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"}
POSITIONS: dict[str, float] = {}


def load_tracked() -> set[str]:
    return WATCHLIST | {t for t, qty in POSITIONS.items() if qty > 0}


def create_app() -> FastAPI:
    """App factory: tests call it to get a fresh cache + source per app."""
    cache = PriceCache()
    source = create_market_data_source(cache)  # unstarted; reads env

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        await source.start(sorted(load_tracked()))
        try:
            yield
        finally:
            await source.stop()

    app = FastAPI(lifespan=lifespan)
    app.state.cache, app.state.source = cache, source
    app.include_router(create_stream_router(cache))
    app.include_router(router)
    # LAST: app.mount("/", StaticFiles(directory="static", html=True), name="static")
    return app


router = APIRouter()


def get_cache(request: Request) -> PriceCache:
    return request.app.state.cache


class AddTicker(BaseModel):
    ticker: str


@router.post("/api/watchlist", status_code=201)
async def add_to_watchlist(body: AddTicker, request: Request):
    try:
        ticker = normalize_ticker(body.ticker)
    except InvalidTickerError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    WATCHLIST.add(ticker)  # real code: INSERT ... ON CONFLICT DO NOTHING
    await sync_tracked_tickers(request.app.state.source, load_tracked)
    return {"ticker": ticker}


@router.get("/api/price/{ticker}")
async def price(ticker: str, cache: PriceCache = Depends(get_cache)):
    try:
        ticker = normalize_ticker(ticker)
    except InvalidTickerError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    update = cache.get(ticker)
    if update is None:
        raise HTTPException(status_code=409, detail=f"No price available yet for {ticker}")
    return update.to_dict()


app = create_app()
```

`WATCHLIST`/`POSITIONS` stand in for the DB layer, which the backend agent owns. In the real app, `load_tracked()` is:

```sql
SELECT ticker FROM watchlist WHERE user_id = 'default'
UNION
SELECT ticker FROM positions WHERE user_id = 'default' AND quantity > 1e-9
```

Order matters in `lifespan`: **initialize the DB first** (lazy init and seed), then `load_tracked()`, then `source.start()`.

### 14.2 Watchlist flows

```
POST /api/watchlist {ticker}
  normalize_ticker()            ── InvalidTickerError ──► 400
  INSERT ... ON CONFLICT DO NOTHING
  sync_tracked_tickers()        ── simulator: priced now; Massive: within ~2 s
  201 {ticker, price | null}

DELETE /api/watchlist/{ticker}
  normalize_ticker()            ── 400
  DELETE FROM watchlist ...     ── 404 if no row
  sync_tracked_tickers()        ── untracked only if no position is held
  204
```

### 14.3 Getting a trade price

```python
def current_price_or_409(cache: PriceCache, ticker: str) -> float:
    price = cache.get_price(ticker)
    if price is None:
        raise HTTPException(status_code=409, detail=f"No price available yet for {ticker}")
    return price
```

A trade on a ticker that is **not tracked at all** (neither watched nor held) also gets `None`, and therefore a 409. To allow "buy anything", the trade route calls `await source.add_ticker(ticker)` before looking up the price. In simulator mode the ticker is priced immediately; in Massive mode the user gets a 409 until the next poll (about 2 s). If the trade then fails, the next `sync_tracked_tickers` call untracks the ticker again, because it is neither watched nor held.

### 14.4 Portfolio valuation

Never fail on a missing price. Value a position with no price at its `avg_cost`, flag it, and let the UI grey it out:

```python
update = cache.get(pos.ticker)
current = update.price if update else pos.avg_cost
stale = update is None
```

---

## 15. Configuration

| Variable | Default | Effect |
|---|---|---|
| `MASSIVE_API_KEY` | unset | Non-blank → Massive; otherwise the simulator |
| `MASSIVE_POLL_SECONDS` | `15` | Snapshot poll interval in seconds (floor 1). Ignored in end-of-day mode (1 h). |

Add `MASSIVE_POLL_SECONDS=` to `.env.example` and PLAN §5.

Change `pyproject.toml` and relock:

```toml
dependencies = [
    ...
    "massive>=2.12.1",   # was >=1.0.0; 2.2.0 (locked today) ignores its own timeouts
    ...
]
```

```bash
cd backend && uv lock --upgrade-package massive && uv sync --extra dev
```

Constants that are deliberately code rather than env (change them in code, not per deploy):

| Constant | Value | Where |
|---|---|---|
| Simulator tick | 0.5 s | `simulator.DEFAULT_INTERVAL` |
| Event probability | 0.0002 | `simulator.DEFAULT_EVENT_PROBABILITY` |
| SSE check / heartbeat / retry | 0.5 s / 15 s / 1000 ms | `stream.py` |
| End-of-day poll / retry / add delay | 3600 / 60 / 60 s | `MassiveDataSource` |
| First-poll bound | 15 s | `MassiveDataSource.START_TIMEOUT` |

---

## 16. Testing

### 16.1 Layout

```
tests/market/
  fakes.py                  NEW  HTTP-level fakes for the massive client
  test_contract.py          NEW  the interface contract, run on BOTH sources
  test_massive.py           REWRITTEN  real client + real models, fake HTTP
  test_stream.py            NEW  SSE generator and router factory
  test_tracking.py          NEW  watchlist ∪ positions sync
  test_tickers.py           NEW  normalization
  test_target_additions.py  NEW  cache/model/simulator/factory additions
  test_cache.py, test_models.py, test_simulator.py,
  test_simulator_source.py, test_factory.py      UNCHANGED, still pass
```

### 16.2 Fakes: fake HTTP, never the client

`MagicMock` snapshots have every attribute you ask for, which is exactly how `last_trade.timestamp` passed review. These fakes replace only `RESTClient.client` (the urllib3 pool), so the real URL building, JSON parsing and model classes run.

```python
"""HTTP-level fakes for the massive client: real models, real URL building."""

from __future__ import annotations

import json
from collections.abc import Callable

from massive import RESTClient


class FakeResponse:
    headers: dict = {}

    def __init__(self, body: dict, status: int = 200) -> None:
        self.data = json.dumps(body).encode()
        self.status = status


class FakeHttp:
    """Stands in for RESTClient.client (a urllib3 PoolManager)."""

    def __init__(self, handler: Callable[[str], FakeResponse]) -> None:
        self.handler = handler
        self.urls: list[str] = []
        self.params: list[dict] = []  # query params arrive as urllib3 `fields`

    def request(self, method, url, fields=None, headers=None, **kwargs):
        self.urls.append(url)
        self.params.append(dict(fields or {}))
        return self.handler(url)


def client_factory(http: FakeHttp) -> Callable[..., RESTClient]:
    """Patch target for app.market.massive_client.RESTClient."""

    def make(*args, **kwargs) -> RESTClient:
        client = RESTClient(*args, **kwargs)
        client.client = http
        return client

    return make


def snapshot_body(**tickers: dict) -> dict:
    return {"status": "OK", "tickers": [{"ticker": t, **v} for t, v in tickers.items()]}


NOT_AUTHORIZED = FakeResponse(
    {"status": "NOT_AUTHORIZED", "message": "Your plan doesn't include this data."}, 403
)
RATE_LIMITED = FakeResponse({"status": "ERROR", "error": "You've exceeded the maximum requests"}, 429)
```

### 16.3 Contract tests: both sources, one suite

```python
"""Every MarketDataSource must pass these. Parametrized over both implementations."""

from __future__ import annotations

import pytest

from app.market.cache import PriceCache
from app.market.massive_client import MassiveDataSource
from app.market.simulator import SimulatorDataSource
from app.market.tickers import InvalidTickerError

from .fakes import FakeHttp, FakeResponse, client_factory


def _any_ticker_snapshot(url: str) -> FakeResponse:
    return FakeResponse({"status": "OK", "tickers": [
        {"ticker": t, "lastTrade": {"p": 100.0 + i, "t": 1_700_000_000_000_000_000}}
        for i, t in enumerate(["AAPL", "MSFT", "TSLA", "NVDA"])
    ]})


@pytest.fixture(params=["simulator", "massive"])
async def source_and_cache(request, monkeypatch):
    cache = PriceCache()
    if request.param == "simulator":
        source = SimulatorDataSource(price_cache=cache, update_interval=0.05)
    else:
        monkeypatch.setattr(
            "app.market.massive_client.RESTClient", client_factory(FakeHttp(_any_ticker_snapshot))
        )
        source = MassiveDataSource(api_key="k", price_cache=cache, poll_interval=3600)
        source.ADD_COALESCE = 0.01
    await source.start(["aapl", " MSFT", "AAPL"])
    yield source, cache
    await source.stop()


async def test_start_normalizes_dedupes_and_fills_cache(source_and_cache):
    source, cache = source_and_cache
    assert source.get_tickers() == ["AAPL", "MSFT"]
    assert set(cache.get_all()) == {"AAPL", "MSFT"}


async def test_add_is_normalized_and_idempotent(source_and_cache):
    source, _ = source_and_cache
    await source.add_ticker("tsla")
    await source.add_ticker(" TSLA ")
    assert source.get_tickers() == ["AAPL", "MSFT", "TSLA"]


async def test_add_rejects_invalid(source_and_cache):
    source, _ = source_and_cache
    with pytest.raises(InvalidTickerError):
        await source.add_ticker("12345")


async def test_remove_clears_cache_and_is_idempotent(source_and_cache):
    source, cache = source_and_cache
    await source.remove_ticker("aapl")
    await source.remove_ticker("AAPL")
    assert "AAPL" not in source.get_tickers()
    assert "AAPL" not in cache


async def test_stop_is_idempotent_and_final(source_and_cache):
    source, cache = source_and_cache
    await source.stop()
    await source.stop()
    version = cache.version
    import asyncio

    await asyncio.sleep(0.15)
    assert cache.version == version  # nothing written after stop
    with pytest.raises(RuntimeError):
        await source.add_ticker("NVDA")


async def test_start_twice_raises(source_and_cache):
    source, _ = source_and_cache
    with pytest.raises(RuntimeError):
        await source.start(["AAPL"])


async def test_get_tickers_returns_copy(source_and_cache):
    source, _ = source_and_cache
    source.get_tickers().append("HACK")
    assert "HACK" not in source.get_tickers()
```

### 16.4 Massive tests

These cover the URL, all three plan shapes, zeroed pre-market data, the 403 → end-of-day switch, the holiday walk-back, 429, removal during an in-flight request, no writes after stop, add waking the loop, and the lifecycle guards.

```python
"""MassiveDataSource against the real massive client, with only HTTP faked."""

from __future__ import annotations

import asyncio
import threading

import pytest

from app.market import massive_client
from app.market.cache import PriceCache
from app.market.massive_client import MassiveDataSource
from app.market.tickers import InvalidTickerError

from .fakes import (
    NOT_AUTHORIZED,
    RATE_LIMITED,
    FakeHttp,
    FakeResponse,
    client_factory,
    snapshot_body,
)

NS = 1_675_190_399_000_000_000  # nanoseconds (lastTrade.t)
MS = 1_675_190_340_000  # milliseconds (min.t, aggregates)


@pytest.fixture
def make_source(monkeypatch):
    async def make(handler, tickers=("AAPL",), poll_interval=3600.0):
        http = FakeHttp(handler)
        monkeypatch.setattr("app.market.massive_client.RESTClient", client_factory(http))
        cache = PriceCache()
        source = MassiveDataSource(api_key="k", price_cache=cache, poll_interval=poll_interval)
        await source.start(list(tickers))
        return source, cache, http

    return make


async def test_snapshot_url_last_trade_and_reference(make_source):
    body = snapshot_body(AAPL={"lastTrade": {"p": 191.25, "t": NS}, "prevDay": {"c": 190.0}})
    source, cache, http = await make_source(lambda url: FakeResponse(body))
    try:
        assert "/v2/snapshot/locale/us/markets/stocks/tickers" in http.urls[0]
        assert http.params[0]["tickers"] == "AAPL"
        u = cache.get("AAPL")
        assert (u.price, u.timestamp, u.reference_price) == (191.25, NS / 1e9, 190.0)
        assert u.day_change_percent == pytest.approx(0.6579, abs=1e-4)
    finally:
        await source.stop()


async def test_starter_plan_uses_minute_bar(make_source):
    body = snapshot_body(AAPL={"min": {"c": 191.15, "t": MS}, "day": {"c": 191.0}})
    source, cache, _ = await make_source(lambda url: FakeResponse(body))
    try:
        assert cache.get("AAPL").price == 191.15
        assert cache.get("AAPL").timestamp == MS / 1e3
    finally:
        await source.stop()


async def test_zeroed_premarket_falls_back_to_prev_close(make_source):
    zero = {"o": 0, "h": 0, "l": 0, "c": 0, "v": 0}
    body = snapshot_body(AAPL={"day": zero, "min": {**zero, "t": 0}, "prevDay": {"c": 189.5}})
    source, cache, _ = await make_source(lambda url: FakeResponse(body))
    try:
        assert cache.get_price("AAPL") == 189.5
    finally:
        await source.stop()


async def test_basic_plan_switches_to_end_of_day(make_source):
    def handler(url):
        if "/v2/snapshot/" in url:
            return NOT_AUTHORIZED
        return FakeResponse({"status": "OK", "results": [
            {"T": "AAPL", "c": 188.0, "t": MS}, {"T": "ZZZZ", "c": 1.0, "t": MS},
        ]})

    source, cache, http = await make_source(handler)
    try:
        assert source.eod_mode
        assert "/v2/aggs/grouped/locale/us/market/stocks/" in http.urls[1]
        assert cache.get_price("AAPL") == 188.0
        assert "ZZZZ" not in cache  # untracked tickers are filtered out
    finally:
        await source.stop()


async def test_end_of_day_walks_back_over_holiday(make_source):
    calls = {"n": 0}

    def handler(url):
        if "/v2/snapshot/" in url:
            return NOT_AUTHORIZED
        calls["n"] += 1
        if calls["n"] == 1:
            return FakeResponse({"status": "OK", "resultsCount": 0})  # holiday: no results key
        return FakeResponse({"status": "OK", "results": [{"T": "AAPL", "c": 187.0, "t": MS}]})

    source, cache, _ = await make_source(handler)
    try:
        assert calls["n"] == 2
        assert cache.get_price("AAPL") == 187.0
    finally:
        await source.stop()


async def test_rate_limit_does_not_raise_or_switch_mode(make_source):
    source, cache, _ = await make_source(lambda url: RATE_LIMITED)
    try:
        assert len(cache) == 0
        assert not source.eod_mode
        assert await source._poll_once() is False
    finally:
        await source.stop()


async def test_removal_during_inflight_poll_stays_removed(make_source):
    gate = threading.Event()
    body = snapshot_body(AAPL={"lastTrade": {"p": 191.0, "t": NS}}, MSFT={"lastTrade": {"p": 420.0, "t": NS}})
    first = {"done": False}

    def handler(url):
        if first["done"]:
            gate.wait(5)
        first["done"] = True
        return FakeResponse(body)

    source, cache, _ = await make_source(handler, tickers=["AAPL", "MSFT"])
    try:
        poll = asyncio.create_task(source._poll_once())
        await asyncio.sleep(0.05)  # request is now blocked in the worker thread
        await source.remove_ticker("AAPL")
        gate.set()
        await poll
        assert "AAPL" not in cache
        assert cache.get_price("MSFT") == 420.0
    finally:
        gate.set()
        await source.stop()


async def test_no_write_after_stop(make_source):
    body = snapshot_body(AAPL={"lastTrade": {"p": 191.0, "t": NS}})
    source, cache, _ = await make_source(lambda url: FakeResponse(body))
    await source.stop()
    cache.remove("AAPL")
    source._client = massive_client.RESTClient(api_key="k")  # the patched factory: same fake HTTP
    await source._poll_once()
    assert "AAPL" not in cache


async def test_add_wakes_loop_and_prices_new_ticker(make_source):
    def handler(url):
        return FakeResponse(snapshot_body(
            AAPL={"lastTrade": {"p": 191.0, "t": NS}}, TSLA={"lastTrade": {"p": 250.0, "t": NS}}
        ))

    source, cache, _ = await make_source(handler)
    source.ADD_COALESCE = 0.01
    try:
        await source.add_ticker(" tsla ")
        for _ in range(100):
            if "TSLA" in cache:
                break
            await asyncio.sleep(0.01)
        assert cache.get_price("TSLA") == 250.0  # well before the 3600 s interval
    finally:
        await source.stop()


async def test_lifecycle_guards(make_source):
    source, _, _ = await make_source(lambda url: FakeResponse(snapshot_body()))
    with pytest.raises(RuntimeError):
        await source.start(["AAPL"])
    with pytest.raises(InvalidTickerError):
        await source.add_ticker("NOT A TICKER")
    await source.stop()
    await source.stop()  # idempotent
    with pytest.raises(RuntimeError):
        await source.add_ticker("MSFT")


async def test_start_skips_invalid_and_dedupes(make_source):
    source, _, _ = await make_source(lambda url: FakeResponse(snapshot_body()), tickers=["aapl", "AAPL ", "bad ticker!"])
    try:
        assert source.get_tickers() == ["AAPL"]
    finally:
        await source.stop()
```

### 16.5 SSE, tracking and additions

```python
"""SSE generator and router."""

from __future__ import annotations

import json

from fastapi import FastAPI

from app.market.cache import PriceCache
from app.market.stream import create_stream_router, price_events


class FakeRequest:
    def __init__(self, polls_before_disconnect: int) -> None:
        self.remaining = polls_before_disconnect

    async def is_disconnected(self) -> bool:
        self.remaining -= 1
        return self.remaining < 0


def _data(frame: str) -> dict:
    assert frame.startswith("data: ") and frame.endswith("\n\n")
    return json.loads(frame[len("data: "):])


async def test_retry_then_immediate_snapshot():
    cache = PriceCache()
    cache.update("AAPL", 190.0)
    frames = [f async for f in price_events(cache, FakeRequest(0), interval=0)]
    assert frames[0] == "retry: 1000\n\n"
    payload = _data(frames[1])
    assert payload["AAPL"]["price"] == 190.0
    assert set(payload["AAPL"]) >= {"previous_price", "direction", "day_change_percent"}


async def test_sends_only_on_change_and_propagates_removal():
    cache = PriceCache()
    cache.update("AAPL", 190.0)
    request = FakeRequest(3)
    gen = price_events(cache, request, interval=0, heartbeat=999)
    assert await gen.__anext__() == "retry: 1000\n\n"
    await gen.__anext__()  # initial snapshot
    cache.remove("AAPL")
    assert _data(await gen.__anext__()) == {}  # removal reaches clients as an empty map
    rest = [f async for f in gen]
    assert rest == []  # no change -> nothing sent


async def test_heartbeat_when_idle():
    cache = PriceCache()
    frames = [f async for f in price_events(cache, FakeRequest(2), interval=0, heartbeat=0)]
    assert frames.count(": ping\n\n") == 2


def test_router_factory_is_reusable():
    cache = PriceCache()
    app = FastAPI()
    app.include_router(create_stream_router(cache))
    app.include_router(create_stream_router(cache), prefix="/again")
    paths = [r.path for r in app.routes]
    assert paths.count("/api/stream/prices") == 1
```

```python
from __future__ import annotations

from app.market.cache import PriceCache
from app.market.simulator import SimulatorDataSource
from app.market.tracking import sync_tracked_tickers


async def test_sync_adds_and_removes_difference():
    cache = PriceCache()
    source = SimulatorDataSource(price_cache=cache)
    await source.start(["AAPL", "MSFT"])
    try:
        watchlist, positions = {"AAPL"}, {"tsla"}  # MSFT removed; TSLA held, not watched
        added, removed = await sync_tracked_tickers(source, lambda: watchlist | positions)
        assert (added, removed) == ({"TSLA"}, {"MSFT"})
        assert sorted(source.get_tickers()) == ["AAPL", "TSLA"]
        assert "MSFT" not in cache and "TSLA" in cache
        assert await sync_tracked_tickers(source, lambda: watchlist | positions) == (set(), set())
    finally:
        await source.stop()
```

`test_tickers.py` and `test_target_additions.py` cover the remaining behavior. They check: valid and invalid symbols; `remove` bumps `version` only when something was removed; `timestamp=0.0` is kept; the reference price is sticky and refreshable; price ≤ 0 is rejected; `seed_price` is stable; the same RNG seed gives the same path; events are 2–5% (with `dt=0`, comparing unrounded prices); the default event probability; `add_ticker` before `start` raises; and `MASSIVE_POLL_SECONDS` parsing. Excerpt:

```python
def test_reference_price_is_sticky_and_refreshable():
    cache = PriceCache()
    assert cache.update("AAPL", 190.0).reference_price == 190.0  # first price
    assert cache.update("AAPL", 195.0).reference_price == 190.0  # sticky
    assert cache.get("AAPL").day_change_percent == pytest.approx(2.6316, abs=1e-4)
    assert cache.update("AAPL", 196.0, reference_price=194.0).reference_price == 194.0
```

### 16.6 Commands

```bash
cd backend
uv run --extra dev pytest -q                                   # expect 117 passed
uv run --extra dev --with massive==2.12.1 pytest -q tests/market/test_massive.py
uv run --extra dev ruff check app tests
```

### 16.7 Manual live check (required before calling Massive done)

No automated test proves what the live API returns. With a real key:

```bash
cd backend
MASSIVE_API_KEY=... uv run python - <<'EOF'
import asyncio, logging
from app.market import PriceCache, create_market_data_source
logging.basicConfig(level=logging.INFO)
async def main():
    cache = PriceCache(); src = create_market_data_source(cache)
    await src.start(["AAPL", "MSFT", "ZZZZ"])
    print("eod_mode:", src.eod_mode)
    for t, u in cache.get_all().items(): print(t, u.to_dict())
    await src.stop()
asyncio.run(main())
EOF
```

Expect: AAPL and MSFT priced, with a non-null `reference_price` in snapshot mode; a `No Massive price for: ZZZZ` warning; and `eod_mode: True` on a free key. Record the plan you tested, and the output, in `MASSIVE_API.md`.

---

## 17. Migration plan from the current code

Do these in order. Each step leaves the suite green.

| Step | Change | Tests |
|---|---|---|
| 1 | Add `tickers.py` (§4) | Add `test_tickers.py` |
| 2 | Replace `models.py` and `cache.py` (§5, §6) | Existing `test_models.py`/`test_cache.py` pass unchanged; add the cache/model parts of `test_target_additions.py` |
| 3 | Replace `interface.py` (§7). Docstrings only. | No change |
| 4 | Update `seed_prices.py` and `simulator.py` (§8, §9) | Existing simulator tests pass unchanged; add the simulator parts of `test_target_additions.py` |
| 5 | Bump `massive`, relock (§15), and rewrite `massive_client.py` (§10) | Replace `test_massive.py` and add `fakes.py`. The 13 old Massive tests are **deleted**, not ported: they assert the broken behavior (`last_trade.timestamp` in ms) and mock `_fetch_snapshots`. |
| 6 | Update `factory.py` (§11) | Existing `test_factory.py` passes; add the poll-seconds test |
| 7 | Replace `stream.py` (§12) | Add `test_stream.py` |
| 8 | Add `tracking.py` and update `__init__.py` (§13) | Add `test_tracking.py` and `test_contract.py` |
| 9 | Update docs: `backend/CLAUDE.md` (new exports, strict lifecycle), `MARKET_DATA_SUMMARY.md` (status was overstated), PLAN §6 (the SSE payload in §3.2), PLAN §5 (`MASSIVE_POLL_SECONDS`) | — |
| 10 | Run the manual live check (§16.7) if a key is available | — |

`market_data_demo.py` keeps working: it uses `SimulatorDataSource`, `start`, `get_all` and `stop`, which are all unchanged.

---

## 18. Remaining risks and open decisions

These are **not** solved here. Each one needs an owner.

1. **Any well-formed symbol is tradable in simulator mode.** `QQQQ` passes validation, gets a deterministic price, and can be bought. That's fine for a demo, and the LLM may happily trade made-up tickers. To restrict it, add a curated `KNOWN_TICKERS` set (`SEED_PRICES` plus about 40 more) and check it in the watchlist/trade routes, not in `app.market`, since Massive mode must accept real symbols that aren't in the list. **Recommendation:** add the list. It costs 40 lines and makes the LLM's behavior predictable.
2. **Simulated prices reset to their seeds on restart.** A position bought at $195 that drifted to $205 shows a $10 loss again after a restart. Fixing it means persisting the last prices (a `last_prices` table written every ~30 s together with the portfolio snapshot, and read in `start()`). **Recommendation:** do it if the demo will be restarted mid-session; otherwise document it.
3. **A free Massive key looks broken.** Prices are real but frozen until the next day. PLAN §5 already recommends leaving the key unset; the start script should print `Massive: end-of-day mode (free plan) — prices update daily` when `eod_mode` becomes true, so it doesn't look like a bug.
4. **Massive with the market closed re-sends unchanged prices.** Each poll writes the same price, `version` still bumps, and SSE sends a frame in which every ticker is `direction: "flat"`. That's harmless, but the frontend must not flash on `flat`.
5. **Unverified against the live API**: the 403 body for Basic keys on snapshots, the omission of unknown tickers, and the units of `updated`. Section 16.7 closes this.
6. **Single process only.** The cache is in memory, so running `uvicorn --workers 2` would run two simulators with diverging prices. Docker `CMD` must stay single-worker. Add a comment in the Dockerfile.
