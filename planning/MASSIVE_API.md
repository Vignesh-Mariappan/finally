# Massive API Reference

How to get real-time and end-of-day US stock prices for multiple tickers from Massive (formerly Polygon.io). Companion docs: `MARKET_INTERFACE.md` (how FinAlly uses it) and `MARKET_SIMULATOR.md`.

*Researched 2026-12-03. Replaces `archive/MASSIVE_API.md`, which has several errors (see section 10).*

**How this was verified.** Endpoint facts come from the official docs pages listed in section 11. Client behavior comes from reading the `massive` 2.2.0 source (the version in `backend/uv.lock`) and running it against a mocked HTTP transport. **No live API call was made**, so anything that depends on a real key is marked *(not tested live)*.

---

## 1. Summary

| Need | Use | Plans |
|---|---|---|
| Latest price, many tickers, one call | Full market snapshot, `GET /v2/snapshot/locale/us/markets/stocks/tickers?tickers=A,B` | Starter and above |
| End-of-day close, many tickers, one call | Daily market summary, `GET /v2/aggs/grouped/locale/us/market/stocks/{date}` | All, including free |
| End-of-day close, one ticker | Previous day bar, `GET /v2/aggs/ticker/{ticker}/prev` | All |
| Historical bars, one ticker | Custom bars, `GET /v2/aggs/ticker/{ticker}/range/...` | All |

Three facts drive the design:

1. **The free (Basic) plan does not include snapshots.** The docs for every snapshot endpoint list Basic as "not included". A free key can only get end-of-day data.
2. **Starter snapshots have no `lastTrade`.** That object is returned only if the plan includes trades, which starts at Developer. Code that reads only `lastTrade.p` gets nothing on Starter.
3. **"Real-time" means the Advanced plan.** Starter and Developer data is 15 minutes delayed.

---

## 2. Basics

| Item | Value |
|---|---|
| Base URL | `https://api.massive.com` |
| Old base URL | `https://api.polygon.io`. The October 2025 rename post said it keeps working "for an extended period" with a later phase-out. Don't use it in new code. |
| Python package | `massive` (`uv add massive`), Python 3.9+ |
| Auth, header | `Authorization: Bearer <key>` (what the Python client sends) |
| Auth, query | `?apiKey=<key>` (avoid; keys end up in logs) |
| Ticker case | Case-sensitive. Send uppercase for common stock. |

```bash
curl -H "Authorization: Bearer $MASSIVE_API_KEY" \
  "https://api.massive.com/v2/snapshot/locale/us/markets/stocks/tickers?tickers=AAPL,MSFT"
```

### Stocks plans (individual use)

| | Basic | Starter | Developer | Advanced |
|---|---|---|---|---|
| Price per month (1) | $0 | $29 | $79 | $199 |
| Requests | 5 per minute | Unlimited | Unlimited | Unlimited |
| Recency | End of day | 15 min delayed | 15 min delayed | Real time |
| Snapshot endpoints | **No** (2) | Yes | Yes | Yes |
| Trades (`lastTrade`, `/v2/last/trade`) | No | **No** | Yes | Yes |
| Aggregates (grouped daily, prev, custom) | Yes | Yes | Yes | Yes |
| History | 2 years | 5 years | 10 years | All |

1. Only the Advanced price was read from Massive's own pricing page. The others come from third-party summaries in search results.
2. Sources conflict: the marketing pricing page was reported to list "Snapshot" under Basic, but the endpoint docs say not included. Trust the endpoint docs, and handle both at run time.

Rate limits apply per asset class. A 5-per-minute limit still applies to asset classes you have not subscribed to.

---

## 3. Real-time prices for multiple tickers: full market snapshot

`GET /v2/snapshot/locale/us/markets/stocks/tickers`

| Param | Type | Default | Notes |
|---|---|---|---|
| `tickers` | comma-separated | all | Case-sensitive. No documented maximum. **Empty returns 10,000+ tickers**, so never call it with an empty list. |
| `include_otc` | bool | `false` | |

No pagination: one call returns everything.

### Response

