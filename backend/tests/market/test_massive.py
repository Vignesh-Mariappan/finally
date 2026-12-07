"""Tests for MassiveDataSource.

These use the REAL ``massive`` RESTClient and response models, and stub only
the HTTP transport (``RESTClient.client``, a urllib3 PoolManager). URL and
field-name mistakes therefore fail here, unlike tests built on MagicMock
snapshots that have any attribute you ask for.
"""

import asyncio
import json
import math
import threading
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from massive import RESTClient

from app.market.cache import PriceCache
from app.market.massive_client import MassiveDataSource, extract_price, is_not_authorized

SNAPSHOT_PATH = "/v2/snapshot/locale/us/markets/stocks/tickers"
NS = 1675190399000000000  # lastTrade.t, nanoseconds
MS = 1675190340000  # min.t, milliseconds


class FakeResponse:
    headers: dict = {}

    def __init__(self, body: dict | str, status: int = 200) -> None:
        raw = body if isinstance(body, str) else json.dumps(body)
        self.data = raw.encode()
        self.status = status


class FakeHttp:
    """Stands in for RESTClient.client (a urllib3 PoolManager)."""

    def __init__(self, handler) -> None:
        self.handler = handler
        self.urls: list[str] = []
        self.fields: list[dict] = []

    def request(self, method, url, fields=None, headers=None, **kwargs):
        self.urls.append(url)
        self.fields.append(fields or {})
        return self.handler(url)


def snap(ticker, *, trade=None, minute=None, day=None, prev=None) -> dict:
    d: dict = {"ticker": ticker}
    if trade is not None:
        d["lastTrade"] = {"p": trade, "t": NS}
    if minute is not None:
        d["min"] = {"c": minute, "t": MS}
    if day is not None:
        d["day"] = {"c": day}
    if prev is not None:
        d["prevDay"] = {"c": prev}
    return d


def snapshot_body(*snaps: dict) -> dict:
    return {"status": "OK", "tickers": list(snaps)}


NOT_AUTHORIZED = FakeResponse(
    {"status": "NOT_AUTHORIZED", "message": "Your plan doesn't include this data"}, 403
)


def make_source(handler, tickers=("AAPL",), poll_interval=60.0):
    cache = PriceCache()
    source = MassiveDataSource(api_key="k", price_cache=cache, poll_interval=poll_interval)
    source._tickers = list(tickers)
    source._running = True
    source._client = RESTClient(api_key="k", retries=0)
    http = FakeHttp(handler)
    source._client.client = http
    return source, cache, http


# --- extract_price -----------------------------------------------------------


class TestExtractPrice:
    def _model(self, d):
        from massive.rest.models import TickerSnapshot

        return TickerSnapshot.from_dict(d)

    def test_last_trade_preferred_nanoseconds(self):
        price, ts, ref = extract_price(
            self._model(snap("AAPL", trade=191.25, minute=191.0, prev=190.0))
        )
        assert price == 191.25
        assert ts == NS / 1e9
        assert ref == 190.0

    def test_starter_plan_falls_back_to_minute_bar_milliseconds(self):
        price, ts, _ = extract_price(self._model(snap("AAPL", minute=191.15)))
        assert price == 191.15
        assert ts == MS / 1e3

    def test_zero_values_count_as_missing(self):
        """Bars are zeroed around 4am ET; 0 must never become a price."""
        price, ts, ref = extract_price(
            self._model(snap("AAPL", trade=0, minute=0, day=0, prev=188.5))
        )
        assert price == 188.5
        assert ts is None
        assert ref == 188.5

    def test_day_close_fallback(self):
        price, ts, _ = extract_price(self._model(snap("AAPL", day=189.0)))
        assert (price, ts) == (189.0, None)

    def test_nothing_usable_returns_none(self):
        assert extract_price(self._model(snap("AAPL"))) is None

    def test_negative_and_nan_rejected(self):
        s = SimpleNamespace(
            last_trade=SimpleNamespace(price=-1.0, sip_timestamp=NS),
            min=SimpleNamespace(close=math.nan, timestamp=MS),
            day=None,
            prev_day=None,
        )
        assert extract_price(s) is None

    def test_is_not_authorized(self):
        from massive.exceptions import BadResponse

        assert is_not_authorized(BadResponse('{"status":"NOT_AUTHORIZED"}'))
        assert not is_not_authorized(BadResponse('{"status":"ERROR"}'))
        assert not is_not_authorized(BadResponse("not json"))


