/** PLAN §12 "SSE resilience: disconnect and verify reconnection". */
import { expect, test } from '@playwright/test';
import { DEFAULT_TICKERS } from '../support/api';
import { startChaosProxy } from '../support/proxy';
import { expectConnected, expectPricesToMove, gotoApp, tid } from '../support/ui';

const STREAM = '**/api/stream/prices';
const SAMPLE = DEFAULT_TICKERS.slice(0, 5);

test.describe('SSE resilience', () => {
  test('stream blocked at load -> not connected; unblocked -> connects and prices stream', async ({ page }) => {
    // route.abort() is a network error, so EventSource keeps retrying on its own.
    await page.route(STREAM, (route) => route.abort('connectionrefused'));
    await page.goto('/');
    await expect(tid(page, 'watchlist')).toBeVisible();
    await expect(tid(page, 'connection-status')).not.toHaveAttribute('data-status', 'connected', { timeout: 10_000 });
    // Still not connected a bit later (it must not claim "connected" without data).
    await expect(tid(page, 'connection-status')).toHaveAttribute('data-status', /reconnecting|disconnected/);

    await page.unroute(STREAM);
    await expectConnected(page, 30_000);
    await expectPricesToMove(page, SAMPLE);
  });

  test('network drop mid-session -> status leaves "connected"; network back -> reconnects and prices resume', async ({ page, baseURL }) => {
    // Load the app through an in-process proxy so the test can cut live TCP connections
    // (context.setOffline does not terminate an already-open EventSource in Chromium).
    const proxy = await startChaosProxy(baseURL!);
    try {
      await page.goto(proxy.url + '/');
      await expect(tid(page, 'watchlist')).toBeVisible();
      await expectConnected(page);
      await expectPricesToMove(page, SAMPLE);

      proxy.block(); // kill the live stream and refuse reconnects
      await expect(tid(page, 'connection-status')).toHaveAttribute('data-status', /reconnecting|disconnected/, {
        timeout: 15_000,
      });

      proxy.unblock();
      await expectConnected(page, 30_000);
      await expectPricesToMove(page, SAMPLE);
    } finally {
      await page.close();
      await proxy.close();
    }
  });

  test('server-side stream end (connection closed) -> client reconnects', async ({ page }) => {
    // Serve exactly one short-lived stream response that ends immediately; EventSource treats a
    // clean close of a 200 text/event-stream as a disconnect and reconnects (retry: 1000).
    let served = 0;
    await page.route(STREAM, async (route) => {
      if (served++ === 0) {
        await route.fulfill({
          status: 200,
          headers: { 'content-type': 'text/event-stream', 'cache-control': 'no-cache' },
          body: 'retry: 1000\n\n',
        });
      } else {
        await route.fallback();
      }
    });
    await gotoApp(page);
    await expect.poll(() => served, { message: 'EventSource should reconnect after the stream closes' }).toBeGreaterThanOrEqual(2);
    await expectConnected(page, 30_000);
    await expectPricesToMove(page, SAMPLE);
  });
});
