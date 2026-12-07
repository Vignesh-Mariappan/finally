# Market Simulator

Approach and code structure for simulating stock prices when `MASSIVE_API_KEY` is not set. Companion docs: `MARKET_INTERFACE.md` and `MASSIVE_API.md`.

*Written 2026-12-03 against `backend/app/market/`. Replaces `archive/MARKET_SIMULATOR.md`. Measurements were taken by running the current `GBMSimulator`. "Built" and "Proposed" mean the same as in `MARKET_INTERFACE.md`.*

---

## 1. Goals

- Prices that look and move like a live market, with no network or API key.
- Related stocks move together, and volatile stocks move more.
- Occasional sudden moves for visual interest.
- Cheap enough to run every 500 ms inside the web process.

Not goals: trading hours, order book, volume, dividends, splits, or statistical accuracy good enough to backtest on.

---

## 2. Model

### Geometric Brownian motion

Each tick, each price moves by a small random percentage:

```
S(t+dt) = S(t) * exp((mu - sigma²/2) * dt + sigma * sqrt(dt) * Z)
```

| Symbol | Meaning | Example |
|---|---|---|
| `mu` | Annual drift | 0.05 |
| `sigma` | Annual volatility | 0.22 (AAPL), 0.50 (TSLA) |
| `dt` | Tick length in trading years | 0.5 s / (252 × 6.5 × 3600 s) = 8.48e-8 |
| `Z` | Standard normal draw, correlated across tickers | |

The move is multiplicative, so a price can never go negative. Drift is negligible at this time scale; volatility is what you see.

The simulated market never closes. Every real second counts as a second of trading time, so 6.5 hours of running equals one trading day of volatility.

### Correlation

Independent draws are mixed with the Cholesky factor `L` of a correlation matrix: `Z = L @ z_independent`.

| Pair | Correlation |
|---|---|
| Both tech (AAPL, GOOGL, MSFT, AMZN, META, NVDA, NFLX) | 0.6 |
| Both finance (JPM, V) | 0.5 |
| TSLA with anything | 0.3 |
| Everything else, including unknown tickers | 0.3 |

TSLA is in neither group. (The comment in `_pairwise_correlation` saying it is in the tech set is wrong.)

The matrix must be positive definite or `np.linalg.cholesky` raises. For the default watchlist the smallest eigenvalue is 0.4, so there is plenty of margin. Check this again if you add groups or use a negative correlation.

`L` is rebuilt when a ticker is added or removed.

### Random events

After the GBM step, each ticker has an `event_probability` chance per tick of jumping 2–5%, up or down with equal chance. Events are independent across tickers.

---

## 3. What it actually produces

10 default tickers, 500 ms ticks. Columns 2 and 3 are calculated from the parameters.

| Ticker | Typical move per tick | GBM-only volatility per 6.5 h |
|---|---|---|
| V | 1.4 cents | 1.07% |
| JPM | 1.0 cents | 1.13% |
| AAPL | 1.2 cents | 1.39% |
| MSFT | 2.5 cents | 1.26% |
| TSLA | 3.6 cents | 3.15% |
| NFLX | 6.1 cents | 2.20% |
| NVDA | 9.3 cents | 2.52% |

- **About 20% of ticks are flat** after rounding to cents, so roughly 80% of tickers flash on each tick. The old claim of "sub-cent moves" was wrong.
- Measured correlations match the targets: AAPL–MSFT 0.60, JPM–V 0.51, TSLA–NVDA 0.31, AAPL–JPM 0.29 (20,000 ticks).
- Cost: 6 µs per step for 10 tickers and 28 µs for 50. Rebuilding `L` takes 0.05 ms and 0.3 ms. Both are negligible. (Measured on an Apple Silicon laptop, Python 3.9.)

### Random events dominate the result

At the built default of 0.001, each ticker gets about 47 jumps per 6.5 hours. The measured volatility over 6.5 hours is then **21–31% for every ticker**, compared with 1–3% from GBM alone. Over a long run:

