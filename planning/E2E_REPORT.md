# FinAlly — E2E Test Report

Owner: `integration-tester`. Suite: `test/` (Playwright 1.65.2, Chromium only). Details: `test/README.md`.

_Last updated: 2026-12-08, phase 2 complete. All 41 specs pass locally and in Docker. No open app bugs._

## How to run

```bash
./test/run-e2e.sh docker      # rebuilds the root Dockerfile image (LLM_MOCK=true, throwaway DB) + Playwright container
./test/run-e2e.sh local       # uvicorn on a fresh temp DB (E2E_PORT, default 8000) + host Playwright; needs frontend/out
BASE_URL=http://localhost:8000 npx --prefix test playwright test   # against a running app (LLM_MOCK=true, fresh DB)
```
Extra arguments go to Playwright, e.g. `./test/run-e2e.sh local tests/e2e/chat.spec.ts --headed`.
Reports: `test/playwright-report/`. Traces, screenshots and videos for failures: `test/test-results/`.

## Scenarios (PLAN §12) and results

| # | Scenario | Spec (tests) | Local | Docker |
|---|---|---|---|---|
| 1 | Fresh start: 10 default tickers in order, $10,000 cash and total, prices stream, green dot, flash class | `tests/00-fresh-start.spec.ts` (3) | pass | pass |
| 2 | Watchlist: add (lower-case input normalized) / remove / persists over reload / duplicate / row click selects chart | `tests/e2e/watchlist.spec.ts` (4) | pass | pass |
| 3 | Buy: cash down by qty × fill price, position row + heatmap cell, `trade-confirmation` | `tests/e2e/trading.spec.ts` | pass | pass |
| 4 | Sell: partial (5 → 2) then full (row and cell gone); rejected sell/buy show `trade-error`, cash unchanged | `tests/e2e/trading.spec.ts` (3 total) | pass | pass |
| 5 | Heatmap: cell per position, area follows weight, colour follows P&L sign. P&L chart canvas draws data; header total = cash + positions | `tests/e2e/portfolio-viz.spec.ts` (3) | pass | pass |
| 6 | Mock chat: `buy 1 AAPL` → reply + executed `chat-action` + position; plain message → mock reply with cash; failed trade shown as failed; watchlist add/remove via chat; `chat-loading`; history restored on reload | `tests/e2e/chat.spec.ts` (6) | pass | pass |
| 7 | SSE resilience: stream blocked at load then unblocked; live TCP drop mid-session then restored (in-test proxy); server closes stream → client reconnects | `tests/e2e/sse-resilience.spec.ts` (3) | pass | pass |
| — | REST/SSE contract §5: shapes, 400/404/409/422, trading a non-watchlist ticker, watchlist cap of 50, chat mock + history, SSE frames, static `/` | `tests/api/contract.spec.ts` (19) | pass | pass |

**Last runs** (final frontend build: dot is green whenever the EventSource is open and the market is healthy; the main chart always fits the whole session)
- Local (`./test/run-e2e.sh local`, fresh DB): **41 passed** (24 s), exit 0. Earlier stability check: `tests/e2e` + `tests/api` with `--repeat-each=3` → **114/114 passed**, no flakes.
- Docker (`./test/run-e2e.sh docker`, image rebuilt with the final frontend): **41 passed** (34 s), exit 0. This includes the `trade-confirmation` check.

## Issues

| # | Owner | Issue | Status |
|---|---|---|---|
| 1 | backend-engineer | A buy of a well-formed ticker that was neither watched nor held returned 409 "try again in a moment" on every call, because nothing started tracking it. Chat `buy 5 IBM` failed the same way. | **Fixed**: `execute_trade` now tracks the ticker on demand. The E2E spec now checks that the buy succeeds, the ticker is not auto-added to the watchlist, and a rejected trade leaves no position. |

Test bugs found and fixed:
- `http://app:8000` gave `ERR_SSL_PROTOCOL_ERROR` in the Playwright container, because `.app` is an HSTS-preloaded TLD. The browser now uses the network alias `finally-app`.
- `context.setOffline()` does not close an EventSource that is already open in Chromium. The mid-session drop now goes through an in-process TCP proxy (`tests/support/proxy.ts`) that cuts sockets and refuses reconnects.
- Position-row quantity checks used `textContent`, which has no separators between cells. They now use `innerText`.
- API "insufficient shares" case: the price check runs before the share check (§4), so the case now uses a tracked ticker.
- `run-e2e.sh local` exited 143 (the trap overwrote the exit status). It now keeps Playwright's exit status.

## Not covered by E2E (covered by unit tests or out of scope)
- Chat 503 without an API key (E2E always runs with `LLM_MOCK=true`). The frontend renders it as `chat-message[data-role=system]`.
- Massive (real market data) mode, and the red dot when `/api/health` reports `healthy: false`.
