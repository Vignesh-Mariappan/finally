/**
 * PLAN §12 "AI chat (mocked)". Requires the backend to run with LLM_MOCK=true
 * (deterministic responses, TEAM_CONTRACT §6).
 */
import { expect, test } from '@playwright/test';
import { flatten, getPortfolio, getPosition, getWatchlist, removeFromWatchlistIfPresent } from '../support/api';
import { gotoApp, readMoney, sendChat, tid } from '../support/ui';

const BUY_TICKER = 'AAPL';
const FAIL_TICKER = 'NFLX';
const WATCH_TICKER = 'PYPL';

test.describe('AI chat (mock LLM)', () => {
  test.beforeAll(async ({ request }) => {
    const health = await (await request.get('/api/health')).json();
    test.skip(health?.llm?.mock !== true, 'backend is not running with LLM_MOCK=true');
  });

  test.afterEach(async ({ request }) => {
    await flatten(request, BUY_TICKER);
    await flatten(request, FAIL_TICKER);
    await removeFromWatchlistIfPresent(request, WATCH_TICKER);
  });

  test('"buy 1 AAPL" -> assistant reply, executed inline action, position appears', async ({ page, request }) => {
    await flatten(request, BUY_TICKER);
    const startCash = (await getPortfolio(request)).cash_balance;
    await gotoApp(page);
    await expect(tid(page, 'chat-panel')).toBeVisible();

    const { reply, actionsBefore } = await sendChat(page, 'buy 1 AAPL');
    await expect(page.locator('[data-testid="chat-message"][data-role="user"]').last()).toContainText('buy 1 AAPL');
    await expect(reply).toContainText('Mock: buying 1 AAPL.');

    const actions = tid(page, 'chat-action');
    await expect(actions).toHaveCount(actionsBefore + 1);
    const action = actions.nth(actionsBefore);
    await expect(action).toHaveAttribute('data-status', 'executed');
    await expect(action).toContainText('AAPL');

    await expect(tid(page, `position-row-${BUY_TICKER}`)).toBeVisible();
    await expect(tid(page, `heatmap-cell-${BUY_TICKER}`)).toBeVisible();
    expect((await getPosition(request, BUY_TICKER))?.quantity).toBe(1);
    await expect.poll(() => readMoney(tid(page, 'header-cash'))).toBeLessThan(startCash);
  });

  test('plain message -> deterministic mock reply with cash, no actions', async ({ page, request }) => {
    const cash = (await getPortfolio(request)).cash_balance;
    const cashText = cash.toLocaleString('en-US', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    await gotoApp(page);

    const { reply, actionsBefore } = await sendChat(page, 'How is my portfolio doing?');
    await expect(reply).toContainText("Mock: I'm FinAlly, your AI trading assistant.");
    await expect(reply).toContainText(`$${cashText}`);
    await expect(tid(page, 'chat-action')).toHaveCount(actionsBefore);
  });

  test('failed trade is shown inline as failed and changes nothing', async ({ page, request }) => {
    await flatten(request, FAIL_TICKER);
    const startCash = (await getPortfolio(request)).cash_balance;
    await gotoApp(page);

    const { reply, actionsBefore } = await sendChat(page, `sell 5 ${FAIL_TICKER}`);
    await expect(reply).toContainText(`Mock: selling 5 ${FAIL_TICKER}.`);
    const action = tid(page, 'chat-action').nth(actionsBefore);
    await expect(action).toHaveAttribute('data-status', 'failed');
    await expect(action).toContainText(FAIL_TICKER);

    expect(await getPosition(request, FAIL_TICKER)).toBeUndefined();
    expect((await getPortfolio(request)).cash_balance).toBeCloseTo(startCash, 6);
  });

  test('watchlist add/remove via chat updates the watchlist panel', async ({ page, request }) => {
    await removeFromWatchlistIfPresent(request, WATCH_TICKER);
    await gotoApp(page);

    let { reply, actionsBefore } = await sendChat(page, `add ${WATCH_TICKER}`);
    await expect(reply).toContainText(`Mock: adding ${WATCH_TICKER} to your watchlist.`);
    await expect(tid(page, 'chat-action').nth(actionsBefore)).toHaveAttribute('data-status', 'executed');
    await expect(tid(page, `watchlist-row-${WATCH_TICKER}`)).toBeVisible();
    expect((await getWatchlist(request)).map((t) => t.ticker)).toContain(WATCH_TICKER);

    ({ reply, actionsBefore } = await sendChat(page, `remove ${WATCH_TICKER}`));
    await expect(reply).toContainText(`Mock: removing ${WATCH_TICKER} from your watchlist.`);
    await expect(tid(page, 'chat-action').nth(actionsBefore)).toHaveAttribute('data-status', 'executed');
    await expect(tid(page, `watchlist-row-${WATCH_TICKER}`)).toHaveCount(0);
  });

  test('loading indicator shows while waiting for the assistant', async ({ page }) => {
    await gotoApp(page);
    // Hold the chat request briefly so the loading state is observable.
    let release!: () => void;
    const gate = new Promise<void>((r) => (release = r));
    await page.route('**/api/chat', async (route) => {
      if (route.request().method() !== 'POST') return route.continue();
      await gate;
      await route.continue();
    });
    await tid(page, 'chat-input').fill('hello');
    await tid(page, 'chat-send-button').click();
    await expect(tid(page, 'chat-loading')).toBeVisible();
    release();
    await expect(tid(page, 'chat-loading')).toBeHidden({ timeout: 15_000 });
  });

  test('conversation is restored from history after reload', async ({ page }) => {
    await gotoApp(page);
    const marker = `history check ${Date.now()}`;
    const { reply } = await sendChat(page, marker);
    await expect(reply).toContainText('Mock:');
    await page.reload();
    await expect(page.locator('[data-testid="chat-message"][data-role="user"]').filter({ hasText: marker })).toHaveCount(1);
  });
});
