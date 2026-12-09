"""Shared fixtures: an app on a temp DB with a fake, fully controllable market source.

The fake source never writes prices on its own; tests set prices with
``ctx.price_cache.update(ticker, price)`` (or the ``set_price`` fixture).
"""

from __future__ import annotations

from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.context import AppContext
from app.db import init_db
from app.main import create_app
from app.market import MarketDataSource, PriceCache, validate_ticker
from app.services.portfolio import tracked_tickers

DEFAULT_PRICES = {
    "AAPL": 190.0,
    "GOOGL": 175.0,
    "MSFT": 420.0,
    "AMZN": 185.0,
    "TSLA": 250.0,
    "NVDA": 800.0,
    "META": 500.0,
    "JPM": 195.0,
    "V": 280.0,
    "NFLX": 600.0,
}


class FakeMarketSource(MarketDataSource):
    """In-memory source: tracks tickers, never invents prices."""

    def __init__(self, cache: PriceCache) -> None:
        self.cache = cache
        self.tickers: set[str] = set()
        self.running = False
        self.healthy = True
        self.started_with: list[str] | None = None
        # Tickers priced immediately on add_ticker (mimics the simulator's seeding)
        self.auto_prices: dict[str, float] = {}

    async def start(self, tickers: list[str]) -> None:
        if self.running:
            raise RuntimeError("already running")
        self.running = True
        self.started_with = list(tickers)
        self.tickers = set(tickers)

    async def stop(self) -> None:
        self.running = False

    async def add_ticker(self, ticker: str) -> None:
        ticker = validate_ticker(ticker)
        self.tickers.add(ticker)
        if ticker in self.auto_prices:
            self.cache.update(ticker, self.auto_prices[ticker])

    async def remove_ticker(self, ticker: str) -> None:
        self.tickers.discard(ticker.strip().upper())
        self.cache.remove(ticker)

    def get_tickers(self) -> list[str]:
        return sorted(self.tickers)

    def status(self) -> dict[str, Any]:
        return {"source": "fake", "running": self.running, "healthy": self.healthy}


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        db_path=str(tmp_path / "db" / "finally.db"),
        static_dir=str(tmp_path / "no-static"),
        openrouter_api_key=None,
        llm_mock=True,
        snapshot_interval_seconds=3600,
    )


@pytest.fixture
def app(settings):
    return create_app(settings, market_source_factory=FakeMarketSource)


@pytest.fixture
def ctx(app) -> AppContext:
    return app.state.ctx


@pytest.fixture
def source(ctx) -> FakeMarketSource:
    return ctx.market_source


@pytest.fixture
def client(app, ctx):
    """Started app (lifespan ran) with the default tickers priced."""
    with TestClient(app) as test_client:
        for ticker, price in DEFAULT_PRICES.items():
            ctx.price_cache.update(ticker, price)
        yield test_client


@pytest.fixture
def set_price(ctx):
    def _set(ticker: str, price: float) -> None:
        ctx.price_cache.update(ticker, price)

    return _set


@pytest.fixture
async def service_ctx(tmp_path) -> AppContext:
    """A started context without an app, for calling services directly."""
    db_path = str(tmp_path / "svc.db")
    init_db(db_path)
    cache = PriceCache()
    source = FakeMarketSource(cache)
    ctx = AppContext(db_path=db_path, price_cache=cache, market_source=source)
    await source.start(sorted(tracked_tickers(ctx)))
    for ticker, price in DEFAULT_PRICES.items():
        cache.update(ticker, price)
    yield ctx
    await source.stop()
