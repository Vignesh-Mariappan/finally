import threading

import pytest

from app.db import (
    InsufficientCashError,
    add_watchlist,
    apply_trade,
    get_cash,
    get_position,
    list_trades,
    record_snapshot,
)


def _run(n, target):
    errors: list[BaseException] = []
    barrier = threading.Barrier(n)

    def worker(i):
        barrier.wait()
        try:
            target(i)
        except BaseException as exc:
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(i,)) for i in range(n)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return errors


def test_concurrent_buys_are_serialized(db):
    errors = _run(20, lambda i: apply_trade(db, "AAPL", "buy", 1, 100.0))
    assert errors == []
    assert get_cash(db) == pytest.approx(8000.0)
    assert get_position(db, "AAPL")["quantity"] == pytest.approx(20.0)
    assert len(list_trades(db)) == 20


def test_concurrent_overspend_only_one_succeeds(db):
    # Each buy costs $6,000 of the $10,000 — only one may succeed.
    errors = _run(8, lambda i: apply_trade(db, "NVDA", "buy", 6, 1000.0))
    assert len(errors) == 7
    assert all(isinstance(e, InsufficientCashError) for e in errors)
    assert get_cash(db) == pytest.approx(4000.0)
    assert len(list_trades(db)) == 1


def test_concurrent_mixed_writes(db):
    def work(i):
        if i % 3 == 0:
            apply_trade(db, "MSFT", "buy", 1, 10.0)
        elif i % 3 == 1:
            record_snapshot(db, 10000.0 + i)
        else:
            add_watchlist(db, f"T{i}")

    assert _run(30, work) == []
    assert get_position(db, "MSFT")["quantity"] == pytest.approx(10.0)
