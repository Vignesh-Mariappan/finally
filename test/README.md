# FinAlly E2E tests (Playwright)

Browser E2E scenarios (PLAN §12) and REST/SSE contract checks (TEAM_CONTRACT §5) for the
single-container FinAlly app. Chromium only. Status and open issues: `planning/E2E_REPORT.md`.

## Run

```bash
# 1. Full stack in Docker (production image + Playwright container), fresh DB every run
./test/run-e2e.sh docker
#    = docker compose -f test/docker-compose.test.yml up --build --abort-on-container-exit --exit-code-from playwright
#      docker compose -f test/docker-compose.test.yml down -v

# 2. Local backend on a fresh temp DB (needs `frontend/out` built and uv installed)
./test/run-e2e.sh local
#    E2E_PORT=8010 ./test/run-e2e.sh local e2e/chat.spec.ts   # extra args go to Playwright

# 3. Against an app you already started (must be LLM_MOCK=true and a fresh DB for 00-fresh-start)
cd test && npm ci && npx playwright install chromium
BASE_URL=http://localhost:8000 npx playwright test
```

Reports: `test/playwright-report/index.html` (`npm run report`), traces/screenshots/videos for
failures in `test/test-results/` (open a trace with `npx playwright show-trace <zip>`).

## Layout

| File | Covers |
|---|---|
| `tests/00-fresh-start.spec.ts` | Seeded state: 10 default tickers in order, $10,000 cash/total, prices streaming, green dot, flash classes. **Sorts first; needs a fresh DB.** |
| `tests/e2e/watchlist.spec.ts` | Add (lower-case input normalized) / remove ticker, persistence over reload, duplicate add, row click selects chart |
| `tests/e2e/trading.spec.ts` | Buy (cash down, position row + heatmap cell), sell (partial then full), rejected trades show `trade-error` |
| `tests/e2e/portfolio-viz.spec.ts` | Heatmap cell per position, area ~ weight, colour follows P&L sign; P&L chart canvas draws data; header total = cash + positions |
| `tests/e2e/chat.spec.ts` | Mock LLM: `buy 1 AAPL` (reply + executed action + position), plain message, failed trade, watchlist add/remove, loading indicator, history restore |
| `tests/e2e/sse-resilience.spec.ts` | Stream blocked at load then unblocked; live TCP drop mid-session (in-test proxy, `support/proxy.ts`) then restored; server closes stream → client reconnects |
| `tests/api/contract.spec.ts` | `/api/health`, portfolio + trade + history, watchlist CRUD + cap of 50, chat + history, SSE frame format; 400/404/409/422 errors |
| `tests/support/*.ts` | REST helpers (`trade`, `flatten`, …) and UI helpers (`parseMoney`, `sendChat`, colour sampling) |

## Design rules

- One worker, serial: the app has one user and one DB.
- Independence: each spec uses its own tickers, arranges state through the API (`flatten`,
  `removeFromWatchlistIfPresent`) and cleans up in `afterEach`. Assertions are relative to
  values read at the start of the test, except `00-fresh-start`.
- No fixed sleeps: `expect.poll`, `toPass` and web-first assertions only.
- Selectors are the `data-testid` hooks from TEAM_CONTRACT §7 only.
- The Playwright Docker image tag must match `@playwright/test` in `package.json` (currently 1.65.2).
- In compose the browser uses `http://finally-app:8000` (a network alias), not `http://app:8000`: `.app` is an
  HSTS-preloaded TLD, so Chromium would force HTTPS.
