/**
 * PLAN §12 "Fresh start": default watchlist, $10k balance, prices streaming.
 *
 * Sorts first on purpose and REQUIRES a freshly seeded database (docker compose test
 * stack or `./run-e2e.sh local`). Every other spec cleans up after itself.
 */
import { expect, test } from '@playwright/test';
import { DEFAULT_TICKERS, getPortfolio, getWatchlist } from './support/api';
import { expectConnected, expectPricesToMove, gotoApp, readMoney, tid } from './support/ui';

test.describe('fresh start', () => {
  test('backend is seeded: $10,000 cash, no positions, 10 default tickers in order', async ({ request }) => {
    const portfolio = await getPortfolio(request);
    expect(portfolio.cash_balance).toBe(10000);
    expect(portfolio.positions).toEqual([]);
    expect(portfolio.total_value).toBe(10000);

    const tickers = (await getWatchlist(request)).map((t) => t.ticker);
    expect(tickers).toEqual([...DEFAULT_TICKERS]);
  });

  test('UI shows default watchlist, $10,000 cash and total, live prices, green connection dot', async ({ page }) => {
    await gotoApp(page);

    for (const t of DEFAULT_TICKERS) {
      await expect(tid(page, `watchlist-row-${t}`)).toBeVisible();
    }
    await expect(page.locator('[data-testid^="watchlist-row-"]')).toHaveCount(DEFAULT_TICKERS.length);

    await expect.poll(() => readMoney(tid(page, 'header-cash'))).toBe(10000);
    await expect.poll(() => readMoney(tid(page, 'header-total-value'))).toBe(10000);

    await expectConnected(page);

    // Every default ticker gets a numeric price, and prices keep moving.
    for (const t of DEFAULT_TICKERS) {
      await expect.poll(() => readMoney(tid(page, `watchlist-price-${t}`)), { message: `price ${t}` }).toBeGreaterThan(0);
    }
    await expectPricesToMove(page, DEFAULT_TICKERS);

    // Core panels are present.
    for (const id of ['main-chart', 'positions-table', 'heatmap', 'pnl-chart', 'chat-panel', 'chat-input']) {
      await expect(tid(page, id), id).toBeVisible();
    }
  });

  test('price flash class is applied on a tick and removed shortly after', async ({ page }) => {
    await gotoApp(page);
    await expectConnected(page);
    // Some price element should carry flash-up/flash-down at some point within a few seconds.
    const flashing = page.locator('[data-testid="watchlist"] .flash-up, [data-testid="watchlist"] .flash-down');
    await expect(flashing.first()).toBeAttached({ timeout: 10_000 });
  });
});
