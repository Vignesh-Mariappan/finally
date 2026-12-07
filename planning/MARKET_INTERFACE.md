# Market Data Interface

The unified Python API for stock prices in FinAlly. It uses the Massive API when `MASSIVE_API_KEY` is set and the simulator otherwise. Companion docs: `MASSIVE_API.md` and `MARKET_SIMULATOR.md`.

*Written 2026-12-03 against `backend/app/market/`. Replaces `archive/MARKET_INTERFACE.md`.*

**Status labels.** *Built* means it is in the code now. *Fix* means the code is wrong today. *Proposed* is a design addition that is not built. Proposed items that depend on an open question in PLAN §13 name it.

---

## 1. Design

```
MASSIVE_API_KEY set?
   yes → MassiveDataSource      no → SimulatorDataSource
                 \                  /
                  ▼                ▼
             PriceCache  (latest price per ticker)
              │         │            │
             SSE    Portfolio      Trades / LLM context
```

- **Sources push, consumers read.** A source writes to the cache on its own schedule. Nothing else calls a source for a price.
- **One interface, two sources.** Only the factory knows which one is running.
- **One process, one event loop.** The cache uses a lock so that it stays safe if a source writes from a worker thread.

| Module | Contents |
|---|---|
| `models.py` | `PriceUpdate` |
| `cache.py` | `PriceCache` |
| `interface.py` | `MarketDataSource` |
| `factory.py` | `create_market_data_source()` |
| `massive_client.py` | `MassiveDataSource` |
| `simulator.py`, `seed_prices.py` | `SimulatorDataSource`, `GBMSimulator` (see `MARKET_SIMULATOR.md`) |
| `stream.py` | `create_stream_router()` for SSE |

```python
from app.market import (
    MarketDataSource,
    PriceCache,
    PriceUpdate,
    create_market_data_source,
    create_stream_router,
)
```

---

## 2. `PriceUpdate` (Built)

A frozen dataclass, and the only price type that leaves this package.

| Member | Type | Meaning |
|---|---|---|
| `ticker` | `str` | Uppercase symbol |
| `price` | `float` | Rounded to cents |
| `previous_price` | `float` | Price at the previous update (equal to `price` on the first) |
| `timestamp` | `float` | Unix seconds, UTC |
| `change`, `change_percent` | property | Versus `previous_price`, so **tick to tick, not daily** |
| `direction` | property | `"up"`, `"down"` or `"flat"` |
| `to_dict()` | method | All of the above, for JSON |

### Proposed: daily change (PLAN §13.1 item 1)

Add `reference_price: float | None = None` and a `day_change_percent` property (`None` without a reference). Each source knows the right reference: `prevDay.c` from Massive, and the starting price from the simulator. The cache stores the first reference it is given for a ticker and accepts a newer one at any time. The alternative in PLAN, computing change since page load in the frontend, needs no backend work but shows a different number after every refresh.

---

## 3. `PriceCache` (Built)

| Method | Returns | Notes |
|---|---|---|
| `update(ticker, price, timestamp=None)` | `PriceUpdate` | Works out `previous_price`; defaults to now |
| `get(ticker)` | `PriceUpdate \| None` | `None` means no price yet |
| `get_price(ticker)` | `float \| None` | Shortcut |
| `get_all()` | `dict[str, PriceUpdate]` | Shallow copy |
| `remove(ticker)` | `None` | |
| `version` | `int` | Goes up on every `update`; SSE uses it to skip unchanged ticks |

**Fix:** `remove()` does not change `version`, so with nothing else updating (Massive with the market closed) SSE clients keep showing the removed ticker. Increment it in `remove()` too.

**`None` is a normal result.** A trade on a ticker without a price must be rejected with a 4xx and a clear message (PLAN §13.2 item 6). Portfolio valuation must not fail on it.

---

## 4. `MarketDataSource` (Built)

```python
class MarketDataSource(ABC):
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

Both implementations must keep these promises:

| Rule | Simulator | Massive |
|---|---|---|
| `start()` is called exactly once and fills the cache before returning when it can | Always fills | Fills if the first poll succeeds; a failed poll does not raise |
| `stop()` can be called repeatedly, and nothing is written after it returns | Yes | Yes |
| `add_ticker()` does nothing for a known ticker | Yes | Yes |
| A new ticker has a price | Immediately | At the next poll |
| `remove_ticker()` also clears the cache entry, **and it stays cleared** | Yes | **Fix**: an in-flight poll can put it back |
| Tickers are trimmed and uppercased | **Fix**: `aapl` becomes a second ticker beside `AAPL` | `add`/`remove` only; **Fix** for `start()` |
| Errors are logged, never raised from the background task | Yes | Yes |

Normalization should be one shared function, used by both sources and the API layer:

```python
def normalize_ticker(ticker: str) -> str:
    return ticker.strip().upper()
