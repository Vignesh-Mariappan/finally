"""Tests for the SSE streaming endpoint (stream.py)."""

import asyncio
import json

import pytest
from fastapi import FastAPI

from app.market.cache import PriceCache
from app.market.stream import _generate_events, create_stream_router


class FakeRequest:
    """Minimal stand-in for starlette's Request: disconnects after N checks."""

    def __init__(self, disconnect_after: int = 10_000) -> None:
        self.checks = 0
        self.disconnect_after = disconnect_after
        self.client = None

    async def is_disconnected(self) -> bool:
        self.checks += 1
        return self.checks > self.disconnect_after


def parse_data(event: str) -> dict:
    assert event.startswith("data: ") and event.endswith("\n\n")
    return json.loads(event[len("data: ") : -2])


async def take(gen, n: int) -> list[str]:
    out = []
    async for item in gen:
        out.append(item)
        if len(out) == n:
            break
    return out


class TestRouterFactory:
    def test_each_call_builds_a_fresh_router(self):
        """H1: calling the factory twice must not duplicate routes."""
        r1 = create_stream_router(PriceCache())
        r2 = create_stream_router(PriceCache())
        assert r1 is not r2
        assert [r.path for r in r1.routes] == ["/api/stream/prices"]
        assert [r.path for r in r2.routes] == ["/api/stream/prices"]

    def test_second_app_streams_its_own_cache(self):
        """H1: the second router must be bound to the second cache."""
        c1, c2 = PriceCache(), PriceCache()
        c1.update("AAPL", 100.0)
        c2.update("MSFT", 200.0)
        create_stream_router(c1)
        r2 = create_stream_router(c2)
        endpoint = r2.routes[0].endpoint
        cache_cell = [
            c.cell_contents for c in endpoint.__closure__ if isinstance(c.cell_contents, PriceCache)
        ]
        assert cache_cell == [c2]


@pytest.mark.asyncio
class TestGenerateEvents:
    async def test_retry_preamble_first(self):
        gen = _generate_events(PriceCache(), FakeRequest(), interval=0.001)
        assert await gen.__anext__() == "retry: 1000\n\n"
        await gen.aclose()

    async def test_payload_shape(self):
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        cache.update("AAPL", 190.5)
        cache.update("GOOGL", 175.0)
        gen = _generate_events(cache, FakeRequest(), interval=0.001)
        _, event = await take(gen, 2)
        await gen.aclose()

        data = parse_data(event)
        assert set(data) == {"AAPL", "GOOGL"}
        aapl = data["AAPL"]
        assert aapl == {
            "ticker": "AAPL",
            "price": 190.5,
            "previous_price": 190.0,
            "timestamp": aapl["timestamp"],
            "change": 0.5,
            "change_percent": round(0.5 / 190 * 100, 4),
            "direction": "up",
            "reference_price": 190.0,
            "day_change": 0.5,
            "day_change_percent": round(0.5 / 190 * 100, 4),
        }
        assert isinstance(aapl["timestamp"], float)

    async def test_only_sends_on_version_change(self):
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        gen = _generate_events(cache, FakeRequest(), interval=0.001, heartbeat=3600)
        events = await take(gen, 2)
        assert events[1].startswith("data: ")

        # Nothing changes: the next item must not arrive
        nxt = asyncio.ensure_future(gen.__anext__())
        await asyncio.sleep(0.05)
        assert not nxt.done()

        cache.update("AAPL", 191.0)
        event = await asyncio.wait_for(nxt, 1)
        assert parse_data(event)["AAPL"]["price"] == 191.0
        await gen.aclose()

    async def test_removal_is_streamed(self):
        """A removal alone (no other price change) must reach clients."""
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        cache.update("GOOGL", 175.0)
        gen = _generate_events(cache, FakeRequest(), interval=0.001, heartbeat=3600)
        await take(gen, 2)
        cache.remove("GOOGL")
        event = await asyncio.wait_for(gen.__anext__(), 1)
        assert set(parse_data(event)) == {"AAPL"}

        cache.remove("AAPL")
        event = await asyncio.wait_for(gen.__anext__(), 1)
        assert parse_data(event) == {}
        await gen.aclose()

    async def test_heartbeat_when_idle(self):
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        gen = _generate_events(cache, FakeRequest(), interval=0.001, heartbeat=0.02)
        events = await take(gen, 3)
        assert events[2] == ": ping\n\n"
        await gen.aclose()

    async def test_stops_on_disconnect(self):
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        request = FakeRequest(disconnect_after=3)
        events = [e async for e in _generate_events(cache, request, interval=0.001)]
        assert events[0] == "retry: 1000\n\n"
        assert len(events) == 2  # preamble + one data event, then disconnect
        assert request.checks == 4

    async def test_cancellation_propagates(self):
        cache = PriceCache()
        cache.update("AAPL", 190.0)

        async def consume():
            async for _ in _generate_events(cache, FakeRequest(), interval=0.01):
                pass

        task = asyncio.create_task(consume())
        await asyncio.sleep(0.05)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task


@pytest.mark.asyncio
class TestEndpointOverAsgi:
    """Drive the real FastAPI app at the ASGI level.

    httpx's ASGITransport buffers the whole body, which never ends for SSE, so
    we play the server ourselves: collect the first events, then send
    ``http.disconnect`` and check the endpoint shuts down cleanly.
    """

    async def test_headers_events_and_clean_disconnect(self):
        cache = PriceCache()
        cache.update("AAPL", 190.0)
        app = FastAPI()
        app.include_router(create_stream_router(cache, interval=0.01))

        messages: list[dict] = []
        got_two_events = asyncio.Event()

        async def receive():
            await got_two_events.wait()
            return {"type": "http.disconnect"}

        async def send(message):
            messages.append(message)
            body = b"".join(
                m.get("body", b"") for m in messages if m["type"] == "http.response.body"
            )
            if body.count(b"\n\n") >= 2:
                got_two_events.set()

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": "GET",
            "scheme": "http",
            "path": "/api/stream/prices",
            "raw_path": b"/api/stream/prices",
            "query_string": b"",
            "root_path": "",
            "headers": [(b"host", b"test")],
            "client": ("127.0.0.1", 1234),
            "server": ("test", 80),
        }
        await asyncio.wait_for(app(scope, receive, send), timeout=5)

        start = messages[0]
        assert start["type"] == "http.response.start"
        assert start["status"] == 200
        headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
        assert headers["content-type"].startswith("text/event-stream")
        assert headers["cache-control"] == "no-cache"
        assert "connection" not in headers  # hop-by-hop header removed (L4)

        body = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
        blocks = body.decode().split("\n\n")
        assert blocks[0] == "retry: 1000"
        assert json.loads(blocks[1][len("data: ") :])["AAPL"]["price"] == 190.0
