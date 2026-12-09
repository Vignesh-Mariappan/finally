/**
 * REST contract checks (planning/TEAM_CONTRACT.md §5) — shapes and error codes.
 * Uses its own tickers and cleans up, so it can run in any order against any DB state.
 */
import { expect, test } from '@playwright/test';
import {
  addToWatchlistIfMissing,
  flatten,
  getPortfolio,
  getWatchlist,
  readSse,
  removeFromWatchlistIfPresent,
  trade,
} from '../support/api';

const ISO = /^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?([+-]\d{2}:\d{2}|Z)$/;
const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const TRADE_TICKER = 'V'; // default watchlist ticker used by no other spec
const WATCH_TICKER = 'ORCL';

const num = expect.any(Number);
const numOrNull = (v: unknown) => v === null || typeof v === 'number';

function expectWatchlistItem(item: any) {
  expect(Object.keys(item).sort()).toEqual(
    ['added_at', 'change', 'change_percent', 'day_change', 'day_change_percent', 'direction',
      'previous_price', 'price', 'reference_price', 'ticker'].sort(),
  );
  expect(item.ticker).toMatch(/^[A-Z][A-Z0-9]{0,5}(\.[A-Z]{1,2})?$/);
  expect(item.added_at).toMatch(ISO);
  for (const k of ['price', 'previous_price', 'change', 'change_percent', 'reference_price', 'day_change', 'day_change_percent']) {
    expect(numOrNull(item[k]), `${item.ticker}.${k}=${item[k]}`).toBe(true);
  }
  expect([null, 'up', 'down', 'flat']).toContain(item.direction);
}

function expectPortfolioShape(p: any) {
  expect(p).toEqual(
    expect.objectContaining({
      cash_balance: num, positions_value: num, total_value: num, total_cost_basis: num,
      total_unrealized_pnl: num, total_unrealized_pnl_pct: num, positions: expect.any(Array),
    }),
  );
  expect(p.total_value).toBeCloseTo(p.cash_balance + p.positions_value, 4);
  let prevMv = Infinity;
  for (const pos of p.positions) {
    expect(pos).toEqual(
      expect.objectContaining({
        ticker: expect.any(String), quantity: num, avg_cost: num, market_value: num, cost_basis: num,
        unrealized_pnl: num, unrealized_pnl_pct: num, weight: num, updated_at: expect.stringMatching(ISO),
      }),
    );
    expect(numOrNull(pos.current_price)).toBe(true);
    expect(pos.cost_basis).toBeCloseTo(pos.quantity * pos.avg_cost, 4);
    expect(pos.unrealized_pnl).toBeCloseTo(pos.market_value - pos.cost_basis, 4);
    expect(pos.market_value).toBeLessThanOrEqual(prevMv + 1e-9); // sorted largest first
    prevMv = pos.market_value;
  }
  const weights = p.positions.reduce((s: number, x: any) => s + x.weight, 0);
  if (p.positions.length) expect(weights).toBeCloseTo(1, 3);
}

test.describe('API: health', () => {
  test('GET /api/health', async ({ request }) => {
    const res = await request.get('/api/health');
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body).toEqual(
      expect.objectContaining({
        status: 'ok',
        market: expect.objectContaining({ source: expect.any(String), running: true, healthy: true }),
        llm: expect.objectContaining({ mock: expect.any(Boolean), configured: expect.any(Boolean) }),
      }),
    );
  });
});

