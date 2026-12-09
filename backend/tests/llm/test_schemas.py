"""Structured-output parsing and per-item normalization."""

from __future__ import annotations

import pytest

from app.llm.schemas import (
    InvalidActionError,
    LLMParseError,
    LLMResponse,
    extract_json_object,
    normalize_trade,
    normalize_watchlist_change,
    parse_llm_output,
)


class TestStrictSchema:
    def test_message_only(self):
        r = LLMResponse.model_validate_json('{"message": "hi"}')
        assert r.message == "hi" and r.trades == [] and r.watchlist_changes == []

    def test_full_shape(self):
        r = LLMResponse.model_validate_json(
            '{"message": "m", "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 5}],'
            ' "watchlist_changes": [{"ticker": "PYPL", "action": "add"}]}'
        )
        assert r.trades[0].quantity == 5.0
        assert r.watchlist_changes[0].action == "add"

    def test_json_schema_is_generated(self):
        schema = LLMResponse.model_json_schema()
        assert schema["required"] == ["message"]
        assert {"message", "trades", "watchlist_changes"} <= set(schema["properties"])


class TestParse:
    def test_plain_json(self):
        p = parse_llm_output(
            '{"message": "Buying", "trades": [{"ticker": "AAPL", "side": "buy", "quantity": 1}]}'
        )
        assert p.message == "Buying"
        assert p.trades == [{"ticker": "AAPL", "side": "buy", "quantity": 1}]
        assert p.watchlist_changes == []

    def test_message_only_and_empty_arrays(self):
        p = parse_llm_output('{"message": "x", "trades": [], "watchlist_changes": []}')
        assert (p.message, p.trades, p.watchlist_changes) == ("x", [], [])

    def test_watchlist_only(self):
        p = parse_llm_output('{"message": "x", "watchlist_changes": [{"ticker": "PYPL", "action": "add"}]}')
        assert p.watchlist_changes == [{"ticker": "PYPL", "action": "add"}]

    def test_fenced_json(self):
        p = parse_llm_output('```json\n{"message": "fenced", "trades": []}\n```')
        assert p.message == "fenced"

    def test_json_with_surrounding_prose(self):
        p = parse_llm_output('Sure! Here you go: {"message": "inner", "trades": null} Thanks.')
        assert p.message == "inner" and p.trades == []

    def test_braces_in_prose_before_json(self):
        p = parse_llm_output('Note {not json} then {"message": "real"}')
        assert p.message == "real"

    def test_null_and_missing_fields(self):
        p = parse_llm_output('{"message": null, "trades": null}')
        assert p.message == "" and p.trades == [] and p.watchlist_changes == []

    def test_single_object_instead_of_array(self):
        p = parse_llm_output('{"message": "m", "trades": {"ticker": "AAPL", "side": "buy", "quantity": 1}}')
        assert p.trades == [{"ticker": "AAPL", "side": "buy", "quantity": 1}]

    def test_junk_items_are_kept_for_per_item_reporting(self):
        p = parse_llm_output('{"message": "m", "trades": ["junk", 5]}')
        assert p.trades == ["junk", 5]

    def test_plain_text_becomes_message(self):
        p = parse_llm_output("  Your portfolio looks balanced.  ")
        assert p.message == "Your portfolio looks balanced." and p.trades == []

    @pytest.mark.parametrize("text", [None, "", "   "])
    def test_empty_raises(self, text):
        with pytest.raises(LLMParseError):
            parse_llm_output(text)

    @pytest.mark.parametrize("text", ['{"message": "broken', '{"message": }', '[1, 2]{'])
    def test_malformed_json_raises(self, text):
        with pytest.raises(LLMParseError):
            parse_llm_output(text)

    def test_top_level_array_is_not_an_object(self):
        assert extract_json_object('[{"message": "x"}]') == {"message": "x"}
        assert extract_json_object("[1, 2]") is None

    def test_message_is_truncated(self):
        p = parse_llm_output('{"message": "' + "a" * 10000 + '"}')
        assert len(p.message) == 4000


