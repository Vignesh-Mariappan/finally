"""Structured-output schemas for the FinAlly chat assistant.

Two layers:

* ``LLMResponse`` (+ ``TradeAction`` / ``WatchlistAction``) is the strict
  schema sent to the model as ``response_format``. It documents exactly what we
  want back.
* ``parse_llm_output`` is the *lenient* reader used on whatever text actually
  comes back. It extracts JSON from fenced or chatty output, and returns raw
  action items untouched so that ``normalize_trade`` / ``normalize_watchlist_change``
  can validate each one on its own. A single junk item never invalidates the
  whole response; it is reported back as a failed action instead.
"""

from __future__ import annotations

import json
import math
import re
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field

from app.market import validate_ticker

MAX_QUANTITY = 1_000_000
MAX_ACTIONS_PER_KIND = 10
MAX_MESSAGE_CHARS = 4000


# --------------------------------------------------------------------------- #
# Strict schema (what we ask the model for)
# --------------------------------------------------------------------------- #


class TradeAction(BaseModel):
    ticker: str = Field(description="Ticker symbol, e.g. AAPL")
    side: Literal["buy", "sell"]
    quantity: float = Field(description="Number of shares (fractional allowed), > 0")


class WatchlistAction(BaseModel):
    ticker: str = Field(description="Ticker symbol, e.g. PYPL")
    action: Literal["add", "remove"]


class LLMResponse(BaseModel):
    message: str = Field(description="Conversational reply shown to the user")
    trades: list[TradeAction] = Field(default_factory=list)
    watchlist_changes: list[WatchlistAction] = Field(default_factory=list)


# --------------------------------------------------------------------------- #
# Lenient parsing (what we accept back)
# --------------------------------------------------------------------------- #


class LLMParseError(ValueError):
    """The model output contained no usable response."""


@dataclass
class ParsedResponse:
    message: str
    trades: list[Any] = field(default_factory=list)
    watchlist_changes: list[Any] = field(default_factory=list)


_FENCE_RE = re.compile(r"```(?:json|JSON)?\s*(.*?)```", re.DOTALL)


def extract_json_object(text: str) -> dict | None:
    """Return the first JSON object found in ``text`` (plain, fenced, or embedded)."""
    stripped = text.strip()
    candidates = [stripped]
    candidates.extend(m.group(1).strip() for m in _FENCE_RE.finditer(text))
    for candidate in candidates:
        try:
            value = json.loads(candidate)
        except (ValueError, TypeError):
            continue
        if isinstance(value, dict):
            return value
    decoder = json.JSONDecoder()
    for idx, char in enumerate(text):
        if char != "{":
            continue
        try:
            value, _ = decoder.raw_decode(text, idx)
        except ValueError:
            continue
        if isinstance(value, dict):
            return value
    return None


def _as_list(value: Any) -> list[Any]:
    if value is None:
        return []
    if isinstance(value, list):
        return value
    if isinstance(value, dict):  # a single action object instead of an array
        return [value]
    return [value]  # junk; will be reported as a failed item


def parse_llm_output(text: str | None) -> ParsedResponse:
    """Parse raw model output into a ``ParsedResponse``.

    * Valid JSON object (optionally fenced or surrounded by prose) → fields are read
      leniently; ``message`` defaults to ``""`` when missing.
    * No JSON object at all but non-empty text → the text itself becomes the message,
      with no actions (the model simply talked).
    * Empty output → ``LLMParseError``.
    """
    if text is None or not text.strip():
        raise LLMParseError("Empty response from model")
    data = extract_json_object(text)
    if data is None:
        if "{" in text:  # looked like JSON but was broken — don't show it to the user
            raise LLMParseError("Malformed JSON in model response")
        return ParsedResponse(message=text.strip()[:MAX_MESSAGE_CHARS])
    message = data.get("message")
    if not isinstance(message, str):
        message = "" if message is None else str(message)
    return ParsedResponse(
        message=message.strip()[:MAX_MESSAGE_CHARS],
        trades=_as_list(data.get("trades")),
        watchlist_changes=_as_list(data.get("watchlist_changes")),
    )


