"""Market data subsystem for FinAlly.

Public API:
    PriceUpdate               - Immutable price snapshot dataclass
    PriceCache                - Thread-safe in-memory price store
    MarketDataSource          - Abstract interface for data providers
    create_market_data_source - Factory that selects simulator or Massive
    create_stream_router      - FastAPI router factory for the SSE endpoint
    sync_tracked_tickers      - Make a source track exactly watchlist ∪ positions
    normalize_ticker / validate_ticker / is_valid_ticker - ticker helpers
"""

from .cache import PriceCache
from .factory import create_market_data_source
from .interface import MarketDataSource, sync_tracked_tickers
from .models import PriceUpdate
from .stream import create_stream_router
from .tickers import is_valid_ticker, normalize_ticker, validate_ticker

__all__ = [
    "PriceUpdate",
    "PriceCache",
    "MarketDataSource",
    "create_market_data_source",
    "create_stream_router",
    "sync_tracked_tickers",
    "is_valid_ticker",
    "normalize_ticker",
    "validate_ticker",
]
