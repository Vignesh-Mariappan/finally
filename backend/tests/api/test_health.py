from fastapi.testclient import TestClient

from app.main import create_app


def test_health_shape(client, monkeypatch):
    monkeypatch.setenv("LLM_MOCK", "true")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["market"] == {"source": "fake", "running": True, "healthy": True}
    assert body["llm"] == {"mock": True, "configured": False}


def test_health_reports_llm_configured(client, monkeypatch):
    monkeypatch.setenv("OPENROUTER_API_KEY", "test-key")
    monkeypatch.setenv("LLM_MOCK", "FALSE")
    body = client.get("/api/health").json()
    assert body["llm"] == {"mock": False, "configured": True}


def test_health_reports_unhealthy_market(client, source):
    source.healthy = False
    assert client.get("/api/health").json()["market"]["healthy"] is False


def test_lifespan_starts_and_stops_source(app, source):
    with TestClient(app):
        assert source.running
        assert set(source.started_with) == {
            "AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX",
        }  # fmt: skip
    assert not source.running


def test_startup_records_snapshot(client):
    snaps = client.get("/api/portfolio/history").json()["snapshots"]
    assert len(snaps) == 1
    assert snaps[0]["total_value"] == 10000.0


def test_static_files_mounted_last(settings, tmp_path):
    static = tmp_path / "static"
    static.mkdir()
    (static / "index.html").write_text("<html>FinAlly</html>")
    settings = settings.__class__(**{**settings.__dict__, "static_dir": str(static)})
    from tests.conftest import FakeMarketSource

    app = create_app(settings, market_source_factory=FakeMarketSource)
    with TestClient(app) as c:
        assert "FinAlly" in c.get("/").text
        assert c.get("/api/health").status_code == 200


def test_missing_static_dir_still_serves_api(client):
    assert client.get("/").status_code == 404
    assert client.get("/api/health").status_code == 200


def test_restart_tracks_held_tickers_and_values_them(settings):
    from tests.conftest import FakeMarketSource

    first = create_app(settings, market_source_factory=FakeMarketSource)
    with TestClient(first) as c:
        first.state.ctx.price_cache.update("PYPL", 50.0)
        assert c.post(
            "/api/portfolio/trade", json={"ticker": "PYPL", "quantity": 10, "side": "buy"}
        ).status_code == 200

    second = create_app(settings, market_source_factory=FakeMarketSource)
    second.state.ctx.price_cache.update("PYPL", 55.0)  # priced before startup snapshot
    with TestClient(second) as c:
        assert "PYPL" in second.state.ctx.market_source.started_with
        snaps = c.get("/api/portfolio/history").json()["snapshots"]
        assert [s["total_value"] for s in snaps] == [10000.0, 10000.0, 10050.0]