```

---

## 5. Choosing the source

`create_market_data_source(cache)` (Built) picks the source and returns it unstarted. **Proposed:** read the poll interval from the environment (PLAN §13.3 item 17).

```python
def create_market_data_source(price_cache: PriceCache) -> MarketDataSource:
    api_key = os.environ.get("MASSIVE_API_KEY", "").strip()
    if api_key:
        interval = float(os.environ.get("MASSIVE_POLL_SECONDS", "15"))
        return MassiveDataSource(
            api_key=api_key, price_cache=price_cache, poll_interval=interval
        )
    return SimulatorDataSource(price_cache=price_cache)
```

| `MASSIVE_API_KEY` | Result |
|---|---|
| Unset, empty or whitespace | Simulator |
| Starter, Developer or Advanced key | Massive, snapshot mode |
| Basic (free) key | Massive, end-of-day mode: **prices are real but do not move** |
| Invalid key | Massive; each poll logs an error and the cache stays empty |

**A bad key never falls back to the simulator.** Showing invented prices to someone who configured real data would be misleading.

**For the user to decide:** a free key makes the terminal look frozen, with no flashes and flat sparklines. Keeping that and documenting it is recommended, since PLAN §5 already recommends leaving the key unset. The alternative is to start the simulator from real closing prices, which looks alive but mixes real and simulated data.

---

## 6. `MassiveDataSource` (corrected reference implementation)

This replaces the current file. It was run against the `massive` 2.2.0 client with a mocked HTTP transport, covering Developer, Starter and zeroed pre-market payloads, Basic fallback, 429, and removal during a poll. It has not been run against the live API.

```python
"""Massive (Polygon.io) API client for real market data."""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from massive import RESTClient
from massive.exceptions import BadResponse
from massive.rest.models import TickerSnapshot

from .cache import PriceCache
from .interface import MarketDataSource

logger = logging.getLogger(__name__)
EASTERN = ZoneInfo("America/New_York")


def normalize_ticker(ticker: str) -> str:
    return ticker.strip().upper()


def extract_price(snap: TickerSnapshot) -> tuple[float, float | None] | None:
    """Return (price, unix_seconds | None) from the best available field."""
    trade, minute, day, prev = snap.last_trade, snap.min, snap.day, snap.prev_day
    if trade and trade.price:  # Developer plan and above
        ts = trade.sip_timestamp
        return trade.price, ts / 1e9 if ts else None  # nanoseconds
    if minute and minute.close:  # Starter plan; zero before ~4am ET
        ts = minute.timestamp
        return minute.close, ts / 1e3 if ts else None  # milliseconds
    if day and day.close:
        return day.close, None
    if prev and prev.close:
        return prev.close, None
    return None


def is_not_authorized(exc: BadResponse) -> bool:
    """True if the plan does not cover the request. BadResponse has no status code."""
    try:
        return json.loads(str(exc)).get("status") == "NOT_AUTHORIZED"
    except (ValueError, AttributeError):
        return False


