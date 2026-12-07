"""SSE streaming endpoint for live price updates.

Contract (the frontend depends on this):

    retry: 1000

    data: {"AAPL": {"ticker": "AAPL", "price": 190.5, "previous_price": 190.42,
           "timestamp": 1796305428.0, "change": 0.08, "change_percent": 0.042,
           "direction": "up", "reference_price": 190.0, "day_change": 0.5,
           "day_change_percent": 0.2632}, "MSFT": {...}}

- One event holds **all** tracked tickers, keyed by symbol.
- An event is sent at most every ``interval`` seconds (default 0.5s), and only
  when the cache changed. In Massive mode that is once per poll.
- A ticker missing from an event is no longer tracked. An empty map ``{}``
  means nothing is tracked.
- ``timestamp`` is Unix seconds (float, UTC). REST endpoints use ISO strings.
- During quiet periods a ``: ping`` comment is sent every ``heartbeat``
  seconds so proxies do not close the idle connection. EventSource ignores it.
"""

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

DEFAULT_INTERVAL = 0.5
DEFAULT_HEARTBEAT = 15.0


class _DisconnectAware(Protocol):
    async def is_disconnected(self) -> bool: ...


def create_stream_router(
    price_cache: PriceCache,
    interval: float = DEFAULT_INTERVAL,
    heartbeat: float = DEFAULT_HEARTBEAT,
) -> APIRouter:
    """Create the SSE streaming router bound to ``price_cache``.

    A fresh ``APIRouter`` is built on every call, so creating several routers
    (e.g. one per test app) never duplicates routes or leaks a stale cache.
    """
    router = APIRouter(prefix="/api/stream", tags=["streaming"])

    @router.get("/prices")
    async def stream_prices(request: Request) -> StreamingResponse:
        """SSE endpoint for live price updates (see module docstring)."""
        return StreamingResponse(
            _generate_events(price_cache, request, interval=interval, heartbeat=heartbeat),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "X-Accel-Buffering": "no",  # Disable nginx buffering if proxied
            },
        )

    return router


def format_event(prices: dict) -> str:
    """Serialize a ``{ticker: PriceUpdate}`` map as one SSE ``data:`` event."""
    payload = json.dumps({ticker: update.to_dict() for ticker, update in prices.items()})
    return f"data: {payload}\n\n"


async def _generate_events(
    price_cache: PriceCache,
    request: _DisconnectAware,
    interval: float = DEFAULT_INTERVAL,
    heartbeat: float = DEFAULT_HEARTBEAT,
) -> AsyncGenerator[str, None]:
    """Async generator that yields SSE-formatted price events.

    Stops when the client disconnects (``request.is_disconnected()``) or the
    generator is cancelled/closed by the server.
    """
    # Tell the client to retry after 1 second if the connection drops
    yield "retry: 1000\n\n"

    last_version = -1
    last_sent = time.monotonic()
    client = getattr(request, "client", None)
    client_ip = getattr(client, "host", None) or "unknown"
    logger.info("SSE client connected: %s", client_ip)

    try:
        while True:
            if await request.is_disconnected():
                logger.info("SSE client disconnected: %s", client_ip)
                break

            version, prices = price_cache.get_all_versioned()
            now = time.monotonic()
            if version != last_version:
                last_version = version
                last_sent = now
                yield format_event(prices)
            elif now - last_sent >= heartbeat:
                last_sent = now
                yield ": ping\n\n"

            await asyncio.sleep(interval)
    except asyncio.CancelledError:
        logger.info("SSE stream cancelled for: %s", client_ip)
        raise