- JPM is about as volatile as TSLA, so the per-ticker `sigma` values hardly matter.
- Correlation almost disappears, because jumps are independent.
- A container left running overnight shows very large P&L moves.

Short demos hide this. The effect of each setting, for jumps alone:

| `event_probability` | Average time between events (10 tickers) | Volatility, 30 min | Volatility, 6.5 h |
|---|---|---|---|
| 0.001 (built) | 50 s | 6.8% | 24.7% |
| 0.0005 | 100 s | 4.8% | 17.5% |
| **0.0002 (proposed)** | **4 min** | **3.1%** | **11.0%** |
| 0.0001 | 8 min | 2.2% | 7.8% |
| 0.00005 | 17 min | 1.5% | 5.5% |

**Proposed:** use 0.0002. An event still happens every few minutes, as PLAN §6 asks ("occasional"), and the app behaves better when left on. It is a change to a default value in two constructors. Keep 0.001 if constant action in a short demo matters more. Events that decay back over a minute would be more realistic, but add state for little visible gain.

---

## 4. Code structure (Built)

```
app/market/
├── seed_prices.py    data: SEED_PRICES, TICKER_PARAMS, DEFAULT_PARAMS, groups, correlations
└── simulator.py
    ├── GBMSimulator          the model: synchronous, no I/O, no cache, no asyncio
    └── SimulatorDataSource   the MarketDataSource: a task that steps the model and fills the cache
```

Keeping the model free of async and I/O lets tests step it thousands of times directly.

### `GBMSimulator`

| Member | Purpose |
|---|---|
| `__init__(tickers, dt=DEFAULT_DT, event_probability=0.001)` | Adds all tickers, then builds `L` once |
| `step() -> dict[str, float]` | Moves every ticker one tick; returns prices rounded to cents |
| `add_ticker(t)`, `remove_ticker(t)` | Update state and rebuild `L` |
| `get_price(t)`, `get_tickers()` | Read state |
| `_rebuild_cholesky()` | `None` for 0 or 1 tickers |
| `_pairwise_correlation(t1, t2)` | The table in section 2 |

Prices are held at full precision. **Only the returned values are rounded**, so rounding errors do not build up and small moves are not lost.

```python
def step(self) -> dict[str, float]:
    n = len(self._tickers)
    if n == 0:
        return {}

    z = np.random.standard_normal(n)
    if self._cholesky is not None:
        z = self._cholesky @ z

    result: dict[str, float] = {}
    for i, ticker in enumerate(self._tickers):
        mu, sigma = self._params[ticker]["mu"], self._params[ticker]["sigma"]
        drift = (mu - 0.5 * sigma**2) * self._dt
        diffusion = sigma * math.sqrt(self._dt) * z[i]
        self._prices[ticker] *= math.exp(drift + diffusion)

        if random.random() < self._event_prob:
            self._prices[ticker] *= 1 + random.uniform(0.02, 0.05) * random.choice([-1, 1])

        result[ticker] = round(self._prices[ticker], 2)
    return result
```

### `SimulatorDataSource`

| Method | Behavior |
|---|---|
| `start(tickers)` | Creates the model, writes seed prices to the cache, starts the loop |
| `_run_loop()` | Step, write to cache, sleep 0.5 s. Logs exceptions and continues. |
| `add_ticker(t)` | Adds to the model and writes a price immediately |
| `remove_ticker(t)` | Removes from the model and the cache |
| `stop()` | Cancels the task; safe to repeat |

`step()` and the cache writes contain no `await`, so adds and removes cannot interleave with a tick. No lock is needed around the model.

### Seed data

