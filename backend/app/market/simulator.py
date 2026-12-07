"""GBM-based market simulator."""

from __future__ import annotations

import asyncio
import logging
import math
import time
import zlib
from typing import Any

import numpy as np

from .cache import PriceCache
from .interface import MarketDataSource
from .seed_prices import (
    CORRELATION_GROUPS,
    CROSS_GROUP_CORR,
    DEFAULT_PARAMS,
    INTRA_FINANCE_CORR,
    INTRA_TECH_CORR,
    SEED_PRICES,
    TICKER_PARAMS,
    TSLA_CORR,
    UNKNOWN_PRICE_MAX,
    UNKNOWN_PRICE_MIN,
)
from .tickers import is_valid_ticker, normalize_ticker, validate_ticker

logger = logging.getLogger(__name__)

# ticker -> sector name, built once (L2: no per-pair set lookups / rebuilds)
_SECTOR_OF: dict[str, str] = {
    ticker: group for group, members in CORRELATION_GROUPS.items() for ticker in members
}
_INTRA_SECTOR_CORR: dict[str, float] = {
    "tech": INTRA_TECH_CORR,
    "finance": INTRA_FINANCE_CORR,
}


def seed_price(ticker: str) -> float:
    """Starting price for a ticker.

    Known tickers use ``SEED_PRICES``. Any other symbol gets a price derived
    deterministically from its name (CRC32, not ``hash()``, which is salted per
    process), so the same symbol always starts at the same price across
    restarts and remove/re-add cycles. P&L therefore never jumps because a
    random seed was re-drawn.
    """
    ticker = normalize_ticker(ticker)
    if ticker in SEED_PRICES:
        return SEED_PRICES[ticker]
    span_cents = int(round((UNKNOWN_PRICE_MAX - UNKNOWN_PRICE_MIN) * 100))
    return round(UNKNOWN_PRICE_MIN + (zlib.crc32(ticker.encode()) % (span_cents + 1)) / 100, 2)


