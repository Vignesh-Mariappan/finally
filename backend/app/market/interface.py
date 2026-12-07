"""Abstract interface for market data sources."""

from __future__ import annotations

from abc import ABC, abstractmethod
from typing import Any

from .tickers import is_valid_ticker, normalize_ticker


class MarketDataSource(ABC):
    """Contract for market data providers.

    Implementations push price updates into a shared PriceCache on their own
    schedule. Downstream code never calls the data source directly for prices —
    it reads from the cache.

    Lifecycle:
        source = create_market_data_source(cache)
        await source.start(["AAPL", "GOOGL", ...])
        # ... app runs ...
        await source.add_ticker("TSLA")
        await source.remove_ticker("GOOGL")
        # ... app shutting down ...
        await source.stop()

    Rules both implementations keep:
      - Tickers are normalized (trimmed, upper-cased) on every entry point.
      - ``start()`` raises ``RuntimeError`` if the source is already running.
      - ``add_ticker()`` raises ``ValueError`` for a malformed symbol; it is a
        no-op for a ticker already tracked.
      - ``remove_ticker()`` clears the cache entry, and it stays cleared.
      - ``stop()`` is idempotent; nothing is written to the cache after it.
      - Errors in the background task are logged, never raised.
    """

    @abstractmethod
    async def start(self, tickers: list[str]) -> None:
        """Begin producing price updates for the given tickers.

        Starts a background task that periodically writes to the PriceCache.
        Malformed tickers in ``tickers`` are skipped with a warning (so one
        bad DB row cannot stop the app from booting). Raises ``RuntimeError``
        if already running.
        """

    @abstractmethod
    async def stop(self) -> None:
        """Stop the background task and release resources.

        Safe to call multiple times. After stop(), the source will not write
        to the cache again.
        """

    @abstractmethod
    async def add_ticker(self, ticker: str) -> None:
        """Add a ticker to the active set. No-op if already present.

        Raises ``ValueError`` if the symbol is malformed.
        """

    @abstractmethod
    async def remove_ticker(self, ticker: str) -> None:
        """Remove a ticker from the active set. No-op if not present.

        Also removes the ticker from the PriceCache.
        """

    @abstractmethod
    def get_tickers(self) -> list[str]:
        """Return the current list of actively tracked tickers."""

    def status(self) -> dict[str, Any]:
        """Health information for ``/api/health`` and the connection indicator.

        Always contains ``source`` (str), ``running`` (bool) and ``healthy``
        (bool). Implementations may add more keys.
        """
        return {"source": type(self).__name__, "running": False, "healthy": False}


async def sync_tracked_tickers(source: MarketDataSource, wanted: set[str] | list[str]) -> None:
    """Make ``source`` track exactly ``wanted``.

    The tracked set should be **watchlist ∪ held positions**, so removing a
    held ticker from the watchlist never leaves its position without a price.
    Call this after every watchlist change and every trade. Malformed symbols
    in ``wanted`` are skipped (and logged by the source).
    """
    wanted_set = {normalize_ticker(t) for t in wanted if is_valid_ticker(t)}
    current = set(source.get_tickers())
    for ticker in sorted(wanted_set - current):
        await source.add_ticker(ticker)
    for ticker in sorted(current - wanted_set):
        await source.remove_ticker(ticker)
