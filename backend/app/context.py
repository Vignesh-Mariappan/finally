"""Shared application context passed to every service function."""

from __future__ import annotations

from dataclasses import dataclass

from fastapi import Request

from app.market import MarketDataSource, PriceCache


@dataclass
class AppContext:
    db_path: str
    price_cache: PriceCache
    market_source: MarketDataSource
    user_id: str = "default"


def get_ctx(request: Request) -> AppContext:
    """FastAPI dependency: the ``AppContext`` stored on ``app.state.ctx``."""
    return request.app.state.ctx