| Ticker | Price | `sigma` | `mu` | | Ticker | Price | `sigma` | `mu` |
|---|---|---|---|---|---|---|---|---|
| AAPL | 190 | 0.22 | 0.05 | | NVDA | 800 | 0.40 | 0.08 |
| GOOGL | 175 | 0.25 | 0.05 | | META | 500 | 0.30 | 0.05 |
| MSFT | 420 | 0.20 | 0.05 | | JPM | 195 | 0.18 | 0.04 |
| AMZN | 185 | 0.28 | 0.05 | | V | 280 | 0.17 | 0.04 |
| TSLA | 250 | 0.50 | 0.03 | | NFLX | 600 | 0.35 | 0.05 |

Any other ticker uses `sigma` 0.25, `mu` 0.05, and a random price from $50 to $300. These are fixed illustrative prices and do not match today's market. NVDA and NFLX, for example, are pre-split values.

---

## 5. Proposed improvements

> **Status 2026-12-07:** 5.1, 5.2 and 5.4 are built (`normalize_ticker`, `seed_price()` via CRC32, and the `rng=` parameter). 5.3 is **not** adopted: `event_probability` stays at 0.001 for the demo, and it can be changed per instance. The section 6 test plan is in `tests/market/test_simulator_math.py`.

In order of value:

### 5.1 Normalize tickers (a bug)

`add_ticker("aapl")` creates a second ticker beside `AAPL`, at a random price (confirmed). Use the shared `normalize_ticker()` in `start`, `add_ticker` and `remove_ticker`.

### 5.2 Stable prices for unknown tickers (PLAN §13.2 item 5)

Unknown tickers get a new random price on every restart, and also when removed and added again. In one run, `ZZZZ` went from $245.44 to $168.06 on re-adding it. A held position would show a false gain or loss. Deriving the price from the symbol fixes this without a list or a database:

```python
import zlib


def seed_price(ticker: str) -> float:
    if ticker in SEED_PRICES:
        return SEED_PRICES[ticker]
    return round(50 + zlib.crc32(ticker.encode()) % 25001 / 100, 2)  # 50.00–300.00
```

Use `crc32`, not `hash()`, because Python randomizes string hashes per process. This gives every ticker the same restart behavior: it returns to its seed price. It does **not** preserve simulated prices across restarts, for any ticker, so positions are still revalued then. Fixing that needs last prices stored in the database (option (c) in PLAN). It also does not decide which symbols are allowed.

### 5.3 Lower event probability

See section 3.

### 5.4 Injectable random generator

The model uses two global generators (`np.random` and `random`), so a run cannot be reproduced in isolation. Accept one optional generator and use it for everything, including events:

```python
def __init__(self, tickers, dt=DEFAULT_DT, event_probability=0.0002, rng=None):
    self._rng = rng or np.random.default_rng()

# in step():
z = self._rng.standard_normal(n)
...
if self._rng.random() < self._event_prob:
    shock = self._rng.uniform(0.02, 0.05) * self._rng.choice([-1, 1])
```

---

## 6. Testing

Test `GBMSimulator` directly, without asyncio:

| Property | Check |
|---|---|
| Positive prices | After 10,000 steps, all prices > 0 |
| Volatility | With events off, the standard deviation of log returns is close to `sigma * sqrt(dt)` |
| Correlation | With events off, 20,000 steps give pair correlations within 0.03 of target |
| Event size | With `event_probability=1.0` and `dt=0`, every move is 2–5% |
| Full default watchlist | All 10 tickers build `L` without error |
| Add and remove | `L` has the right shape; removing down to one ticker sets it to `None` |
| Normalization (5.1) | `aapl` and ` AAPL ` are one ticker |
| Stable seeds (5.2) | The same symbol gives the same price in two instances |
| Reproducible (5.4) | The same `rng` seed gives the same path |

With `dt=0` the GBM factor is exactly 1, which isolates the event. Compare unrounded prices, since rounding to cents can push a cheap stock just outside 2–5%.

For `SimulatorDataSource`: the cache is filled when `start()` returns, prices change over time, a ticker added while running has a price immediately, and nothing is written after `stop()`.
