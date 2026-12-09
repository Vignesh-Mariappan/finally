"""FastAPI application: API routers, SSE stream, background snapshots, static frontend."""

from __future__ import annotations

import asyncio
import contextlib
import logging
import os
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.api.health import create_health_router
from app.api.portfolio import create_portfolio_router
from app.api.watchlist import create_watchlist_router
from app.config import Settings, get_settings
from app.context import AppContext
from app.db import init_db, list_positions
from app.llm import create_chat_router
from app.market import (
    MarketDataSource,
    PriceCache,
    create_market_data_source,
    create_stream_router,
)
from app.services.portfolio import (
    ServiceError,
    record_portfolio_snapshot,
    tracked_tickers,
)

logger = logging.getLogger(__name__)

STARTUP_PRICE_WAIT_SECONDS = 2.0

MarketSourceFactory = Callable[[PriceCache], MarketDataSource]


async def _wait_for_prices(ctx: AppContext, tickers: set[str], timeout: float) -> None:
    """Give the source a moment to price held tickers before the startup snapshot."""
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if all(ctx.price_cache.get_price(t) is not None for t in tickers):
            return
        await asyncio.sleep(0.1)


def _safe_snapshot(ctx: AppContext) -> None:
    try:
        record_portfolio_snapshot(ctx)
    except Exception:
        logger.exception("Failed to record portfolio snapshot")


async def _snapshot_loop(ctx: AppContext, interval: float) -> None:
    while True:
        await asyncio.sleep(interval)
        _safe_snapshot(ctx)


def create_app(
    settings: Settings | None = None,
    market_source_factory: MarketSourceFactory | None = None,
) -> FastAPI:
    """Build the app. Tests pass ``settings`` (tmp DB) and a fake source factory."""
    settings = settings or get_settings()
    cache = PriceCache()
    source = (market_source_factory or create_market_data_source)(cache)
    ctx = AppContext(db_path=settings.db_path, price_cache=cache, market_source=source)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        init_db(ctx.db_path)
        tickers = tracked_tickers(ctx)
        await source.start(sorted(tickers))
        held = {p["ticker"] for p in list_positions(ctx.db_path, ctx.user_id)}
        await _wait_for_prices(ctx, held, STARTUP_PRICE_WAIT_SECONDS)
        _safe_snapshot(ctx)
        task = asyncio.create_task(_snapshot_loop(ctx, settings.snapshot_interval_seconds))
        try:
            yield
        finally:
            task.cancel()
            with contextlib.suppress(asyncio.CancelledError):
                await task
            await source.stop()

    app = FastAPI(title="FinAlly", lifespan=lifespan)
    app.state.ctx = ctx
    app.state.settings = settings

    @app.exception_handler(ServiceError)
    async def service_error_handler(request: Request, exc: ServiceError) -> JSONResponse:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})

    app.include_router(create_health_router())
    app.include_router(create_portfolio_router())
    app.include_router(create_watchlist_router())
    app.include_router(create_chat_router())
    app.include_router(create_stream_router(cache))

    if os.path.isdir(settings.static_dir):
        app.mount("/", StaticFiles(directory=settings.static_dir, html=True), name="static")
    else:
        logger.info("Static dir %s not found; serving API only", settings.static_dir)

    return app


app = create_app()