```json
{
  "status": "OK",
  "count": 1,
  "tickers": [
    {
      "ticker": "AAPL",
      "todaysChange": 1.25,
      "todaysChangePerc": 0.66,
      "updated": 1675190399000000000,
      "day":     {"o": 190.0, "h": 192.0, "l": 189.0, "c": 191.2, "v": 1000000, "vw": 190.9},
      "prevDay": {"o": 189.0, "h": 191.0, "l": 188.0, "c": 190.0, "v": 2000000, "vw": 190.0},
      "min":     {"o": 191.0, "h": 191.3, "l": 191.0, "c": 191.15, "v": 10, "vw": 191.1,
                  "av": 1000000, "n": 4, "t": 1675190340000},
      "lastTrade": {"p": 191.25, "s": 100, "t": 1675190399000000000, "x": 4, "c": [14], "i": "118749"},
      "lastQuote": {"P": 191.26, "S": 1, "p": 191.24, "s": 2, "t": 1675190399500000000}
    }
  ]
}
```

(Illustrative values in the documented shape.)

| JSON | Python (`TickerSnapshot`) | Notes |
|---|---|---|
| `lastTrade.p` | `last_trade.price` | Plans with trades only, otherwise `last_trade is None` |
| `lastTrade.t` | `last_trade.sip_timestamp` | **Nanoseconds.** There is no `last_trade.timestamp`. |
| `min.c`, `min.t` | `min.close`, `min.timestamp` | Latest minute bar. **Milliseconds.** |
| `day.c` | `day.close` | Today so far |
| `prevDay.c` | `prev_day.close` | Previous close. There is no `day.previous_close`. |
| `todaysChangePerc` | `todays_change_percent` | Top level, not on `day` |
| `updated` | `updated` | 19 digits in samples, so nanoseconds |

### Which price to use

Data is **cleared daily at 3:30 AM ET** and refills as exchanges report, from about 4:00 AM ET. (The Python docstring says 12 AM; the docs page is newer.) Treat `0` the same as missing, and take the first usable value:

`lastTrade.p` → `min.c` → `day.c` → `prevDay.c`

```python
from massive import RESTClient
from massive.rest.models import TickerSnapshot

client = RESTClient(retries=0)  # reads MASSIVE_API_KEY


def extract_price(snap: TickerSnapshot) -> tuple[float, float | None] | None:
    """Return (price, unix_seconds | None) from the best available field."""
    trade, minute, day, prev = snap.last_trade, snap.min, snap.day, snap.prev_day
    if trade and trade.price:
        ts = trade.sip_timestamp
        return trade.price, ts / 1e9 if ts else None  # nanoseconds
    if minute and minute.close:
        ts = minute.timestamp
        return minute.close, ts / 1e3 if ts else None  # milliseconds
    if day and day.close:
        return day.close, None
    if prev and prev.close:
        return prev.close, None
    return None


snapshots = client.get_snapshot_all(
    market_type="stocks",  # a string, NOT SnapshotMarketType.STOCKS (section 7)
    tickers=["AAPL", "GOOGL", "MSFT"],
)
for snap in snapshots:
    print(snap.ticker, extract_price(snap), snap.todays_change_percent)
```

A ticker that does not exist is expected to be absent from the list rather than returned as an error *(not tested live)*, so compare what you asked for with what came back.

### Same call without the client library

```python
import os

import httpx

resp = httpx.get(
    "https://api.massive.com/v2/snapshot/locale/us/markets/stocks/tickers",
    params={"tickers": "AAPL,GOOGL,MSFT"},
    headers={"Authorization": f"Bearer {os.environ['MASSIVE_API_KEY']}"},
    timeout=10.0,
)
resp.raise_for_status()
for t in resp.json().get("tickers", []):
    print(t["ticker"], (t.get("lastTrade") or {}).get("p") or (t.get("min") or {}).get("c"))
```

---

## 4. End-of-day prices for multiple tickers: daily market summary

`GET /v2/aggs/grouped/locale/us/market/stocks/{date}`, where `date` is `YYYY-MM-DD`.

| Param | Default | Notes |
|---|---|---|
| `adjusted` | `true` | Split adjustment |
| `include_otc` | `false` | |

Returns **every US stock** for that date in one call. There is no ticker filter, so filter after the call. Available on all plans, which makes it the only way to price a watchlist in one request on a free key.

```json
{
  "status": "OK", "adjusted": true, "queryCount": 1, "resultsCount": 1,
  "results": [
    {"T": "KIMpL", "o": 26.07, "h": 26.25, "l": 25.91, "c": 25.9102,
     "v": 4369, "vw": 26.0407, "n": 74, "t": 1602705600000}
  ]
}
```

`t` is Unix **milliseconds at the end** of the window. (The other aggregate endpoints use the start.)