# --------------------------------------------------------------------------- #
# Per-item normalization
# --------------------------------------------------------------------------- #


class InvalidActionError(ValueError):
    """A single proposed action is malformed. ``partial`` holds best-effort fields."""

    def __init__(self, message: str, partial: dict):
        super().__init__(message)
        self.partial = partial


def _first(item: dict, *keys: str) -> Any:
    for key in keys:
        if key in item and item[key] is not None:
            return item[key]
    return None


def _display_ticker(raw: Any) -> str:
    if isinstance(raw, str):
        return raw.strip().upper()[:12]
    return "" if raw is None else str(raw)[:12]


def _coerce_quantity(raw: Any) -> float | None:
    if isinstance(raw, bool):
        return None
    if isinstance(raw, (int, float)):
        return float(raw)
    if isinstance(raw, str):
        try:
            return float(raw.strip().replace(",", ""))
        except ValueError:
            return None
    return None


def normalize_trade(item: Any) -> dict:
    """Validate one proposed trade → ``{ticker, side, quantity}`` or ``InvalidActionError``."""
    if not isinstance(item, dict):
        raise InvalidActionError(
            "Malformed trade instruction", {"ticker": "", "side": "", "quantity": 0.0}
        )
    raw_ticker = _first(item, "ticker", "symbol")
    raw_side = _first(item, "side", "action")
    raw_qty = _first(item, "quantity", "qty", "shares")

    side = raw_side.strip().lower() if isinstance(raw_side, str) else ""
    qty = _coerce_quantity(raw_qty)
    partial = {
        "ticker": _display_ticker(raw_ticker),
        "side": side[:10],
        "quantity": qty if qty is not None and math.isfinite(qty) else 0.0,
    }
    try:
        ticker = validate_ticker(raw_ticker)
    except ValueError:
        raise InvalidActionError(f"Invalid ticker symbol: {raw_ticker!r}", partial) from None
    partial["ticker"] = ticker
    if side not in ("buy", "sell"):
        raise InvalidActionError(f"Invalid side {raw_side!r}; must be 'buy' or 'sell'", partial)
    if qty is None or not math.isfinite(qty) or qty <= 0:
        raise InvalidActionError(f"Invalid quantity {raw_qty!r}; must be > 0", partial)
    qty = round(qty, 4)
    if qty <= 0:
        raise InvalidActionError("Quantity rounds to zero (max 4 decimals)", partial)
    if qty > MAX_QUANTITY:
        raise InvalidActionError(f"Quantity exceeds the maximum of {MAX_QUANTITY:,}", partial)
    return {"ticker": ticker, "side": side, "quantity": qty}


_ADD_WORDS = {"add", "watch"}
_REMOVE_WORDS = {"remove", "delete", "unwatch"}


def normalize_watchlist_change(item: Any) -> dict:
    """Validate one proposed watchlist change → ``{ticker, action}`` or ``InvalidActionError``."""
    if not isinstance(item, dict):
        raise InvalidActionError("Malformed watchlist instruction", {"ticker": "", "action": ""})
    raw_ticker = _first(item, "ticker", "symbol")
    raw_action = _first(item, "action", "change", "op")
    word = raw_action.strip().lower() if isinstance(raw_action, str) else ""
    action = "add" if word in _ADD_WORDS else "remove" if word in _REMOVE_WORDS else word[:10]
    partial = {"ticker": _display_ticker(raw_ticker), "action": action}
    try:
        ticker = validate_ticker(raw_ticker)
    except ValueError:
        raise InvalidActionError(f"Invalid ticker symbol: {raw_ticker!r}", partial) from None
    partial["ticker"] = ticker
    if action not in ("add", "remove"):
        raise InvalidActionError(
            f"Invalid watchlist action {raw_action!r}; must be 'add' or 'remove'", partial
        )
    return {"ticker": ticker, "action": action}
