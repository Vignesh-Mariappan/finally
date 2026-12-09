"""SQLite connection helper, schema creation, and seeding."""

from __future__ import annotations

import sqlite3
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from pathlib import Path

SCHEMA_PATH = Path(__file__).with_name("schema.sql")

DEFAULT_USER_ID = "default"
DEFAULT_CASH = 10000.0
DEFAULT_WATCHLIST: tuple[str, ...] = (
    "AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX",
)


def utc_now() -> str:
    """Current time as an ISO 8601 UTC string (always with microseconds, so strings sort)."""
    return datetime.now(UTC).isoformat(timespec="microseconds")


def new_id() -> str:
    return str(uuid.uuid4())


@contextmanager
def connect(db_path: str) -> Iterator[sqlite3.Connection]:
    """Open a short-lived connection, configured per TEAM_CONTRACT §3, and always close it.

    The connection runs in autocommit mode (``isolation_level=None``); callers that need a
    multi-statement transaction issue ``BEGIN IMMEDIATE`` / ``COMMIT`` themselves (see
    :func:`transaction`).
    """
    conn = sqlite3.connect(db_path, timeout=5.0, isolation_level=None)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys=ON")
        conn.execute("PRAGMA busy_timeout=5000")
        conn.execute("PRAGMA journal_mode=WAL")
        yield conn
    finally:
        conn.close()


@contextmanager
def transaction(db_path: str) -> Iterator[sqlite3.Connection]:
    """Connection inside a ``BEGIN IMMEDIATE`` transaction: commit on success, roll back on error."""
    with connect(db_path) as conn:
        conn.execute("BEGIN IMMEDIATE")
        try:
            yield conn
        except BaseException:
            conn.execute("ROLLBACK")
            raise
        conn.execute("COMMIT")


def init_db(db_path: str) -> None:
    """Create the schema and seed default data. Idempotent; creates the parent dir if missing.

    The default watchlist is seeded only when the default profile is first created, so a
    user who later empties their watchlist does not get it re-seeded on restart.
    """
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    with connect(db_path) as conn:
        conn.executescript(schema)
    with transaction(db_path) as conn:
        now = utc_now()
        cur = conn.execute(
            "INSERT OR IGNORE INTO users_profile (id, cash_balance, created_at) VALUES (?, ?, ?)",
            (DEFAULT_USER_ID, DEFAULT_CASH, now),
        )
        if cur.rowcount == 1:
            conn.executemany(
                "INSERT OR IGNORE INTO watchlist (id, user_id, ticker, added_at) "
                "VALUES (?, ?, ?, ?)",
                [(new_id(), DEFAULT_USER_ID, t, now) for t in DEFAULT_WATCHLIST],
            )