class TestNormalizeTrade:
    def test_valid(self):
        assert normalize_trade({"ticker": " aapl ", "side": " BUY ", "quantity": "5"}) == {
            "ticker": "AAPL", "side": "buy", "quantity": 5.0,
        }

    def test_alternate_keys(self):
        assert normalize_trade({"symbol": "msft", "action": "sell", "shares": 2.5}) == {
            "ticker": "MSFT", "side": "sell", "quantity": 2.5,
        }

    def test_rounds_to_4_decimals(self):
        assert normalize_trade({"ticker": "AAPL", "side": "buy", "quantity": 1.234567})["quantity"] == 1.2346

    @pytest.mark.parametrize(
        "item, fragment",
        [
            ({"ticker": "not a ticker", "side": "buy", "quantity": 1}, "Invalid ticker"),
            ({"ticker": None, "side": "buy", "quantity": 1}, "Invalid ticker"),
            ({"ticker": "AAPL", "side": "hold", "quantity": 1}, "Invalid side"),
            ({"ticker": "AAPL", "side": None, "quantity": 1}, "Invalid side"),
            ({"ticker": "AAPL", "side": "buy", "quantity": 0}, "Invalid quantity"),
            ({"ticker": "AAPL", "side": "buy", "quantity": -3}, "Invalid quantity"),
            ({"ticker": "AAPL", "side": "buy", "quantity": "lots"}, "Invalid quantity"),
            ({"ticker": "AAPL", "side": "buy", "quantity": True}, "Invalid quantity"),
            ({"ticker": "AAPL", "side": "buy", "quantity": float("nan")}, "Invalid quantity"),
            ({"ticker": "AAPL", "side": "buy", "quantity": float("inf")}, "Invalid quantity"),
            ({"ticker": "AAPL", "side": "buy", "quantity": 0.00001}, "rounds to zero"),
            ({"ticker": "AAPL", "side": "buy", "quantity": 2_000_000}, "maximum"),
            ({"ticker": "AAPL", "side": "buy"}, "Invalid quantity"),
        ],
    )
    def test_invalid(self, item, fragment):
        with pytest.raises(InvalidActionError) as info:
            normalize_trade(item)
        assert fragment in str(info.value)
        assert set(info.value.partial) == {"ticker", "side", "quantity"}
        assert isinstance(info.value.partial["quantity"], float)

    @pytest.mark.parametrize("item", ["AAPL", 5, None, ["AAPL"]])
    def test_non_dict(self, item):
        with pytest.raises(InvalidActionError) as info:
            normalize_trade(item)
        assert info.value.partial == {"ticker": "", "side": "", "quantity": 0.0}


class TestNormalizeWatchlist:
    @pytest.mark.parametrize(
        "item, expected",
        [
            ({"ticker": "pypl", "action": "add"}, {"ticker": "PYPL", "action": "add"}),
            ({"ticker": "PYPL", "action": " Remove "}, {"ticker": "PYPL", "action": "remove"}),
            ({"symbol": "pypl", "action": "watch"}, {"ticker": "PYPL", "action": "add"}),
            ({"ticker": "PYPL", "action": "unwatch"}, {"ticker": "PYPL", "action": "remove"}),
        ],
    )
    def test_valid(self, item, expected):
        assert normalize_watchlist_change(item) == expected

    @pytest.mark.parametrize(
        "item, fragment",
        [
            ({"ticker": "$$$", "action": "add"}, "Invalid ticker"),
            ({"ticker": "PYPL", "action": "buy"}, "Invalid watchlist action"),
            ({"ticker": "PYPL"}, "Invalid watchlist action"),
            ("PYPL", "Malformed"),
        ],
    )
    def test_invalid(self, item, fragment):
        with pytest.raises(InvalidActionError) as info:
            normalize_watchlist_change(item)
        assert fragment in str(info.value)