test.describe('API: portfolio', () => {
  test.beforeEach(async ({ request }) => {
    await flatten(request, TRADE_TICKER);
  });
  test.afterEach(async ({ request }) => {
    await flatten(request, TRADE_TICKER);
  });

  test('GET /api/portfolio shape and invariants', async ({ request }) => {
    expectPortfolioShape(await getPortfolio(request));
  });

  test('POST /api/portfolio/trade buy, average up, partial and full sell: shapes and cash math', async ({ request }) => {
    const before = await getPortfolio(request);
    const buy = await trade(request, ' v ', 'buy', 2); // ticker is normalized
    expect(buy.trade).toEqual(
      expect.objectContaining({ id: expect.stringMatching(UUID), ticker: TRADE_TICKER, side: 'buy', quantity: 2, price: num }),
    );
    expect(buy.trade.executed_at as string).toMatch(ISO);
    expectPortfolioShape(buy.portfolio);
    expect(buy.portfolio.cash_balance).toBeCloseTo(before.cash_balance - 2 * (buy.trade.price as number), 4);
    const pos = buy.portfolio.positions.find((p) => p.ticker === TRADE_TICKER)!;
    expect(pos.quantity).toBe(2);
    expect(pos.avg_cost).toBeCloseTo(buy.trade.price as number, 6);

    // Second buy averages the cost
    const buy2 = await trade(request, TRADE_TICKER, 'BUY' as any, 2);
    const pos2 = buy2.portfolio.positions.find((p) => p.ticker === TRADE_TICKER)!;
    expect(pos2.quantity).toBe(4);
    expect(pos2.avg_cost).toBeCloseTo(((buy.trade.price as number) * 2 + (buy2.trade.price as number) * 2) / 4, 6);

    // Partial sell keeps avg_cost
    const sell = await trade(request, TRADE_TICKER, 'sell', 1.5);
    expect(sell.trade).toEqual(expect.objectContaining({ side: 'sell', quantity: 1.5 }));
    const pos3 = sell.portfolio.positions.find((p) => p.ticker === TRADE_TICKER)!;
    expect(pos3.quantity).toBeCloseTo(2.5, 6);
    expect(pos3.avg_cost).toBeCloseTo(pos2.avg_cost, 6);

    // Full sell removes the position row
    const sellAll = await trade(request, TRADE_TICKER, 'sell', 2.5);
    expect(sellAll.portfolio.positions.find((p) => p.ticker === TRADE_TICKER)).toBeUndefined();
  });

  test('POST /api/portfolio/trade 400s: bad ticker, side, quantity, insufficient cash/shares', async ({ request }) => {
    const cases: Array<[string, Record<string, unknown>, RegExp?]> = [
      ['invalid ticker', { ticker: '12$%', side: 'buy', quantity: 1 }],
      ['invalid side', { ticker: 'AAPL', side: 'hold', quantity: 1 }],
      ['zero quantity', { ticker: 'AAPL', side: 'buy', quantity: 0 }],
      ['negative quantity', { ticker: 'AAPL', side: 'buy', quantity: -3 }],
      ['rounds to zero', { ticker: 'AAPL', side: 'buy', quantity: 0.00001 }],
      ['over max quantity', { ticker: 'AAPL', side: 'buy', quantity: 1_000_001 }],
      ['insufficient cash', { ticker: 'AAPL', side: 'buy', quantity: 1_000_000 }, /insufficient cash/i],
      ['insufficient shares', { ticker: 'AAPL', side: 'sell', quantity: 1_000_000 }, /insufficient shares/i],
    ];
    const cashBefore = (await getPortfolio(request)).cash_balance;
    for (const [name, data, msg] of cases) {
      const res = await request.post('/api/portfolio/trade', { data });
      const text = await res.text();
      expect(res.status(), `${name}: ${text}`).toBe(400);
      const body = JSON.parse(text);
      expect(typeof body.detail, `${name}: detail is a string`).toBe('string');
      if (msg) expect(body.detail, name).toMatch(msg);
    }
    expect((await getPortfolio(request)).cash_balance).toBeCloseTo(cashBefore, 6);
  });

  test('POST /api/portfolio/trade on a ticker neither watched nor held (tracked on demand)', async ({ request }) => {
    // §4: trading a non-watchlist ticker is allowed. The backend starts tracking it before the
    // price lookup; with the simulator the first call succeeds (Massive may 409 once — trade() retries).
    const T = 'IBM';
    await removeFromWatchlistIfPresent(request, T);
    await flatten(request, T);
    try {
      const buy = await trade(request, T, 'buy', 1);
      expect(buy.trade).toEqual(expect.objectContaining({ ticker: T, side: 'buy', quantity: 1, price: num }));
      const pos = buy.portfolio.positions.find((p) => p.ticker === T)!;
      expect(pos.current_price).not.toBeNull();
      expect((await getWatchlist(request)).map((t) => t.ticker)).not.toContain(T); // not auto-added to watchlist
    } finally {
      await flatten(request, T);
    }
    // A rejected trade on an untracked ticker leaves no position behind.
    const rejected = await request.post('/api/portfolio/trade', { data: { ticker: 'ZQXJ', side: 'buy', quantity: 1_000_000 } });
    expect([400, 409], await rejected.text()).toContain(rejected.status());
    expect((await getPortfolio(request)).positions.find((p) => p.ticker === 'ZQXJ')).toBeUndefined();
  });

  test('POST /api/portfolio/trade 422 on malformed body', async ({ request }) => {
    for (const data of [{}, { ticker: 'AAPL', side: 'buy' }, { ticker: 'AAPL', quantity: 1 }, { side: 'buy', quantity: 1 }, { ticker: 'AAPL', side: 'buy', quantity: 'lots' }]) {
      const res = await request.post('/api/portfolio/trade', { data });
      expect(res.status(), JSON.stringify(data)).toBe(422);
    }
    const raw = await request.post('/api/portfolio/trade', { data: 'not json', headers: { 'content-type': 'application/json' } });
    expect(raw.status()).toBe(422);
  });

  test('GET /api/portfolio/history shape, ordering and limit validation', async ({ request }) => {
    await trade(request, TRADE_TICKER, 'buy', 1); // guarantees at least one snapshot
    const res = await request.get('/api/portfolio/history');
    expect(res.status()).toBe(200);
    const { snapshots } = await res.json();
    expect(snapshots.length).toBeGreaterThanOrEqual(1);
    for (const s of snapshots) {
      expect(s).toEqual(expect.objectContaining({ recorded_at: expect.stringMatching(ISO), total_value: num }));
    }
    const times = snapshots.map((s: any) => Date.parse(s.recorded_at));
    expect([...times].sort((a, b) => a - b)).toEqual(times); // oldest -> newest

    const limited = await (await request.get('/api/portfolio/history?limit=1')).json();
    expect(limited.snapshots).toHaveLength(1);
    expect(limited.snapshots[0]).toEqual(snapshots[snapshots.length - 1]); // most recent

    for (const bad of ['0', '5001', 'abc']) {
      const r = await request.get(`/api/portfolio/history?limit=${bad}`);
      expect([400, 422], `limit=${bad}`).toContain(r.status());
    }
  });
});