class GBMSimulator:
    """Geometric Brownian Motion simulator for correlated stock prices.

    Math:
        S(t+dt) = S(t) * exp((mu - sigma^2/2) * dt + sigma * sqrt(dt) * Z)

    Where:
        S(t)   = current price
        mu     = annualized drift (expected return)
        sigma  = annualized volatility
        dt     = time step as fraction of a trading year
        Z      = correlated standard normal random variable

    The tiny dt (~8.5e-8 for 500ms ticks over 252 trading days * 6.5h/day)
    produces sub-cent moves per tick that accumulate naturally over time.

    After the GBM step, each ticker independently has an ``event_probability``
    chance per tick of a 2-5% "event" shock (up or down) for visual drama.

    The simulator keeps full precision internally and returns unrounded
    prices; rounding for display happens once, in ``PriceCache``.
    """

    # 500ms expressed as a fraction of a trading year
    # 252 trading days * 6.5 hours/day * 3600 seconds/hour = 5,896,800 seconds
    TRADING_SECONDS_PER_YEAR = 252 * 6.5 * 3600  # 5,896,800
    DEFAULT_DT = 0.5 / TRADING_SECONDS_PER_YEAR  # ~8.48e-8

    def __init__(
        self,
        tickers: list[str],
        dt: float = DEFAULT_DT,
        event_probability: float = 0.001,
        rng: np.random.Generator | None = None,
    ) -> None:
        self._dt = dt
        self._event_prob = event_probability
        # One generator for everything (normals AND events) => reproducible runs
        self._rng = rng if rng is not None else np.random.default_rng()

        # Per-ticker state
        self._tickers: list[str] = []
        self._prices: dict[str, float] = {}
        self._params: dict[str, dict[str, float]] = {}

        # Cholesky factor of the correlation matrix (for correlated moves)
        self._cholesky: np.ndarray | None = None

        for ticker in tickers:
            self._add_ticker_internal(ticker)
        self._rebuild_cholesky()

    # --- Public API ---

    def step(self) -> dict[str, float]:
        """Advance all tickers by one time step. Returns {ticker: new_price}.

        This is the hot path — called every 500ms. Keep it fast.
        """
        n = len(self._tickers)
        if n == 0:
            return {}

        z_independent = self._rng.standard_normal(n)
        if self._cholesky is not None:
            z_correlated = self._cholesky @ z_independent
        else:
            z_correlated = z_independent

        sqrt_dt = math.sqrt(self._dt)
        events = self._rng.random(n) < self._event_prob

        result: dict[str, float] = {}
        for i, ticker in enumerate(self._tickers):
            params = self._params[ticker]
            mu = params["mu"]
            sigma = params["sigma"]

            drift = (mu - 0.5 * sigma**2) * self._dt
            diffusion = sigma * sqrt_dt * z_correlated[i]
            self._prices[ticker] *= math.exp(drift + diffusion)

            if events[i]:
                shock_magnitude = self._rng.uniform(0.02, 0.05)
                shock_sign = 1 if self._rng.random() < 0.5 else -1
                self._prices[ticker] *= 1 + shock_magnitude * shock_sign
                logger.debug(
                    "Random event on %s: %.1f%% %s",
                    ticker,
                    shock_magnitude * 100,
                    "up" if shock_sign > 0 else "down",
                )

            result[ticker] = self._prices[ticker]

        return result

    def add_ticker(self, ticker: str) -> None:
        """Add a ticker to the simulation. Rebuilds the correlation matrix."""
        ticker = normalize_ticker(ticker)
        if ticker in self._prices:
            return
        self._add_ticker_internal(ticker)
        self._rebuild_cholesky()

    def remove_ticker(self, ticker: str) -> None:
        """Remove a ticker from the simulation. Rebuilds the correlation matrix."""
        ticker = normalize_ticker(ticker)
        if ticker not in self._prices:
            return
        self._tickers.remove(ticker)
        del self._prices[ticker]
        del self._params[ticker]
        self._rebuild_cholesky()

    def get_price(self, ticker: str) -> float | None:
        """Current (unrounded) price for a ticker, or None if not tracked."""
        return self._prices.get(normalize_ticker(ticker))

    def get_tickers(self) -> list[str]:
        """Return the list of currently tracked tickers."""
        return list(self._tickers)

    # --- Internals ---

    def _add_ticker_internal(self, ticker: str) -> None:
        """Add a ticker without rebuilding Cholesky (for batch initialization)."""
        ticker = normalize_ticker(ticker)
        if ticker in self._prices:
            return
        self._tickers.append(ticker)
        self._prices[ticker] = seed_price(ticker)
        self._params[ticker] = dict(TICKER_PARAMS.get(ticker, DEFAULT_PARAMS))

    def _rebuild_cholesky(self) -> None:
        """Rebuild the Cholesky factor of the ticker correlation matrix.

        Called whenever tickers are added or removed. O(n^2) build plus O(n^3)
        factorization, negligible for n < 100.

        The matrix is assembled pairwise from sector rules, so it is not
        guaranteed positive definite for arbitrary groupings. If factorization
        fails, the matrix is repaired (eigenvalues clipped, unit diagonal
        restored); if that still fails, moves fall back to independent draws.
        This never raises, so adding a ticker can never break the watchlist API.
        """
        n = len(self._tickers)
        if n <= 1:
            self._cholesky = None
            return

        corr = np.eye(n)
        for i in range(n):
            for j in range(i + 1, n):
                rho = self._pairwise_correlation(self._tickers[i], self._tickers[j])
                corr[i, j] = rho
                corr[j, i] = rho

        self._cholesky = self._safe_cholesky(corr)

    @staticmethod
    def _safe_cholesky(corr: np.ndarray) -> np.ndarray | None:
        try:
            return np.linalg.cholesky(corr)
        except np.linalg.LinAlgError:
            logger.warning("Correlation matrix not positive definite; repairing it")
        try:
            eigvals, eigvecs = np.linalg.eigh(corr)
            repaired = eigvecs @ np.diag(np.clip(eigvals, 1e-6, None)) @ eigvecs.T
            d = np.sqrt(np.diag(repaired))
            repaired = repaired / np.outer(d, d)
            return np.linalg.cholesky(repaired)
        except np.linalg.LinAlgError:
            logger.error("Correlation repair failed; using independent moves")
            return None

    @staticmethod
    def _pairwise_correlation(t1: str, t2: str) -> float:
        """Determine correlation between two tickers based on sector grouping.

        Correlation structure:
          - Same tech sector:    0.6
          - Same finance sector: 0.5
          - TSLA with anything:  0.3 (it does its own thing)
          - Cross-sector:        0.3
          - Unknown tickers:     0.3
        """
        if t1 == "TSLA" or t2 == "TSLA":
            return TSLA_CORR
        s1 = _SECTOR_OF.get(t1)
        if s1 is not None and s1 == _SECTOR_OF.get(t2):
            return _INTRA_SECTOR_CORR.get(s1, CROSS_GROUP_CORR)
        return CROSS_GROUP_CORR