On weekends and holidays expect no results, so walk back to the latest trading day. Skip weekends without spending a request, and stop after a few tries because of the 5-per-minute limit. A date the plan does not cover yet returns 403 `NOT_AUTHORIZED`, so go back one more day.

```python
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from massive import RESTClient

client = RESTClient(retries=0)


def latest_closes(tickers: list[str], max_lookback: int = 4) -> dict[str, float]:
    day = datetime.now(ZoneInfo("America/New_York")).date()
    wanted = set(tickers)
    for _ in range(max_lookback):
        day -= timedelta(days=1)
        while day.weekday() >= 5:
            day -= timedelta(days=1)
        bars = client.get_grouped_daily_aggs(day.isoformat())
        if bars:  # [] on holidays
            return {b.ticker: b.close for b in bars if b.ticker in wanted}
    return {}
```

`MARKET_INTERFACE.md` has the version with 403 handling.

---

## 5. Other endpoints

### Unified snapshot: `GET /v3/snapshot`

Up to 250 tickers with `ticker.any_of`, paginated, across asset classes. Starter and above. Its one advantage is that **it reports unknown tickers explicitly**, which suits watchlist validation.

```python
for s in client.list_universal_snapshots(
    type="stocks",
    ticker_any_of=["AAPL", "ZZZZ"],
    limit=250,  # the default is 10 per page, so always set it
):
    if s.error:
        print(s.ticker, s.error)  # ZZZZ NOT_FOUND
    else:
        print(s.ticker, s.session.price, s.session.previous_close, s.market_status)
```

`session` covers the current day only. Stocks with no trades this session omit the price fields, and open/high/low/close are omitted in early trading. FinAlly polls the v2 endpoint because its fallback chain is simpler.

### Single ticker snapshot: `GET /v2/snapshot/locale/us/markets/stocks/tickers/{ticker}`

```python
snap = client.get_snapshot_ticker(market_type="stocks", ticker="AAPL")
```

### Previous day bar: `GET /v2/aggs/ticker/{ticker}/prev` (all plans)

One ticker per call, so ten tickers would use two minutes of free quota. Use section 4 instead for a watchlist.

```python
bars = client.get_previous_close_agg("AAPL")  # a list, despite the type annotation
print(bars[0].close)
```

### Custom bars: `GET /v2/aggs/ticker/{ticker}/range/{multiplier}/{timespan}/{from}/{to}` (all plans)

For historical charts. `from`/`to` are dates or millisecond timestamps, inclusive. `limit` defaults to 5000 (max 50000) and counts *base* aggregates. `t` is milliseconds at window start. Intervals with no trades produce no bar.

```python
bars = list(client.list_aggs("AAPL", 1, "day", "2026-11-01", "2026-12-01", limit=50000))
```

### Daily open/close: `GET /v1/open-close/{ticker}/{date}` (all plans)

One ticker, one date; also returns `preMarket` and `afterHours`.

```python
bar = client.get_daily_open_close_agg("AAPL", "2026-12-02")
print(bar.close, bar.after_hours)
```

### Last trade: `GET /v2/last/trade/{ticker}` (Developer and above)

```python
trade = client.get_last_trade("AAPL")
print(trade.price, trade.sip_timestamp / 1e9)  # nanoseconds
```

### Market status: `GET /v1/marketstatus/now` (all plans, live)

```python
status = client.get_market_status()
print(status.market, status.exchanges.nasdaq)  # e.g. "open", "extended-hours", "closed"
```

---

## 6. Timestamp units

| Field | Unit | To Unix seconds |
|---|---|---|
| `lastTrade.t`, `lastQuote.t`, `updated`, last-trade `t`/`y`/`f` | nanoseconds | `/ 1e9` |
| `min.t` | milliseconds | `/ 1e3` |
| Aggregate `t` (grouped, prev, custom) | milliseconds | `/ 1e3` |

The last-trade and aggregate units are documented. The v2 snapshot units are inferred from digit counts (19 and 13).

---

## 7. Python client behavior to know about

Verified against `massive` 2.2.0.

