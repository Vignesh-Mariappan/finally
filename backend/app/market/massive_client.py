"""Massive (Polygon.io) API client for real market data.

See ``planning/MASSIVE_API.md`` for the API details this relies on. Key facts:

- ``get_snapshot_all`` must be given the string ``"stocks"``; the
  ``SnapshotMarketType`` enum builds a wrong URL.
- ``lastTrade.t`` (``last_trade.sip_timestamp``) is in **nanoseconds**;
  ``min.t`` is in **milliseconds**.
- Starter plans have no ``lastTrade``; price falls back to the minute bar,
  then today's bar, then the previous close. ``0`` counts as missing.
- Basic (free) plans have no snapshot access at all; the first
  ``NOT_AUTHORIZED`` response switches the source to end-of-day mode.
"""

from __future__ import annotations

import asyncio
import json
import logging
import math
import time
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from massive import RESTClient
from massive.exceptions import BadResponse

from .cache import PriceCache
from .interface import MarketDataSource
from .tickers import is_valid_ticker, normalize_ticker, validate_ticker

logger = logging.getLogger(__name__)
EASTERN = ZoneInfo("America/New_York")

# (price, unix_seconds | None, reference_price | None)
Quote = tuple[float, float | None, float | None]


def _positive(value: Any) -> float | None:
    """Return ``value`` as a float if it is a positive finite number, else None."""
    try:
        f = float(value)
    except (TypeError, ValueError):
        return None
    return f if math.isfinite(f) and f > 0 else None


def extract_price(snap: Any) -> Quote | None:
    """Return ``(price, unix_seconds | None, previous_close | None)`` from a snapshot.

    Takes the first usable price of: last trade → minute bar → today's bar →
    previous close. Zero, negative, NaN and missing values are skipped.
    """
    trade = getattr(snap, "last_trade", None)
    minute = getattr(snap, "min", None)
    day = getattr(snap, "day", None)
    prev = getattr(snap, "prev_day", None)
    reference = _positive(getattr(prev, "close", None))

    if (p := _positive(getattr(trade, "price", None))) is not None:
        ts = _positive(getattr(trade, "sip_timestamp", None))
        return p, ts / 1e9 if ts else None, reference  # nanoseconds
    if (p := _positive(getattr(minute, "close", None))) is not None:
        ts = _positive(getattr(minute, "timestamp", None))
        return p, ts / 1e3 if ts else None, reference  # milliseconds
    if (p := _positive(getattr(day, "close", None))) is not None:
        return p, None, reference
    if reference is not None:
        return reference, None, reference
    return None


def is_not_authorized(exc: BadResponse) -> bool:
    """True if the plan does not cover the request. BadResponse has no status code."""
    try:
        return json.loads(str(exc)).get("status") == "NOT_AUTHORIZED"
    except (ValueError, AttributeError):
        return False


