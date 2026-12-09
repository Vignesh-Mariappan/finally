import sqlite3

import pytest

from app.db import DEFAULT_WATCHLIST, connect, get_cash, init_db, list_watchlist

TABLES = {
    "users_profile",
    "watchlist",
    "positions",
    "trades",
    "portfolio_snapshots",
    "chat_messages",
}


def _names(conn, kind):
    return {
        r["name"]
        for r in conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,))
    }


def test_creates_all_tables_and_indexes(db):
    with connect(db) as conn:
        assert TABLES <= _names(conn, "table")
        indexes = _names(conn, "index")
    assert "idx_snapshots_user_recorded" in indexes
    assert "idx_chat_user_created" in indexes


def test_connection_pragmas(db):
    with connect(db) as conn:
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 5000
        assert conn.row_factory is sqlite3.Row


def test_creates_missing_parent_directory(tmp_path):
    path = tmp_path / "nested" / "deeper" / "finally.db"
    init_db(str(path))
    assert path.exists()


def test_seed_data(db):
    assert get_cash(db) == 10000.0
    assert [w["ticker"] for w in list_watchlist(db)] == list(DEFAULT_WATCHLIST)
    assert list(DEFAULT_WATCHLIST) == [
        "AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX",
    ]


def test_init_db_is_idempotent(db):
    init_db(db)
    init_db(db)
    with connect(db) as conn:
        assert conn.execute("SELECT COUNT(*) FROM users_profile").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM watchlist").fetchone()[0] == 10
    assert get_cash(db) == 10000.0


def test_init_db_preserves_existing_state(db):
    from app.db import apply_trade, remove_watchlist

    apply_trade(db, "AAPL", "buy", 1, 100.0)
    for t in DEFAULT_WATCHLIST:
        remove_watchlist(db, t)
    init_db(db)
    assert get_cash(db) == pytest.approx(9900.0)
    assert list_watchlist(db) == []  # not re-seeded once the profile exists


def test_unique_constraints(db):
    with connect(db) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO watchlist (id, user_id, ticker, added_at) VALUES ('x', 'default', 'AAPL', 'now')"
            )
        conn.execute(
            "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
            "VALUES ('p1', 'default', 'AAPL', 1, 1, 'now')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO positions (id, user_id, ticker, quantity, avg_cost, updated_at) "
                "VALUES ('p2', 'default', 'AAPL', 1, 1, 'now')"
            )
        # Same ticker for another user is fine.
        conn.execute(
            "INSERT INTO watchlist (id, user_id, ticker, added_at) VALUES ('y', 'other', 'AAPL', 'now')"
        )


def test_check_constraints(db):
    with connect(db) as conn:
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO trades (id, ticker, side, quantity, price, executed_at) "
                "VALUES ('t', 'AAPL', 'hold', 1, 1, 'now')"
            )
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO chat_messages (id, role, content, created_at) "
                "VALUES ('c', 'system', 'x', 'now')"
            )


def test_user_id_defaults(db):
    with connect(db) as conn:
        conn.execute(
            "INSERT INTO portfolio_snapshots (id, total_value, recorded_at) VALUES ('s', 1, 'now')"
        )
        row = conn.execute("SELECT user_id FROM portfolio_snapshots WHERE id = 's'").fetchone()
    assert row["user_id"] == "default"
