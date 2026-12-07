"""Thread-safe in-memory price cache."""

from __future__ import annotations

import math
import time
from threading import Lock

from .models import PriceUpdate
from .tickers import normalize_ticker


def round_price(price: float) -> float:
    """Round a price for storage and display.

    Cents for anything >= $1, four decimals below that, so that a sub-dollar
    price never collapses to ``0.0``. Both ``price`` and ``previous_price`` are
    rounded the same way, so ``direction`` reflects *displayed* movement: two
    raw prices that round to the same cent are reported as ``"flat"``.
    """
    return round(price, 2) if price >= 1 else round(price, 4)


def _check_price(name: str, value: float) -> float:
    try:
        value = float(value)
    except (TypeError, ValueError):
        raise ValueError(f"{name} must be a number, got {value!r}") from None
    if not math.isfinite(value) or value <= 0:
        raise ValueError(f"{name} must be a positive finite number, got {value!r}")
    return value


class PriceCache:
    """Thread-safe in-memory cache of the latest price for each ticker.

    Writers: SimulatorDataSource or MassiveDataSource (one at a time).
    Readers: SSE streaming endpoint, portfolio valuation, trade execution.

    Ticker keys are normalized (trimmed, upper-cased) on every call, so
    ``get("aapl")`` and ``get("AAPL")`` are the same lookup.

    A ``None`` result from ``get``/``get_price`` is normal: it means no price
    has been seen yet. Callers that need a price (trade execution) must
    reject the request explicitly rather than assume one exists.
    """

    def __init__(self) -> None:
        self._prices: dict[str, PriceUpdate] = {}
        self._lock = Lock()
        self._version: int = 0  # Monotonic; bumped on every update AND remove

    def update(
        self,
        ticker: str,
        price: float,
        timestamp: float | None = None,
        reference_price: float | None = None,
    ) -> PriceUpdate:
        """Record a new price for a ticker. Returns the created PriceUpdate.

        - ``previous_price`` is the last cached price (equal to ``price`` on the
          first update, so the first direction is ``"flat"``).
        - ``timestamp`` defaults to now when ``None`` (``0.0`` is kept as-is).
        - ``reference_price`` (open / previous close) is kept from earlier
          updates when not given. On first sighting with no reference, the
          first price becomes the reference ("session open").

        Raises ``ValueError`` for a non-positive, NaN or infinite price.
        """
        price = _check_price("price", price)
        if reference_price is not None:
            reference_price = _check_price("reference_price", reference_price)
        key = normalize_ticker(ticker)

        with self._lock:
            ts = time.time() if timestamp is None else float(timestamp)
            prev = self._prices.get(key)
            previous_price = prev.price if prev else round_price(price)
            if reference_price is None:
                reference_price = prev.reference_price if prev else price

            update = PriceUpdate(
                ticker=key,
                price=round_price(price),
                previous_price=previous_price,
                timestamp=ts,
                reference_price=round_price(reference_price),
            )
            self._prices[key] = update
            self._version += 1
            return update

    def get(self, ticker: str) -> PriceUpdate | None:
        """Get the latest price for a single ticker, or None if unknown."""
        key = normalize_ticker(ticker)
        with self._lock:
            return self._prices.get(key)

    def get_all(self) -> dict[str, PriceUpdate]:
        """Snapshot of all current prices. Returns a shallow copy."""
        with self._lock:
            return dict(self._prices)

    def get_all_versioned(self) -> tuple[int, dict[str, PriceUpdate]]:
        """Atomically return ``(version, snapshot)`` under a single lock.

        Use this for change detection: the version is guaranteed to describe
        exactly the returned snapshot.
        """
        with self._lock:
            return self._version, dict(self._prices)

    def get_price(self, ticker: str) -> float | None:
        """Convenience: get just the price float, or None."""
        update = self.get(ticker)
        return update.price if update else None

    def remove(self, ticker: str) -> None:
        """Remove a ticker from the cache (e.g., when no longer tracked).

        Bumps the version when something was removed, so SSE clients learn
        about the removal even if no other price changes afterwards.
        """
        key = normalize_ticker(ticker)
        with self._lock:
            if self._prices.pop(key, None) is not None:
                self._version += 1

    @property
    def version(self) -> int:
        """Current version counter. Useful for SSE change detection."""
        with self._lock:
            return self._version

    def __len__(self) -> int:
        with self._lock:
            return len(self._prices)

    def __contains__(self, ticker: object) -> bool:
        if not isinstance(ticker, str):
            return False
        key = normalize_ticker(ticker)
        with self._lock:
            return key in self._prices