# --- polling -----------------------------------------------------------------


@pytest.mark.asyncio
class TestMassivePolling:
    async def test_snapshot_url_and_price(self):
        source, cache, http = make_source(
            lambda url: FakeResponse(snapshot_body(snap("AAPL", trade=191.25, prev=190.0)))
        )
        await source._poll_once()

        assert http.urls[0].endswith(SNAPSHOT_PATH)
        assert "SnapshotMarketType" not in http.urls[0]
        assert http.fields[0].get("tickers") == "AAPL"
        update = cache.get("AAPL")
        assert update.price == 191.25
        assert update.timestamp == NS / 1e9  # nanoseconds → seconds (M1)
        assert update.reference_price == 190.0
        assert update.day_change == 1.25

    async def test_timestamp_is_plausible(self):
        """Guard against the old ms/ns mix-up: the year must be sane."""
        source, cache, _ = make_source(
            lambda url: FakeResponse(snapshot_body(snap("AAPL", trade=191.25)))
        )
        await source._poll_once()
        assert 1e9 < cache.get("AAPL").timestamp < 1e10

    async def test_multiple_tickers_and_lowercase_response(self):
        source, cache, _ = make_source(
            lambda url: FakeResponse(
                snapshot_body(snap("AAPL", trade=190.5), snap(" googl ", trade=175.25))
            ),
            tickers=["AAPL", "GOOGL"],
        )
        await source._poll_once()
        assert cache.get_price("AAPL") == 190.5
        assert cache.get_price("GOOGL") == 175.25

    async def test_unusable_snapshot_skipped(self):
        source, cache, _ = make_source(
            lambda url: FakeResponse(snapshot_body(snap("AAPL", trade=190.5), snap("BAD"))),
            tickers=["AAPL", "BAD"],
        )
        await source._poll_once()
        assert cache.get_price("AAPL") == 190.5
        assert cache.get("BAD") is None
        assert source.status()["last_error"] is None

    async def test_untracked_ticker_in_response_ignored(self):
        source, cache, _ = make_source(
            lambda url: FakeResponse(snapshot_body(snap("AAPL", trade=1.5), snap("MSFT", trade=2)))
        )
        await source._poll_once()
        assert "MSFT" not in cache

    async def test_empty_response_is_no_data(self):
        source, cache, _ = make_source(lambda url: FakeResponse({"status": "OK"}))
        await source._poll_once()
        assert len(cache) == 0

    async def test_rate_limit_does_not_crash_and_is_reported(self):
        body = {"status": "ERROR", "error": "You've exceeded the maximum requests per minute"}
        source, cache, _ = make_source(lambda url: FakeResponse(body, 429))
        await source._poll_once()  # must not raise
        assert cache.get("AAPL") is None
        status = source.status()
        assert status["consecutive_failures"] == 1
        assert "exceeded" in status["last_error"]
        assert status["mode"] == "snapshot"  # 429 must not flip to EOD

    async def test_network_error_does_not_crash(self):
        def boom(url):
            raise ConnectionError("network down")

        source, cache, _ = make_source(boom)
        await source._poll_once()
        assert cache.get("AAPL") is None
        assert "network down" in source.status()["last_error"]

    async def test_success_clears_error(self):
        responses = iter(
            [FakeResponse("oops", 500), FakeResponse(snapshot_body(snap("AAPL", trade=2.5)))]
        )
        source, cache, _ = make_source(lambda url: next(responses))
        await source._poll_once()
        assert source.status()["consecutive_failures"] == 1
        await source._poll_once()
        assert source.status()["consecutive_failures"] == 0
        assert source.status()["last_error"] is None
        assert source.status()["last_update_at"] is not None

    async def test_not_authorized_switches_to_end_of_day(self):
        def handler(url):
            if "/v2/snapshot/" in url:
                return NOT_AUTHORIZED
            return FakeResponse(
                {
                    "status": "OK",
                    "results": [
                        {"T": "AAPL", "c": 189.75, "t": 1675112400000},
                        {"T": "ZZZZ", "c": 5.0, "t": 1675112400000},
                    ],
                }
            )

        source, cache, http = make_source(handler)
        await source._poll_once()

        assert source.status()["mode"] == "end_of_day"
        assert any("/v2/aggs/grouped/locale/us/market/stocks/" in u for u in http.urls)
        assert cache.get_price("AAPL") == 189.75
        assert cache.get("AAPL").timestamp == 1675112400.0
        assert "ZZZZ" not in cache

        # Later polls go straight to end-of-day, no more snapshot calls
        http.urls.clear()
        await source._poll_once()
        assert all("/v2/snapshot/" not in u for u in http.urls)

    async def test_end_of_day_skips_holidays_and_unreleased_days(self):
        calls = {"n": 0}

        def handler(url):
            if "/v2/snapshot/" in url:
                return NOT_AUTHORIZED
            calls["n"] += 1
            if calls["n"] == 1:
                return NOT_AUTHORIZED  # yesterday not released to Basic yet
            if calls["n"] == 2:
                return FakeResponse({"status": "OK", "results": []})  # holiday
            return FakeResponse({"status": "OK", "results": [{"T": "AAPL", "c": 180.0}]})

        source, cache, _ = make_source(handler)
        await source._poll_once()
        assert calls["n"] == 3
        assert cache.get_price("AAPL") == 180.0

    async def test_end_of_day_gives_up_after_lookback(self):
        def handler(url):
            return NOT_AUTHORIZED

        source, cache, http = make_source(handler)
        await source._poll_once()
        grouped = [u for u in http.urls if "/grouped/" in u]
        assert len(grouped) == MassiveDataSource.EOD_MAX_LOOKBACK
        assert len(cache) == 0

    async def test_removal_during_poll_does_not_resurrect_ticker(self):
        """M2: a ticker removed while a request is in flight must stay removed."""
        in_request = threading.Event()
        release = threading.Event()

        def handler(url):
            in_request.set()
            release.wait(5)
            return FakeResponse(
                snapshot_body(snap("AAPL", trade=190.0), snap("GOOGL", trade=175.0))
            )

        source, cache, _ = make_source(handler, tickers=["AAPL", "GOOGL"])
        cache.update("GOOGL", 170.0)
        poll = asyncio.create_task(source._poll_once())
        await asyncio.to_thread(in_request.wait, 5)

        await source.remove_ticker("GOOGL")
        release.set()
        await poll

        assert cache.get_price("AAPL") == 190.0
        assert "GOOGL" not in cache

    async def test_no_writes_after_stop_during_poll(self):
        in_request = threading.Event()
        release = threading.Event()

        def handler(url):
            in_request.set()
            release.wait(5)
            return FakeResponse(snapshot_body(snap("AAPL", trade=190.0)))

        source, cache, _ = make_source(handler)
        poll = asyncio.create_task(source._poll_once())
        await asyncio.to_thread(in_request.wait, 5)
        await source.stop()
        release.set()
        await poll
        assert "AAPL" not in cache

    async def test_empty_tickers_skips_poll(self):
        source, _, http = make_source(lambda url: FakeResponse(snapshot_body()), tickers=[])
        await source._poll_once()
        assert http.urls == []