test.describe('API: watchlist', () => {
  test.beforeEach(async ({ request }) => {
    await removeFromWatchlistIfPresent(request, WATCH_TICKER);
  });
  test.afterEach(async ({ request }) => {
    await removeFromWatchlistIfPresent(request, WATCH_TICKER);
  });

  test('GET /api/watchlist shape', async ({ request }) => {
    const res = await request.get('/api/watchlist');
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(Array.isArray(body.tickers)).toBe(true);
    expect(body.tickers.length).toBeGreaterThan(0);
    body.tickers.forEach(expectWatchlistItem);
    // Live prices for the defaults
    await expect.poll(async () => (await getWatchlist(request)).find((t) => t.ticker === 'AAPL')?.price ?? 0).toBeGreaterThan(0);
  });

  test('POST /api/watchlist 201 (normalized), duplicate 409, DELETE 204, DELETE again 404', async ({ request }) => {
    const add = await request.post('/api/watchlist', { data: { ticker: '  orcl ' } });
    expect(add.status(), await add.text()).toBe(201);
    const item = await add.json();
    expectWatchlistItem(item);
    expect(item.ticker).toBe(WATCH_TICKER);
    const list = await getWatchlist(request);
    expect(list[list.length - 1].ticker).toBe(WATCH_TICKER);

    // Becomes priced once tracked (sync_tracked_tickers)
    await expect.poll(async () => (await getWatchlist(request)).find((t) => t.ticker === WATCH_TICKER)?.price ?? 0, { timeout: 15_000 }).toBeGreaterThan(0);

    const dup = await request.post('/api/watchlist', { data: { ticker: WATCH_TICKER } });
    expect(dup.status()).toBe(409);
    expect((await dup.json()).detail).toBe(`${WATCH_TICKER} is already in the watchlist`);

    const del = await request.delete(`/api/watchlist/${WATCH_TICKER}`);
    expect(del.status()).toBe(204);
    expect((await getWatchlist(request)).map((t) => t.ticker)).not.toContain(WATCH_TICKER);

    const del2 = await request.delete(`/api/watchlist/${WATCH_TICKER}`);
    expect(del2.status()).toBe(404);
    expect(typeof (await del2.json()).detail).toBe('string');
  });

  test('POST /api/watchlist 400 invalid ticker, 422 malformed body', async ({ request }) => {
    for (const ticker of ['', 'TOOLONGTICKER', '1ABC', 'AB-C', '$$$']) {
      const res = await request.post('/api/watchlist', { data: { ticker } });
      expect([400, 422], `ticker=${JSON.stringify(ticker)} -> ${res.status()}`).toContain(res.status());
      if (ticker) expect(res.status(), `ticker=${ticker}`).toBe(400);
    }
    expect((await request.post('/api/watchlist', { data: {} })).status()).toBe(422);
    expect((await request.post('/api/watchlist', { data: { ticker: 123 } })).status()).toBe(422);
  });

  test('removing a held ticker from the watchlist keeps the position priced', async ({ request }) => {
    await addToWatchlistIfMissing(request, WATCH_TICKER);
    await trade(request, WATCH_TICKER, 'buy', 1);
    try {
      expect((await request.delete(`/api/watchlist/${WATCH_TICKER}`)).status()).toBe(204);
      // Price keeps flowing for the held ticker: current_price stays non-null and keeps updating.
      const first = (await getPortfolio(request)).positions.find((p) => p.ticker === WATCH_TICKER)!;
      expect(first.current_price).not.toBeNull();
      await expect
        .poll(async () => (await getPortfolio(request)).positions.find((p) => p.ticker === WATCH_TICKER)?.current_price, { timeout: 15_000 })
        .not.toBe(first.current_price);
    } finally {
      await flatten(request, WATCH_TICKER);
    }
  });

  test('watchlist is capped at 50 tickers (400 when full)', async ({ request }) => {
    const current = (await getWatchlist(request)).map((t) => t.ticker);
    const fillers: string[] = [];
    for (let i = 0; current.length + fillers.length < 50; i++) {
      const t = `ZF${String.fromCharCode(65 + Math.floor(i / 26))}${String.fromCharCode(65 + (i % 26))}`;
      if (!current.includes(t)) fillers.push(t);
    }
    try {
      for (const t of fillers) {
        const r = await request.post('/api/watchlist', { data: { ticker: t } });
        expect(r.status(), `${t}: ${await r.text()}`).toBe(201);
      }
      const over = await request.post('/api/watchlist', { data: { ticker: WATCH_TICKER } });
      expect(over.status(), await over.text()).toBe(400);
    } finally {
      for (const t of fillers) await removeFromWatchlistIfPresent(request, t);
    }
  });
});