class SimulatorDataSource(MarketDataSource):
    """MarketDataSource backed by the GBM simulator.

    Runs a background asyncio task that calls GBMSimulator.step() every
    `update_interval` seconds and writes results to the PriceCache.

    Tickers added before ``start()`` are remembered and priced at start.
    After ``stop()`` nothing is written to the cache.
    """

    def __init__(
        self,
        price_cache: PriceCache,
        update_interval: float = 0.5,
        event_probability: float = 0.001,
        rng: np.random.Generator | None = None,
    ) -> None:
        self._cache = price_cache
        self._interval = update_interval
        self._sim = GBMSimulator(tickers=[], event_probability=event_probability, rng=rng)
        self._task: asyncio.Task | None = None
        self._running = False
        self._last_tick_at: float | None = None

    async def start(self, tickers: list[str]) -> None:
        if self._running:
            raise RuntimeError("SimulatorDataSource is already running")
        for ticker in tickers:
            if is_valid_ticker(ticker):
                self._sim.add_ticker(ticker)
            else:
                logger.warning("Simulator: skipping malformed ticker %r", ticker)
        self._running = True
        # Seed the cache with initial prices so SSE has data immediately
        for ticker in self._sim.get_tickers():
            self._seed_cache(ticker)
        self._task = asyncio.create_task(self._run_loop(), name="simulator-loop")
        logger.info("Simulator started with %d tickers", len(self._sim.get_tickers()))

    async def stop(self) -> None:
        self._running = False
        if self._task and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None
        logger.info("Simulator stopped")

    async def add_ticker(self, ticker: str) -> None:
        ticker = validate_ticker(ticker)
        if ticker in self._sim.get_tickers():
            return
        self._sim.add_ticker(ticker)
        if self._running:
            # Seed cache immediately so the ticker has a price right away
            self._seed_cache(ticker)
        logger.info("Simulator: added ticker %s", ticker)

    async def remove_ticker(self, ticker: str) -> None:
        ticker = normalize_ticker(ticker)
        self._sim.remove_ticker(ticker)
        self._cache.remove(ticker)
        logger.info("Simulator: removed ticker %s", ticker)

    def get_tickers(self) -> list[str]:
        return self._sim.get_tickers()

    def status(self) -> dict[str, Any]:
        running = self._running and self._task is not None and not self._task.done()
        return {
            "source": "simulator",
            "running": running,
            "healthy": running,
            "tickers": len(self._sim.get_tickers()),
            "last_update_at": self._last_tick_at,
        }

    def _seed_cache(self, ticker: str) -> None:
        price = self._sim.get_price(ticker)
        if price is not None:
            # First sighting: the seed price is also the session-open reference
            self._cache.update(ticker=ticker, price=price, reference_price=price)

    async def _run_loop(self) -> None:
        """Core loop: step the simulation, write to cache, sleep."""
        while self._running:
            try:
                prices = self._sim.step()
                now = time.time()
                for ticker, price in prices.items():
                    self._cache.update(ticker=ticker, price=price, timestamp=now)
                self._last_tick_at = now
            except Exception:
                logger.exception("Simulator step failed")
            await asyncio.sleep(self._interval)
