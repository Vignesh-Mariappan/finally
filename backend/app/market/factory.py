"""Factory for creating market data sources."""

from __future__ import annotations

import logging
import math
import os

from .cache import PriceCache
from .interface import MarketDataSource
from .massive_client import MassiveDataSource
from .simulator import SimulatorDataSource

logger = logging.getLogger(__name__)

DEFAULT_MASSIVE_POLL_SECONDS = 15.0
MIN_MASSIVE_POLL_SECONDS = 1.0


def _poll_seconds_from_env() -> float:
    """Read ``MASSIVE_POLL_SECONDS``; fall back to 15s on a missing or bad value."""
    raw = os.environ.get("MASSIVE_POLL_SECONDS", "").strip()
    if not raw:
        return DEFAULT_MASSIVE_POLL_SECONDS
    try:
        value = float(raw)
    except ValueError:
        logger.warning(
            "Invalid MASSIVE_POLL_SECONDS=%r; using %.0fs", raw, DEFAULT_MASSIVE_POLL_SECONDS
        )
        return DEFAULT_MASSIVE_POLL_SECONDS
    if not math.isfinite(value) or value < MIN_MASSIVE_POLL_SECONDS:
        logger.warning(
            "MASSIVE_POLL_SECONDS=%r is below the %.0fs minimum; using %.0fs",
            raw,
            MIN_MASSIVE_POLL_SECONDS,
            DEFAULT_MASSIVE_POLL_SECONDS,
        )
        return DEFAULT_MASSIVE_POLL_SECONDS
    return value


def create_market_data_source(price_cache: PriceCache) -> MarketDataSource:
    """Create the appropriate market data source based on environment variables.

    - MASSIVE_API_KEY set and non-empty → MassiveDataSource (real market data),
      polling every MASSIVE_POLL_SECONDS (default 15, minimum 1)
    - Otherwise → SimulatorDataSource (GBM simulation)

    A bad key never falls back to the simulator: showing invented prices to
    someone who configured real data would be misleading. Use
    ``source.status()`` to surface poll failures.

    Returns an unstarted source. Caller must await source.start(tickers).
    """
    api_key = os.environ.get("MASSIVE_API_KEY", "").strip()

    if api_key:
        interval = _poll_seconds_from_env()
        logger.info("Market data source: Massive API (real data), poll every %.1fs", interval)
        return MassiveDataSource(api_key=api_key, price_cache=price_cache, poll_interval=interval)
    logger.info("Market data source: GBM Simulator")
    return SimulatorDataSource(price_cache=price_cache)