class MassiveDataSource(MarketDataSource):
    EOD_INTERVAL = 3600.0
    EOD_MAX_LOOKBACK = 4  # weekdays; keeps us under 5 requests/minute

    def __init__(
        self, api_key: str, price_cache: PriceCache, poll_interval: float = 15.0
    ) -> None:
        self._api_key = api_key
        self._cache = price_cache
        self._interval = poll_interval
        self._tickers: list[str] = []
        self._task: asyncio.Task | None = None
        self._client: RESTClient | None = None
        self._eod_mode = False
        self._wake = asyncio.Event()

    async def start(self, tickers: list[str]) -> None:
        # retries=0: the poll loop is the retry; client retries would burn quota on 429.
        self._client = RESTClient(api_key=self._api_key, retries=0)
        self._tickers = list(dict.fromkeys(normalize_ticker(t) for t in tickers))
        await self._poll_once()  # so the cache has data right away
        self._task = asyncio.create_task(self._poll_loop(), name="massive-poller")

    async def stop(self) -> None:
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
        if ticker not in self._tickers:
            self._tickers.append(ticker)
            self._wake.set()  # EOD mode: don't wait an hour for the first price

    async def remove_ticker(self, ticker: str) -> None:
        ticker = normalize_ticker(ticker)
        self._tickers = [t for t in self._tickers if t != ticker]
        self._cache.remove(ticker)

    def get_tickers(self) -> list[str]:
        return list(self._tickers)

    async def _poll_loop(self) -> None:
        while True:
            if self._eod_mode:
                try:
                    await asyncio.wait_for(self._wake.wait(), self.EOD_INTERVAL)
                    await asyncio.sleep(self._interval)  # coalesce adds, respect 5/min
                except asyncio.TimeoutError:
                    pass
            else:
                await asyncio.sleep(self._interval)
            self._wake.clear()
            await self._poll_once()

    async def _poll_once(self) -> None:
        if not self._tickers or not self._client:
            return
        try:
            if not self._eod_mode:
                try:
                    prices = await asyncio.to_thread(self._fetch_snapshots, self.get_tickers())
                except BadResponse as e:
                    if not is_not_authorized(e):
                        raise
                    logger.warning("Plan has no snapshot access; using end-of-day closes")
                    self._eod_mode = True
            if self._eod_mode:
                prices = await asyncio.to_thread(self._fetch_eod, self.get_tickers())
        except Exception as e:
            logger.error("Massive poll failed: %s", e)  # loop retries next interval
            return
        tracked = set(self._tickers)  # re-read: a removal may have raced the request
        for ticker, (price, ts) in prices.items():
            if ticker in tracked:
                self._cache.update(ticker=ticker, price=price, timestamp=ts)
        missing = tracked - prices.keys()
        if missing:
            logger.warning("No Massive price for: %s", ", ".join(sorted(missing)))

    def _fetch_snapshots(self, tickers: list[str]) -> dict[str, tuple[float, float | None]]:
        # Pass the string "stocks": the SnapshotMarketType enum builds a wrong URL.
        snaps = self._client.get_snapshot_all(market_type="stocks", tickers=tickers)
        prices = {s.ticker: extract_price(s) for s in snaps}
        return {t: p for t, p in prices.items() if p is not None}

    def _fetch_eod(self, tickers: list[str]) -> dict[str, tuple[float, float | None]]:
        day: date = datetime.now(EASTERN).date()
        wanted = set(tickers)
        for _ in range(self.EOD_MAX_LOOKBACK):
            day -= timedelta(days=1)
            while day.weekday() >= 5:
                day -= timedelta(days=1)
            try:
                bars = self._client.get_grouped_daily_aggs(day.isoformat())
            except BadResponse as e:
                if is_not_authorized(e):  # this date not released to the plan yet
                    continue
                raise
            if bars:  # empty on market holidays
                return {b.ticker: (b.close, b.timestamp / 1e3) for b in bars if b.ticker in wanted}
        return {}
```

Why it looks like this:

- **Price fallback.** See `MASSIVE_API.md` section 3. Starter has no `lastTrade`, and bars are zero around 4 AM ET.
- **Mode is discovered, not configured.** The first `NOT_AUTHORIZED` switches to end-of-day mode for the life of the process. Other errors leave the mode unchanged.
- **The tracked set is read again after the request,** which closes the removal race.
- **Adding a ticker wakes the end-of-day loop,** which otherwise sleeps for an hour. The wait afterwards groups several adds into one request.
- **`retries=0`** because the loop is the retry.

Requires `massive>=2.8.0` in `pyproject.toml`: 2.2.0, the locked version, ignores its own timeouts. After upgrading, rerun the tests, as this code was tested on 2.2.0.

---

## 7. Using it

### App lifecycle

```python
@asynccontextmanager
async def lifespan(app: FastAPI):
    tickers = await load_tracked_tickers()  # watchlist plus held positions
    await app.state.source.start(tickers)
    yield
    await app.state.source.stop()


cache = PriceCache()
app = FastAPI(lifespan=lifespan)
app.state.cache = cache
app.state.source = create_market_data_source(cache)
app.include_router(create_stream_router(cache))
# mount StaticFiles at "/" last, so it cannot shadow /api
```

### Which tickers are tracked (Proposed, PLAN §13.2 item 4)

The tracked set is **watchlist ∪ held positions**, so removing a held ticker from the watchlist does not leave the position without a price. Call this after every watchlist change and trade:

```python
async def sync_tracked_tickers(source: MarketDataSource, wanted: set[str]) -> None:
    current = set(source.get_tickers())
    for ticker in wanted - current:
        await source.add_ticker(ticker)
    for ticker in current - wanted:
        await source.remove_ticker(ticker)
```

### Reading prices

```python
price = cache.get_price("AAPL")
if price is None:
    raise HTTPException(status_code=409, detail="No price available yet for AAPL")
```

### SSE contract (Built)

`GET /api/stream/prices` sends **one event with all tickers**, at most every 500 ms and only when `version` changed:

```
retry: 1000