class MassiveDataSource(MarketDataSource):
    """MarketDataSource backed by the Massive (Polygon.io) REST API.

    Polls GET /v2/snapshot/locale/us/markets/stocks/tickers for all watched
    tickers in a single API call, then writes results to the PriceCache.

    Poll interval (``MASSIVE_POLL_SECONDS``, see factory):
      - Starter: 15s (default)
      - Developer: 5-15s, Advanced: 2-5s
      - Basic (free): no snapshot access → end-of-day mode, hourly
    """

    EOD_INTERVAL = 3600.0
    EOD_MAX_LOOKBACK = 4  # weekdays; keeps us under 5 requests/minute

    def __init__(
        self,
        api_key: str,
        price_cache: PriceCache,
        poll_interval: float = 15.0,
    ) -> None:
        self._api_key = api_key
        self._cache = price_cache
        self._interval = poll_interval
        self._tickers: list[str] = []
        self._task: asyncio.Task | None = None
        self._client: RESTClient | None = None
        self._eod_mode = False
        self._wake = asyncio.Event()
        self._running = False
        # Health (M10)
        self._last_success_at: float | None = None
        self._last_error: str | None = None
        self._consecutive_failures = 0

    async def start(self, tickers: list[str]) -> None:
        if self._running:
            raise RuntimeError("MassiveDataSource is already running")
        # retries=0: the poll loop is the retry; client retries would burn quota on 429.
        self._client = RESTClient(api_key=self._api_key, retries=0)
        for ticker in tickers:
            if not is_valid_ticker(ticker):
                logger.warning("Massive: skipping malformed ticker %r", ticker)
                continue
            ticker = normalize_ticker(ticker)
            if ticker not in self._tickers:
                self._tickers.append(ticker)
        self._running = True

        await self._poll_once()  # so the cache has data right away

        self._task = asyncio.create_task(self._poll_loop(), name="massive-poller")
        logger.info(
            "Massive poller started: %d tickers, %.1fs interval",
            len(self._tickers),
            self._interval,
        )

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
        logger.info("Massive poller stopped")

    async def add_ticker(self, ticker: str) -> None:
        ticker = validate_ticker(ticker)
        if ticker not in self._tickers:
            self._tickers.append(ticker)
            self._wake.set()  # EOD mode: don't wait an hour for the first price
            logger.info("Massive: added ticker %s (will appear on next poll)", ticker)

    async def remove_ticker(self, ticker: str) -> None:
        ticker = normalize_ticker(ticker)
        self._tickers = [t for t in self._tickers if t != ticker]
        self._cache.remove(ticker)
        logger.info("Massive: removed ticker %s", ticker)

    def get_tickers(self) -> list[str]:
        return list(self._tickers)

    def status(self) -> dict[str, Any]:
        running = self._running and self._task is not None and not self._task.done()
        return {
            "source": "massive",
            "running": running,
            "healthy": running and self._last_success_at is not None and self._last_error is None,
            "mode": "end_of_day" if self._eod_mode else "snapshot",
            "tickers": len(self._tickers),
            "poll_interval": self._interval,
            "last_update_at": self._last_success_at,
            "last_error": self._last_error,
            "consecutive_failures": self._consecutive_failures,
        }

    # --- Internal ---

    async def _poll_loop(self) -> None:
        """Poll on interval. First poll already happened in start()."""
        while True:
            if self._eod_mode:
                try:
                    await asyncio.wait_for(self._wake.wait(), self.EOD_INTERVAL)
                    await asyncio.sleep(self._interval)  # coalesce adds, respect 5/min
                except TimeoutError:
                    pass
            else:
                await asyncio.sleep(self._interval)
            self._wake.clear()
            await self._poll_once()

    async def _poll_once(self) -> None:
        """Execute one poll cycle: fetch prices, update cache. Never raises."""
        if not self._tickers or not self._client:
            return
        tickers = self.get_tickers()
        try:
            prices: dict[str, Quote] = {}
            if not self._eod_mode:
                try:
                    prices = await asyncio.to_thread(self._fetch_snapshots, tickers)
                except BadResponse as e:
                    if not is_not_authorized(e):
                        raise
                    logger.warning("Plan has no snapshot access; using end-of-day closes")
                    self._eod_mode = True
            if self._eod_mode:
                prices = await asyncio.to_thread(self._fetch_eod, tickers)
        except Exception as e:
            # Common failures: 401 (bad key), 429 (rate limit), network errors.
            # Don't re-raise — the loop will retry on the next interval.
            self._consecutive_failures += 1
            self._last_error = str(e)[:500] or type(e).__name__
            log = logger.error if self._consecutive_failures <= 3 else logger.debug
            log("Massive poll failed (%d in a row): %s", self._consecutive_failures, e)
            return

        if not self._running:
            return  # stopped while the request was in flight: write nothing

        # Re-read the tracked set: a removal may have raced the request (M2).
        tracked = set(self._tickers)
        processed = 0
        for ticker, (price, ts, reference) in prices.items():
            if ticker not in tracked:
                continue
            try:
                self._cache.update(
                    ticker=ticker, price=price, timestamp=ts, reference_price=reference
                )
                processed += 1
            except ValueError as e:
                logger.warning("Massive: rejected price for %s: %s", ticker, e)

        self._consecutive_failures = 0
        self._last_error = None
        self._last_success_at = time.time()

        missing = (tracked & set(tickers)) - prices.keys()
        if missing:
            logger.warning("No Massive price for: %s", ", ".join(sorted(missing)))
        logger.debug("Massive poll: updated %d/%d tickers", processed, len(tracked))

    def _fetch_snapshots(self, tickers: list[str]) -> dict[str, Quote]:
        """Synchronous snapshot call. Runs in a worker thread."""
        # Pass the string "stocks": the SnapshotMarketType enum builds a wrong URL.
        snaps = self._client.get_snapshot_all(market_type="stocks", tickers=tickers)
        result: dict[str, Quote] = {}
        for snap in snaps or []:
            raw_ticker = getattr(snap, "ticker", None)
            if not isinstance(raw_ticker, str) or not raw_ticker.strip():
                continue
            quote = extract_price(snap)
            if quote is not None:
                result[normalize_ticker(raw_ticker)] = quote
        return result

    def _fetch_eod(self, tickers: list[str]) -> dict[str, Quote]:
        """End-of-day closes for the most recent released weekday (Basic plan)."""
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
                result: dict[str, Quote] = {}
                for bar in bars:
                    ticker = getattr(bar, "ticker", None)
                    price = _positive(getattr(bar, "close", None))
                    if not isinstance(ticker, str) or price is None:
                        continue
                    ticker = normalize_ticker(ticker)
                    if ticker in wanted:
                        ts = _positive(getattr(bar, "timestamp", None))
                        result[ticker] = (price, ts / 1e3 if ts else None, None)
                return result
        return {}
