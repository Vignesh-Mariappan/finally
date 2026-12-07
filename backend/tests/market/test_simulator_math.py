"""Statistical and robustness tests for GBMSimulator (review H3, H4, M8, L1)."""

import math
import subprocess
import sys

import numpy as np
import pytest

from app.market.seed_prices import SEED_PRICES, TICKER_PARAMS
from app.market.simulator import GBMSimulator, seed_price

DEFAULT_WATCHLIST = ["AAPL", "GOOGL", "MSFT", "AMZN", "TSLA", "NVDA", "META", "JPM", "V", "NFLX"]


class TestNormalization:
    def test_case_variants_are_one_ticker(self):
        """H3: GBMSimulator(['aapl','AAPL']) used to track two tickers."""
        sim = GBMSimulator(["aapl", "AAPL", " AAPL "])
        assert sim.get_tickers() == ["AAPL"]
        assert sim.get_price("aapl") == SEED_PRICES["AAPL"]

    def test_add_remove_normalize(self):
        sim = GBMSimulator(["AAPL"])
        sim.add_ticker("tsla")
        assert sim.get_tickers() == ["AAPL", "TSLA"]
        sim.remove_ticker(" tsla ")
        assert sim.get_tickers() == ["AAPL"]


class TestDeterministicSeeds:
    def test_known_tickers_use_seed_table(self):
        for t, p in SEED_PRICES.items():
            assert seed_price(t) == p

    def test_unknown_ticker_stable_across_instances(self):
        """H4: same symbol, same start price, across instances and re-adds."""
        a = GBMSimulator(["ZZZZ"]).get_price("ZZZZ")
        b = GBMSimulator(["ZZZZ"]).get_price("ZZZZ")
        assert a == b == seed_price("ZZZZ")

        sim = GBMSimulator(["ZZZZ"])
        sim.step()
        sim.remove_ticker("ZZZZ")
        sim.add_ticker("ZZZZ")
        assert sim.get_price("ZZZZ") == a

    def test_unknown_ticker_stable_across_processes(self):
        """crc32, not hash(): Python salts str hashes per process."""
        code = "from app.market.simulator import seed_price; print(seed_price('PYPL'))"
        outs = {
            subprocess.run(
                [sys.executable, "-c", code], capture_output=True, text=True, check=True
            ).stdout.strip()
            for _ in range(2)
        }
        assert outs == {str(seed_price("PYPL"))}

    def test_unknown_prices_in_range_and_spread(self):
        prices = [seed_price(f"T{i}X") for i in range(500)]
        assert all(50.0 <= p <= 300.0 for p in prices)
        assert len(set(prices)) > 400  # not collapsed onto a few values


class TestReproducibility:
    def test_same_rng_seed_same_path(self):
        a = GBMSimulator(DEFAULT_WATCHLIST, event_probability=0.05, rng=np.random.default_rng(7))
        b = GBMSimulator(DEFAULT_WATCHLIST, event_probability=0.05, rng=np.random.default_rng(7))
        for _ in range(200):
            assert a.step() == b.step()


class TestStatistics:
    def test_volatility_matches_sigma(self):
        sim = GBMSimulator(["AAPL"], event_probability=0.0, rng=np.random.default_rng(1))
        prev = sim.get_price("AAPL")
        rets = []
        for _ in range(20_000):
            p = sim.step()["AAPL"]
            rets.append(math.log(p / prev))
            prev = p
        expected = TICKER_PARAMS["AAPL"]["sigma"] * math.sqrt(GBMSimulator.DEFAULT_DT)
        assert np.std(rets) == pytest.approx(expected, rel=0.03)

    def test_correlations_match_targets(self):
        tickers = ["AAPL", "GOOGL", "JPM", "V", "TSLA"]
        sim = GBMSimulator(tickers, event_probability=0.0, rng=np.random.default_rng(2))
        prev = {t: sim.get_price(t) for t in tickers}
        rets = {t: [] for t in tickers}
        for _ in range(20_000):
            new = sim.step()
            for t in tickers:
                rets[t].append(math.log(new[t] / prev[t]))
            prev = new
        corr = lambda a, b: np.corrcoef(rets[a], rets[b])[0, 1]  # noqa: E731
        assert corr("AAPL", "GOOGL") == pytest.approx(0.6, abs=0.03)
        assert corr("JPM", "V") == pytest.approx(0.5, abs=0.03)
        assert corr("AAPL", "JPM") == pytest.approx(0.3, abs=0.03)
        assert corr("TSLA", "AAPL") == pytest.approx(0.3, abs=0.03)

    def test_event_size_two_to_five_percent(self):
        sim = GBMSimulator(
            DEFAULT_WATCHLIST, dt=0.0, event_probability=1.0, rng=np.random.default_rng(3)
        )
        prev = {t: sim.get_price(t) for t in DEFAULT_WATCHLIST}
        ups = downs = 0
        for _ in range(200):
            new = sim.step()
            for t in DEFAULT_WATCHLIST:
                move = new[t] / prev[t] - 1
                assert 0.02 - 1e-12 <= abs(move) <= 0.05 + 1e-12
                ups += move > 0
                downs += move < 0
            prev = new
        assert ups > 500 and downs > 500  # both directions occur

    def test_no_events_when_probability_zero(self):
        sim = GBMSimulator(["AAPL"], dt=0.0, event_probability=0.0)
        for _ in range(100):
            assert sim.step()["AAPL"] == SEED_PRICES["AAPL"]


class TestCholeskyRobustness:
    def test_full_default_watchlist_factorizes(self):
        sim = GBMSimulator(DEFAULT_WATCHLIST)
        assert sim._cholesky.shape == (10, 10)

    def test_many_unknown_tickers(self):
        sim = GBMSimulator([f"X{i}" for i in range(60)] + DEFAULT_WATCHLIST)
        assert sim._cholesky.shape == (70, 70)
        assert len(sim.step()) == 70

    def test_removing_down_to_one_clears_factor(self):
        sim = GBMSimulator(["AAPL", "GOOGL", "MSFT"])
        sim.remove_ticker("GOOGL")
        assert sim._cholesky.shape == (2, 2)
        sim.remove_ticker("MSFT")
        assert sim._cholesky is None

    def test_non_positive_definite_matrix_is_repaired(self, monkeypatch):
        """M8: an invalid correlation set must not raise out of add_ticker."""
        # rho = -0.9 for every pair of 3 tickers is not positive semi-definite
        monkeypatch.setattr(GBMSimulator, "_pairwise_correlation", staticmethod(lambda a, b: -0.9))
        with pytest.raises(np.linalg.LinAlgError):
            np.linalg.cholesky(np.array([[1, -0.9, -0.9], [-0.9, 1, -0.9], [-0.9, -0.9, 1]]))
        sim = GBMSimulator(["A", "B"])
        sim.add_ticker("C")  # must not raise
        chol = sim._cholesky
        assert chol is not None
        assert np.allclose(np.diag(chol @ chol.T), 1.0)  # unit variances preserved
        assert all(p > 0 for p in sim.step().values())

    def test_total_repair_failure_falls_back_to_independent(self, monkeypatch):
        def always_fail(_):
            raise np.linalg.LinAlgError("nope")

        monkeypatch.setattr(np.linalg, "cholesky", always_fail)
        sim = GBMSimulator(["AAPL", "GOOGL"])
        assert sim._cholesky is None
        assert set(sim.step()) == {"AAPL", "GOOGL"}
