"""Typed errors raised by the database layer.

Every error carries a human-readable message (``str(err)``) that services can
return directly as an API ``detail``.
"""


class DBError(Exception):
    """Base class for all database-layer errors."""


class NotFoundError(DBError):
    """The requested row does not exist (e.g. removing a ticker not on the watchlist)."""


class AlreadyExistsError(DBError):
    """A row with the same unique key already exists (e.g. duplicate watchlist ticker)."""


class TradeRejectedError(DBError):
    """A trade was rejected by a business rule; no state was changed."""


class InsufficientCashError(TradeRejectedError):
    """A buy would cost more than the available cash."""


class InsufficientSharesError(TradeRejectedError):
    """A sell asks for more shares than are held."""