data: {"AAPL": {"ticker": "AAPL", "price": 190.5, "previous_price": 190.42, "timestamp": 1796305428.0, "change": 0.08, "change_percent": 0.042, "direction": "up"}, "MSFT": {...}}
```

- A ticker missing from an event is no longer tracked.
- In Massive mode, events arrive once per poll, so the frontend must not assume a 500 ms rhythm.
- Every event includes all tickers. Flash only those whose `price` differs from the last one shown.

**Fix:** `stream.py` creates `router` at module level, so calling the factory twice registers the route twice (confirmed). Create the `APIRouter` inside the factory.

---

## 8. Required changes to the built code

> **Status 2026-12-07: all ten items below are fixed** in `backend/app/market/` (branch `claude/market-data-review-fixes`), along with the Proposed items in sections 2, 4, 5 and 7: `reference_price`/day change, `normalize_ticker`, `MASSIVE_POLL_SECONDS`, `sync_tracked_tickers`. The section 6 reference implementation was adopted, with health reporting (`status()`), price validation and a no-writes-after-stop guard added. The section 9 test plan is implemented in `tests/market/test_massive.py` and `test_contract.py`. Remaining: one manual check with a real key.

`MARKET_DATA_SUMMARY.md` calls this component complete, and all 73 tests pass. However, **Massive mode cannot produce a single price today**. Items 1 to 3 were confirmed by running the code against the real client models. The tests miss them because they use `MagicMock` snapshots that have whatever attribute is asked for, and they patch out the method that builds the URL.

| # | Severity | Where | Problem | Fix |
|---|---|---|---|---|
| 1 | Blocker | `massive_client.py`, `_fetch_snapshots` | The enum produces the URL `/locale/global/markets/SnapshotMarketType.STOCKS/` | `market_type="stocks"` |
| 2 | Blocker | `massive_client.py`, `_poll_once` | `last_trade.timestamp` does not exist, so every ticker is skipped | `sip_timestamp / 1e9` |
| 3 | Blocker on Starter | same | `last_trade` is `None` | `extract_price()` |
| 4 | Blocker on Basic | same | Snapshots not in the plan | End-of-day mode |
| 5 | Medium | `pyproject.toml` | 2.2.0 ignores timeouts | `massive>=2.8.0` |
| 6 | Medium | `_poll_once` | Removed ticker returns after an in-flight poll | Re-check tracked set |
| 7 | Medium | `SimulatorDataSource` | No ticker normalization | `normalize_ticker()` |
| 8 | Low | `cache.py` | `remove()` does not change `version` | Increment it |
| 9 | Low | `cache.py` | `timestamp or time.time()` treats `0.0` as missing | `is None` check |
| 10 | Low | `stream.py` | Shared router | Move into factory |

---

## 9. Testing

Contract tests should run against **both** sources (a parametrized fixture): normalization, duplicate add, remove clears the cache, repeated stop, no writes after stop.

Massive tests should build snapshots with the **real model** and stub only the HTTP layer, so that URL and field mistakes fail:

```python
class FakeResponse:
    headers: dict = {}

    def __init__(self, body: dict, status: int = 200) -> None:
        self.data = json.dumps(body).encode()
        self.status = status


class FakeHttp:
    """Stands in for RESTClient.client (a urllib3 PoolManager)."""

    def __init__(self, handler) -> None:
        self.handler, self.urls = handler, []

    def request(self, method, url, fields=None, headers=None, **kwargs):
        self.urls.append(url)
        return self.handler(url)


async def test_snapshot_url_and_price():
    cache = PriceCache()
    source = MassiveDataSource(api_key="k", price_cache=cache)
    source._tickers = ["AAPL"]
    source._client = RESTClient(api_key="k", retries=0)
    http = FakeHttp(lambda url: FakeResponse({"tickers": [
        {"ticker": "AAPL", "lastTrade": {"p": 191.25, "t": 1675190399000000000}}
    ]}))
    source._client.client = http

    await source._poll_once()

    assert http.urls[0].endswith("/v2/snapshot/locale/us/markets/stocks/tickers")
    assert cache.get("AAPL").price == 191.25
    assert cache.get("AAPL").timestamp == 1675190399.0
```

**Expect five existing tests in `test_massive.py` to fail** with the section 6 code: `test_poll_updates_cache`, `test_malformed_snapshot_skipped`, `test_timestamp_conversion`, `test_stop_cancels_task` and `test_start_immediate_poll`. They patch `_fetch_snapshots` to return a list of mocks, and it now returns a dict. Rewrite them in the style above. The other 68 tests still pass.

Also cover: no `lastTrade`, zeroed bars, 403 then end of day, empty holiday response, 429, and removal during a poll.

Before declaring Massive mode done, run one manual check with a real key. No automated test here proves what the live API returns.
