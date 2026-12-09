import pytest

from app.db import (
    add_chat_message,
    list_chat_messages,
    list_snapshots,
    record_snapshot,
)


def test_record_snapshot_shape(db):
    snap = record_snapshot(db, 10000)
    assert set(snap) == {"id", "total_value", "recorded_at"}
    assert snap["total_value"] == 10000.0
    assert list_snapshots(db) == [snap]


def test_snapshots_oldest_to_newest_most_recent_limit(db):
    for i in range(10):
        record_snapshot(db, 10000.0 + i)
    values = [s["total_value"] for s in list_snapshots(db)]
    assert values == [10000.0 + i for i in range(10)]
    assert [s["total_value"] for s in list_snapshots(db, limit=3)] == [10007.0, 10008.0, 10009.0]


def test_snapshots_per_user(db):
    record_snapshot(db, 1.0, user_id="other")
    assert list_snapshots(db) == []
    assert len(list_snapshots(db, user_id="other")) == 1


def test_chat_message_shape_and_null_actions(db):
    msg = add_chat_message(db, "user", "Buy 5 AAPL")
    assert set(msg) == {"id", "role", "content", "actions", "created_at"}
    assert msg["actions"] is None
    assert list_chat_messages(db) == [msg]


def test_actions_json_round_trip(db):
    actions = {
        "trades": [
            {"ticker": "AAPL", "side": "buy", "quantity": 5, "status": "executed",
             "price": 190.5, "error": None},
        ],
        "watchlist_changes": [
            {"ticker": "PYPL", "action": "add", "status": "failed",
             "error": "PYPL is already in the watchlist — ünïcode"},
        ],
    }
    msg = add_chat_message(db, "assistant", "Done.", actions)
    stored = list_chat_messages(db)[0]
    assert stored["actions"] == actions
    assert stored == msg


def test_empty_actions_dict_is_not_none(db):
    add_chat_message(db, "assistant", "Hi", {"trades": [], "watchlist_changes": []})
    assert list_chat_messages(db)[0]["actions"] == {"trades": [], "watchlist_changes": []}


def test_chat_ordering_and_limit(db):
    for i in range(25):
        add_chat_message(db, "user" if i % 2 == 0 else "assistant", f"m{i}")
    default = list_chat_messages(db)
    assert len(default) == 20
    assert [m["content"] for m in default] == [f"m{i}" for i in range(5, 25)]
    assert [m["content"] for m in list_chat_messages(db, limit=2)] == ["m23", "m24"]
    assert len(list_chat_messages(db, limit=100)) == 25


def test_invalid_role_rejected(db):
    with pytest.raises(ValueError):
        add_chat_message(db, "system", "nope")
    assert list_chat_messages(db) == []