# --- lifecycle and ticker management ------------------------------------------


@pytest.mark.asyncio
class TestMassiveLifecycle:
    async def test_add_ticker_normalizes(self):
        source = MassiveDataSource(api_key="k", price_cache=PriceCache())
        await source.add_ticker("  aapl ")
        await source.add_ticker("AAPL")
        assert source.get_tickers() == ["AAPL"]

    async def test_add_ticker_rejects_malformed(self):
        source = MassiveDataSource(api_key="k", price_cache=PriceCache())
        with pytest.raises(ValueError):
            await source.add_ticker("NOT A TICKER")
        assert source.get_tickers() == []

    async def test_add_ticker_wakes_eod_loop(self):
        source = MassiveDataSource(api_key="k", price_cache=PriceCache())
        await source.add_ticker("AAPL")
        assert source._wake.is_set()

    async def test_remove_ticker_clears_cache(self):
        cache = PriceCache()
        source = MassiveDataSource(api_key="k", price_cache=cache)
        source._tickers = ["AAPL", "GOOGL"]
        cache.update("AAPL", 190.00)

        await source.remove_ticker("aapl")
        assert source.get_tickers() == ["GOOGL"]
        assert cache.get("AAPL") is None

    async def _start(self, source, body, tickers):
        with patch("app.market.massive_client.RESTClient") as rest_cls:
            client = RESTClient(api_key="k", retries=0)
            client.client = FakeHttp(lambda url: FakeResponse(body))
            rest_cls.return_value = client
            await source.start(tickers)
            return rest_cls

    async def test_start_polls_immediately_and_normalizes(self):
        cache = PriceCache()
        source = MassiveDataSource(api_key="k", price_cache=cache, poll_interval=60.0)
        rest_cls = await self._start(
            source, snapshot_body(snap("AAPL", trade=190.5)), ["aapl", "AAPL ", "bad ticker!"]
        )
        assert rest_cls.call_args.kwargs.get("retries") == 0  # the loop is the retry
        assert source.get_tickers() == ["AAPL"]
        assert cache.get_price("AAPL") == 190.5
        status = source.status()
        assert status["running"] and status["healthy"]
        await source.stop()
        assert source.status()["running"] is False

    async def test_start_twice_raises(self):
        source = MassiveDataSource(api_key="k", price_cache=PriceCache(), poll_interval=60.0)
        await self._start(source, snapshot_body(), ["AAPL"])
        with pytest.raises(RuntimeError):
            await source.start(["AAPL"])
        await source.stop()

    async def test_stop_cancels_task_and_is_idempotent(self):
        source = MassiveDataSource(api_key="k", price_cache=PriceCache(), poll_interval=60.0)
        await self._start(source, snapshot_body(), ["AAPL"])
        task = source._task
        assert task is not None and not task.done()
        await source.stop()
        await source.stop()
        assert source._task is None
        assert task.cancelled()

    async def test_poll_loop_repeats(self):
        cache = PriceCache()
        source = MassiveDataSource(api_key="k", price_cache=cache, poll_interval=0.01)
        prices = iter([100.0 + i for i in range(1000)])

        with patch("app.market.massive_client.RESTClient") as rest_cls:
            client = RESTClient(api_key="k", retries=0)
            client.client = FakeHttp(
                lambda url: FakeResponse(snapshot_body(snap("AAPL", trade=next(prices))))
            )
            rest_cls.return_value = client
            await source.start(["AAPL"])
            await asyncio.sleep(0.1)
            await source.stop()
        assert cache.get_price("AAPL") > 101.0

    async def test_eod_mode_add_ticker_triggers_prompt_poll(self, monkeypatch):
        """In end-of-day mode the loop sleeps an hour; an add must wake it."""
        monkeypatch.setattr(MassiveDataSource, "EOD_INTERVAL", 3600.0)

        def handler(url):
            if "/v2/snapshot/" in url:
                return NOT_AUTHORIZED
            return FakeResponse(
                {"status": "OK", "results": [{"T": "AAPL", "c": 180.0}, {"T": "MSFT", "c": 400.0}]}
            )

        cache = PriceCache()
        source = MassiveDataSource(api_key="k", price_cache=cache, poll_interval=0.01)
        with patch("app.market.massive_client.RESTClient") as rest_cls:
            client = RESTClient(api_key="k", retries=0)
            client.client = FakeHttp(handler)
            rest_cls.return_value = client
            await source.start(["AAPL"])
        assert source.status()["mode"] == "end_of_day"
        assert "MSFT" not in cache

        await source.add_ticker("MSFT")
        for _ in range(100):
            if "MSFT" in cache:
                break
            await asyncio.sleep(0.01)
        assert cache.get_price("MSFT") == 400.0
        await source.stop()

    async def test_unhealthy_when_first_poll_fails(self):
        """M10: a bad key must be visible, not silently 'connected' with no data."""
        source = MassiveDataSource(api_key="bad", price_cache=PriceCache(), poll_interval=60.0)
        with patch("app.market.massive_client.RESTClient") as rest_cls:
            client = RESTClient(api_key="k", retries=0)
            client.client = FakeHttp(
                lambda url: FakeResponse({"status": "ERROR", "error": "Unknown API Key"}, 401)
            )
            rest_cls.return_value = client
            await source.start(["AAPL"])
        status = source.status()
        assert status["running"] is True
        assert status["healthy"] is False
        assert "Unknown API Key" in status["last_error"]
        await source.stop()
