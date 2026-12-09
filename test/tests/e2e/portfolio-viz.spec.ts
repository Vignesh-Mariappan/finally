/** PLAN §12 "Portfolio visualization": heatmap colours by P&L, P&L chart has data. */
import { expect, test } from '@playwright/test';
import { flatten, getPortfolio, trade } from '../support/api';
import { colorSign, expectConnected, gotoApp, paintedColor, readMoney, tid } from '../support/ui';

// Volatile names so the P&L moves clearly away from zero quickly.
const TICKERS = ['TSLA', 'NVDA', 'AMZN'] as const;

test.describe('portfolio visualization', () => {
  test.beforeEach(async ({ request }) => {
    for (const t of TICKERS) await flatten(request, t);
  });
  test.afterEach(async ({ request }) => {
    for (const t of TICKERS) await flatten(request, t);
  });

  test('heatmap shows one cell per position, coloured green/red by unrealized P&L', async ({ page, request }) => {
    await trade(request, 'TSLA', 'buy', 3);
    await trade(request, 'NVDA', 'buy', 2);
    await trade(request, 'AMZN', 'buy', 1);

    await gotoApp(page);
    await expectConnected(page);
    for (const t of TICKERS) await expect(tid(page, `heatmap-cell-${t}`)).toBeVisible();

    // Larger weight => larger (or equal) cell area. Compare the biggest vs smallest position.
    const portfolio = await getPortfolio(request);
    const held = portfolio.positions.filter((p) => (TICKERS as readonly string[]).includes(p.ticker));
    const biggest = held[0];
    const smallest = held[held.length - 1];
    const area = async (t: string) => {
      const box = await tid(page, `heatmap-cell-${t}`).boundingBox();
      return box ? box.width * box.height : 0;
    };
    expect(await area(biggest.ticker)).toBeGreaterThanOrEqual((await area(smallest.ticker)) * 0.9);

    // Colour must agree with the sign of P&L once P&L is clearly non-zero (>= 0.05%).
    // P&L changes live, so poll until at least one position has a definite sign and
    // every definite-sign position is painted the matching colour.
    await expect
      .poll(
        async () => {
          const p = await getPortfolio(request);
          const checks: string[] = [];
          let definite = 0;
          for (const t of TICKERS) {
            const pos = p.positions.find((x) => x.ticker === t);
            if (!pos || Math.abs(pos.unrealized_pnl_pct) < 0.05) continue;
            definite++;
            const expected = pos.unrealized_pnl > 0 ? 'green' : 'red';
            const actual = colorSign(await paintedColor(tid(page, `heatmap-cell-${t}`)));
            if (actual !== expected) checks.push(`${t}: pnl ${pos.unrealized_pnl_pct.toFixed(3)}% => ${actual}, want ${expected}`);
          }
          return definite === 0 ? 'no position has a definite P&L sign yet' : checks.join('; ') || 'ok';
        },
        { message: 'heatmap colours should follow P&L sign', timeout: 45_000, intervals: [500, 1000] },
      )
      .toBe('ok');
  });

  test('P&L chart renders and history has data points', async ({ page, request }) => {
    await trade(request, 'TSLA', 'buy', 1); // every trade records a snapshot

    const res = await request.get('/api/portfolio/history');
    expect(res.status()).toBe(200);
    const { snapshots } = await res.json();
    expect(snapshots.length).toBeGreaterThanOrEqual(2); // startup snapshot + post-trade snapshot

    await gotoApp(page);
    const chart = tid(page, 'pnl-chart');
    await expect(chart).toBeVisible();
    const canvas = chart.locator('canvas').first();
    await expect(canvas).toBeVisible();
    const box = await canvas.boundingBox();
    expect(box!.width).toBeGreaterThan(50);
    expect(box!.height).toBeGreaterThan(30);

    // The canvas should contain drawn pixels (not a blank background).
    await expect
      .poll(
        () =>
          chart.evaluate((el) => {
            const canvases = Array.from(el.querySelectorAll('canvas'));
            let distinct = new Set<string>();
            for (const c of canvases) {
              const ctx = (c as HTMLCanvasElement).getContext('2d');
              if (!ctx || c.width === 0 || c.height === 0) continue;
              const { data } = ctx.getImageData(0, 0, c.width, c.height);
              for (let i = 0; i < data.length; i += 4 * 97) distinct.add(`${data[i]},${data[i + 1]},${data[i + 2]},${data[i + 3]}`);
            }
            return distinct.size;
          }),
        { message: 'P&L chart should draw something' },
      )
      .toBeGreaterThan(3);
  });

  test('header total value = cash + positions value and tracks live prices', async ({ page, request }) => {
    await trade(request, 'NVDA', 'buy', 5);
    await gotoApp(page);
    await expectConnected(page);
    await expect
      .poll(async () => {
        const p = await getPortfolio(request);
        const shown = await readMoney(tid(page, 'header-total-value'));
        // Live SSE valuation vs. REST valuation may differ by a tick; allow 0.5%.
        return Math.abs(shown - p.total_value) / p.total_value;
      })
      .toBeLessThan(0.005);
    const cash = await readMoney(tid(page, 'header-cash'));
    const total = await readMoney(tid(page, 'header-total-value'));
    expect(total).toBeGreaterThan(cash);
  });
});
