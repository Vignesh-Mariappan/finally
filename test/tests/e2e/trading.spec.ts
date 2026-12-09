/** PLAN §12 "Buy shares" and "Sell shares" through the trade bar. */
import { expect, test } from '@playwright/test';
import { flatten, getPortfolio, getPosition, trade, waitForWatchlistPrice } from '../support/api';
import { expectConnected, gotoApp, placeTrade, quantityToken, readMoney, tid } from '../support/ui';

const BUY_TICKER = 'MSFT';
const SELL_TICKER = 'META';
const ERR_TICKER = 'JPM';

test.describe('trading', () => {
  test.afterEach(async ({ request }) => {
    for (const t of [BUY_TICKER, SELL_TICKER, ERR_TICKER]) await flatten(request, t);
  });

  test('buy: cash decreases, position row and heatmap cell appear', async ({ page, request }) => {
    await flatten(request, BUY_TICKER);
    await waitForWatchlistPrice(request, BUY_TICKER);
    const startCash = (await getPortfolio(request)).cash_balance;

    await gotoApp(page);
    await expectConnected(page);
    await expect.poll(() => readMoney(tid(page, 'header-cash'))).toBeCloseTo(startCash, 2);
    await expect(tid(page, `position-row-${BUY_TICKER}`)).toHaveCount(0);

    const tradeResp = page.waitForResponse((r) => r.url().includes('/api/portfolio/trade'));
    await placeTrade(page, BUY_TICKER, 2, 'buy');
    const resp = await tradeResp;
    expect(resp.status(), await resp.text()).toBe(200);
    const { trade: executed } = await resp.json();
    expect(executed).toMatchObject({ ticker: BUY_TICKER, side: 'buy', quantity: 2 });

    const expectedCash = startCash - 2 * executed.price;
    await expect.poll(() => readMoney(tid(page, 'header-cash'))).toBeCloseTo(expectedCash, 1);

    const row = tid(page, `position-row-${BUY_TICKER}`);
    await expect(row).toBeVisible();
    await expect.poll(() => row.innerText()).toMatch(quantityToken(2)); // innerText keeps cell separators
    await expect(tid(page, `heatmap-cell-${BUY_TICKER}`)).toBeVisible();

    await expect(tid(page, 'trade-confirmation')).toBeVisible(); // success line after a manual fill
    await expect(tid(page, 'trade-confirmation')).toContainText(BUY_TICKER);

    const pos = await getPosition(request, BUY_TICKER);
    expect(pos?.quantity).toBe(2);
    expect(pos?.avg_cost).toBeCloseTo(executed.price, 6);
    await expect(tid(page, 'trade-error')).toHaveCount(0);
  });

  test('sell: cash increases, position shrinks then disappears', async ({ page, request }) => {
    await flatten(request, SELL_TICKER);
    await trade(request, SELL_TICKER, 'buy', 5);

    await gotoApp(page);
    await expectConnected(page);
    const row = tid(page, `position-row-${SELL_TICKER}`);
    await expect(row).toBeVisible();

    // Partial sell: 5 -> 2
    const cashBefore = (await getPortfolio(request)).cash_balance;
    await expect.poll(() => readMoney(tid(page, 'header-cash'))).toBeCloseTo(cashBefore, 2);
    let tradeResp = page.waitForResponse((r) => r.url().includes('/api/portfolio/trade'));
    await placeTrade(page, SELL_TICKER, 3, 'sell');
    let resp = await tradeResp;
    expect(resp.status(), await resp.text()).toBe(200);
    const first = (await resp.json()).trade;
    await expect.poll(() => readMoney(tid(page, 'header-cash'))).toBeCloseTo(cashBefore + 3 * first.price, 1);
    await expect(row).toBeVisible();
    await expect.poll(() => row.innerText()).toMatch(quantityToken(2)); // innerText keeps cell separators
    expect((await getPosition(request, SELL_TICKER))?.quantity).toBe(2);

    // Sell the rest: position disappears from table and heatmap
    const cashMid = (await getPortfolio(request)).cash_balance;
    tradeResp = page.waitForResponse((r) => r.url().includes('/api/portfolio/trade'));
    await placeTrade(page, SELL_TICKER, 2, 'sell');
    resp = await tradeResp;
    expect(resp.status(), await resp.text()).toBe(200);
    const second = (await resp.json()).trade;
    await expect.poll(() => readMoney(tid(page, 'header-cash'))).toBeCloseTo(cashMid + 2 * second.price, 1);
    await expect(row).toHaveCount(0);
    await expect(tid(page, `heatmap-cell-${SELL_TICKER}`)).toHaveCount(0);
    expect(await getPosition(request, SELL_TICKER)).toBeUndefined();
  });

  test('rejected trades show an error and leave cash unchanged', async ({ page, request }) => {
    await flatten(request, ERR_TICKER);
    await waitForWatchlistPrice(request, ERR_TICKER);
    const startCash = (await getPortfolio(request)).cash_balance;

    await gotoApp(page);
    // Sell shares we do not own
    await placeTrade(page, ERR_TICKER, 1, 'sell');
    await expect(tid(page, 'trade-error')).toBeVisible();
    await expect(tid(page, 'trade-error')).toContainText(/shares/i);

    // Buy far more than cash allows
    await placeTrade(page, ERR_TICKER, 1_000_000, 'buy');
    await expect(tid(page, 'trade-error')).toContainText(/cash/i);

    expect((await getPortfolio(request)).cash_balance).toBeCloseTo(startCash, 6);
    await expect.poll(() => readMoney(tid(page, 'header-cash'))).toBeCloseTo(startCash, 2);
    await expect(tid(page, `position-row-${ERR_TICKER}`)).toHaveCount(0);
  });
});