test.describe('API: chat', () => {
  test('POST /api/chat shape (mock plain message)', async ({ request }) => {
    const health = await (await request.get('/api/health')).json();
    test.skip(health?.llm?.mock !== true, 'needs LLM_MOCK=true');
    const res = await request.post('/api/chat', { data: { message: 'hello there' } });
    expect(res.status(), await res.text()).toBe(200);
    const body = await res.json();
    expect(body).toEqual(
      expect.objectContaining({
        id: expect.stringMatching(UUID), role: 'assistant', created_at: expect.stringMatching(ISO),
        message: expect.stringMatching(/^Mock: I'm FinAlly, your AI trading assistant\. You have \$[\d,]+\.\d{2} in cash\.$/),
        actions: { trades: [], watchlist_changes: [] },
      }),
    );
  });

  test('POST /api/chat mock trade + watchlist action results', async ({ request }) => {
    const health = await (await request.get('/api/health')).json();
    test.skip(health?.llm?.mock !== true, 'needs LLM_MOCK=true');
    await flatten(request, TRADE_TICKER);
    try {
      const ok = await (await request.post('/api/chat', { data: { message: `  BUY 2 ${TRADE_TICKER.toLowerCase()} ` } })).json();
      expect(ok.message).toBe(`Mock: buying 2 ${TRADE_TICKER}.`);
      // A just-tracked ticker might legitimately fail with "no price yet"; accept either but check shape.
      const t = ok.actions.trades[0];
      expect(ok.actions.trades).toHaveLength(1);
      expect(ok.actions.watchlist_changes).toEqual([]);
      expect(t).toEqual(expect.objectContaining({ ticker: TRADE_TICKER, side: 'buy', quantity: 2 }));
      if (t.status === 'executed') {
        expect(typeof t.price).toBe('number');
        expect(t.error ?? null).toBeNull();
      } else {
        expect(t.status).toBe('failed');
        expect(typeof t.error).toBe('string');
      }

      const bad = await (await request.post('/api/chat', { data: { message: 'sell 99999 GOOGL' } })).json();
      expect(bad.actions.trades[0]).toEqual(expect.objectContaining({ ticker: 'GOOGL', side: 'sell', status: 'failed', error: expect.any(String) }));
      expect(bad.actions.trades[0].price ?? null).toBeNull();

      const dup = await (await request.post('/api/chat', { data: { message: 'add AAPL' } })).json();
      expect(dup.actions.watchlist_changes).toEqual([
        expect.objectContaining({ ticker: 'AAPL', action: 'add', status: 'failed', error: 'AAPL is already in the watchlist' }),
      ]);
    } finally {
      await flatten(request, TRADE_TICKER);
    }
  });

  test('POST /api/chat 422 for empty, too long or missing message', async ({ request }) => {
    expect((await request.post('/api/chat', { data: { message: '' } })).status()).toBe(422);
    expect((await request.post('/api/chat', { data: { message: 'x'.repeat(2001) } })).status()).toBe(422);
    expect((await request.post('/api/chat', { data: {} })).status()).toBe(422);
  });

  test('GET /api/chat/history shape and ordering', async ({ request }) => {
    const health = await (await request.get('/api/health')).json();
    test.skip(health?.llm?.mock !== true, 'needs LLM_MOCK=true');
    const marker = `history api ${Date.now()}`;
    await request.post('/api/chat', { data: { message: marker } });
    const res = await request.get('/api/chat/history?limit=50');
    expect(res.status()).toBe(200);
    const { messages } = await res.json();
    expect(messages.length).toBeGreaterThanOrEqual(2);
    expect(messages.length).toBeLessThanOrEqual(50);
    for (const m of messages) {
      expect(m).toEqual(expect.objectContaining({ id: expect.any(String), role: expect.stringMatching(/^(user|assistant)$/), content: expect.any(String), created_at: expect.stringMatching(ISO) }));
      if (m.role === 'user') expect(m.actions).toBeNull();
    }
    const last2 = messages.slice(-2);
    expect(last2[0]).toEqual(expect.objectContaining({ role: 'user', content: marker }));
    expect(last2[1].role).toBe('assistant');
    expect(last2[1].actions).toEqual({ trades: [], watchlist_changes: [] });
  });
});

test.describe('API: SSE stream', () => {
  test('GET /api/stream/prices sends retry then full ticker maps', async ({ baseURL }) => {
    const { status, contentType, retry, events } = await readSse(`${baseURL}/api/stream/prices`, { maxEvents: 2 });
    expect(status).toBe(200);
    expect(contentType).toContain('text/event-stream');
    expect(retry).toBe(1000);
    expect(events.length).toBe(2);
    const ev = events[events.length - 1];
    expect(Object.keys(ev)).toEqual(expect.arrayContaining(['AAPL', 'MSFT']));
    for (const [ticker, u] of Object.entries<any>(ev)) {
      expect(u.ticker).toBe(ticker);
      expect(u).toEqual(
        expect.objectContaining({
          price: num, previous_price: num, timestamp: num, change: num, change_percent: num,
          direction: expect.stringMatching(/^(up|down|flat)$/), reference_price: num, day_change: num, day_change_percent: num,
        }),
      );
    }
  });
});

test.describe('API: static frontend', () => {
  test('GET / serves the exported frontend', async ({ request }) => {
    const res = await request.get('/');
    expect(res.status()).toBe(200);
    expect(res.headers()['content-type']).toContain('text/html');
  });

  test('unknown /api route is a JSON 404, not the SPA', async ({ request }) => {
    const res = await request.get('/api/does-not-exist');
    expect(res.status()).toBe(404);
  });
});
