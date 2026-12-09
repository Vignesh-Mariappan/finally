import pytest

from app.db import (
    AlreadyExistsError,
    DBError,
    NotFoundError,
    add_watchlist,
    list_watchlist,
    remove_watchlist,
)


def tickers(db, user_id="default"):
    return [w["ticker"] for w in list_watchlist(db, user_id)]


def test_list_shape(db):
    item = list_watchlist(db)[0]
    assert set(item) == {"ticker", "added_at"}
    assert item["added_at"].endswith("+00:00")


def test_add_appends_in_order(db):
    first = add_watchlist(db, "PYPL")
    assert first["ticker"] == "PYPL"
    assert first["added_at"].endswith("+00:00")
    add_watchlist(db, "AMD")
    assert tickers(db)[-2:] == ["PYPL", "AMD"]


def test_add_normalizes_ticker(db):
    assert add_watchlist(db, "  pypl ")["ticker"] == "PYPL"
    assert "PYPL" in tickers(db)


def test_duplicate_raises(db):
    with pytest.raises(AlreadyExistsError, match="AAPL is already in the watchlist"):
        add_watchlist(db, "AAPL")
    with pytest.raises(DBError):
        add_watchlist(db, "aapl")
    assert tickers(db).count("AAPL") == 1


def test_remove(db):
    remove_watchlist(db, "tsla")
    assert "TSLA" not in tickers(db)
    assert len(tickers(db)) == 9


def test_remove_missing_raises(db):
    with pytest.raises(NotFoundError, match="PYPL is not in the watchlist"):
        remove_watchlist(db, "PYPL")


def test_readd_after_remove_goes_to_end(db):
    remove_watchlist(db, "AAPL")
    add_watchlist(db, "AAPL")
    assert tickers(db)[-1] == "AAPL"


def test_users_are_isolated(db):
    add_watchlist(db, "AAPL", user_id="other")
    assert tickers(db, "other") == ["AAPL"]
    remove_watchlist(db, "AAPL", user_id="other")
    assert "AAPL" in tickers(db)