| Behavior | What to do |
|---|---|
| `get_snapshot_all(market_type=SnapshotMarketType.STOCKS)` requests `/v2/snapshot/locale/global/markets/SnapshotMarketType.STOCKS/tickers`. The enum is not a `str`, so both the locale check and the URL formatting go wrong. `snapshot.py` is unchanged in 2.8.0. | Pass `"stocks"` |
| `connect_timeout` and `read_timeout` are stored but **never applied** in 2.2.0. A stalled connection can hang a worker thread. Fixed by 2.8.0, the latest release. | Require `massive>=2.8.0` |
| Retries 3 times by default, on 429 as well as 5xx. | `RESTClient(retries=0)` when the poll loop already retries |
| Any non-200 raises `BadResponse` with **only the body text**, no status code. | Parse the JSON `status` field |
| An undecodable body, or a missing result key, returns `[]` instead of raising. | Treat `[]` as "no data" |
| Model attributes missing from the JSON are `None`, or the nested object is `None`. | Guard every access |
| `list_*` methods page lazily, so errors can appear mid-iteration. | Wrap the whole loop |
| The client is synchronous. | `asyncio.to_thread` |

---

## 8. Errors

| HTTP | Body | Meaning | Response |
|---|---|---|---|
| 401 | | Bad or missing key *(body not documented)* | Log; retrying will not help |
| 403 | `{"status":"NOT_AUTHORIZED","message":"Your plan doesn't include this data timeframe..."}` | Plan does not cover the request | Fall back to end of day |
| 429 | `{"status":"ERROR","error":"You've exceeded the maximum requests per minute..."}` | Rate limit | Wait for the next interval |
| 5xx | | Server error | Wait for the next interval |

The 403 body above is documented for data *recency*. That a Basic key calling a snapshot endpoint gets the same `NOT_AUTHORIZED` status is a reasonable assumption *(not tested live)*.

```python
import json

from massive.exceptions import BadResponse


def is_not_authorized(exc: BadResponse) -> bool:
    try:
        return json.loads(str(exc)).get("status") == "NOT_AUTHORIZED"
    except (ValueError, AttributeError):
        return False
```

---

## 9. Polling recommendations

| Plan | Endpoint | Interval | Why |
|---|---|---|---|
| Basic | Grouped daily | 1 hour | Data changes once a day |
| Starter | Snapshot | 15 s | Price comes from the minute bar, so faster gains little |
| Developer | Snapshot | 5–15 s | Trades, 15 min delayed |
| Advanced | Snapshot | 2–5 s | Real-time |

One snapshot call covers the whole watchlist, so request volume does not grow with the number of tickers.

---

## 10. Corrections to earlier documentation

| Earlier claim | Correct |
|---|---|
| Free tier: poll the snapshot every 15 s (PLAN §6, archive) | Basic has no snapshot access |
| `last_trade.timestamp`, milliseconds | `last_trade.sip_timestamp`, nanoseconds |
| `day.previous_close`, `day.change_percent` | `prev_day.close`, `todays_change_percent` |
| JSON keys such as `last_trade`, `prev_daily_bar` | `lastTrade`, `prevDay`, single-letter bar fields |
| `market_type=SnapshotMarketType.STOCKS` | `"stocks"` |

`backend/app/market/massive_client.py` contains two of these errors. `MARKET_INTERFACE.md` section 8 lists the fixes.

---

## 11. Sources

- [Full market snapshot](https://massive.com/docs/rest/stocks/snapshots/full-market-snapshot.md), [single ticker snapshot](https://massive.com/docs/rest/stocks/snapshots/single-ticker-snapshot.md), [unified snapshot](https://massive.com/docs/rest/stocks/snapshots/unified-snapshot.md)
- [Daily market summary](https://massive.com/docs/rest/stocks/aggregates/daily-market-summary.md), [previous day bar](https://massive.com/docs/rest/stocks/aggregates/previous-day-bar.md), [custom bars](https://massive.com/docs/rest/stocks/aggregates/custom-bars.md), [daily ticker summary](https://massive.com/docs/rest/stocks/aggregates/daily-ticker-summary.md)
- [Last trade](https://massive.com/docs/rest/stocks/trades-quotes/last-trade.md), [market status](https://massive.com/docs/rest/stocks/market-operations/market-status.md), [stocks overview](https://massive.com/docs/rest/stocks/overview.md)
- [REST quickstart](https://massive.com/docs/rest/quickstart.md), [request limits](https://massive.com/knowledge-base/article/what-is-the-request-limit-for-massives-restful-apis), [pricing](https://massive.com/pricing), [rename announcement](https://massive.com/blog/polygon-is-now-massive)
- [Third-party pricing summary](https://apicostcalc.com/blog/polygon-massive-rebrand-api-pricing.html) (search summary only, not read in full)
- `massive` 2.2.0 and 2.8.0 package source from PyPI
