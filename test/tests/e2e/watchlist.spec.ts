/** PLAN §12 "Add and remove a ticker from the watchlist" (UI). */
import { expect, test } from '@playwright/test';
import { getWatchlist, removeFromWatchlistIfPresent } from '../support/api';
import { expectConnected, gotoApp, readMoney, tid } from '../support/ui';

const TICKER = 'DIS';

test.describe('watchlist', () => {
  test.beforeEach(async ({ request }) => {
    await removeFromWatchlistIfPresent(request, TICKER);
  });

  test.afterEach(async ({ request }) => {
    await removeFromWatchlistIfPresent(request, TICKER);
  });

  test('add a ticker: row appears with a streaming price and persists across reload', async ({ page, request }) => {
    await gotoApp(page);
    await expectConnected(page);
    await expect(tid(page, `watchlist-row-${TICKER}`)).toHaveCount(0);

    await tid(page, 'watchlist-add-input').fill(TICKER.toLowerCase()); // normalization: lower-case input
    await tid(page, 'watchlist-add-button').click();

    await expect(tid(page, `watchlist-row-${TICKER}`)).toBeVisible();
    await expect.poll(() => readMoney(tid(page, `watchlist-price-${TICKER}`)), { timeout: 15_000 }).toBeGreaterThan(0);

    const tickers = (await getWatchlist(request)).map((t) => t.ticker);
    expect(tickers).toContain(TICKER);
    expect(tickers[tickers.length - 1]).toBe(TICKER); // appended at the end

    await page.reload();
    await expect(tid(page, `watchlist-row-${TICKER}`)).toBeVisible();
  });

  test('remove a ticker: row disappears and backend no longer lists it', async ({ page, request }) => {
    const res = await request.post('/api/watchlist', { data: { ticker: TICKER } });
    expect(res.status()).toBe(201);

    await gotoApp(page);
    const row = tid(page, `watchlist-row-${TICKER}`);
    await expect(row).toBeVisible();

    await row.hover(); // remove buttons are often hover-revealed
    await tid(page, `watchlist-remove-${TICKER}`).click();

    await expect(row).toHaveCount(0);
    await expect.poll(async () => (await getWatchlist(request)).map((t) => t.ticker)).not.toContain(TICKER);

    await page.reload();
    await expect(tid(page, 'watchlist')).toBeVisible();
    await expect(tid(page, `watchlist-row-${TICKER}`)).toHaveCount(0);
  });

  test('adding a duplicate ticker does not create a second row', async ({ page }) => {
    await gotoApp(page);
    await expect(tid(page, 'watchlist-row-AAPL')).toBeVisible();
    await tid(page, 'watchlist-add-input').fill('AAPL');
    // The UI may reject the duplicate client-side (no request) or let the API answer 409.
    const post = page
      .waitForResponse((r) => r.url().endsWith('/api/watchlist') && r.request().method() === 'POST', { timeout: 5_000 })
      .catch(() => null);
    await tid(page, 'watchlist-add-button').click();
    const resp = await post;
    if (resp) expect(resp.status()).toBe(409);
    await expect(tid(page, 'watchlist-row-AAPL')).toHaveCount(1);
  });

  test('clicking a watchlist row selects it in the main chart', async ({ page }) => {
    await gotoApp(page);
    await tid(page, 'watchlist-row-MSFT').click();
    await expect(tid(page, 'selected-ticker')).toContainText('MSFT');
    await expect(tid(page, 'main-chart')).toBeVisible();
    await tid(page, 'watchlist-row-NVDA').click();
    await expect(tid(page, 'selected-ticker')).toContainText('NVDA');
  });
});
