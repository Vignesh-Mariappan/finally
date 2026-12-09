/**
 * Thin helpers over the REST contract (planning/TEAM_CONTRACT.md §5).
 * Used by specs to arrange and clean up state so each test is independent.
 */
import { APIRequestContext, expect } from '@playwright/test';

export const DEFAULT_TICKERS = [
  'AAPL', 'GOOGL', 'MSFT', 'AMZN', 'TSLA', 'NVDA', 'META', 'JPM', 'V', 'NFLX',
] as const;

export interface Position {
  ticker: string;
  quantity: number;
  avg_cost: number;
  current_price: number | null;
  market_value: number;
  cost_basis: number;
  unrealized_pnl: number;
  unrealized_pnl_pct: number;
  weight: number;
  updated_at: string;
}

export interface Portfolio {
  cash_balance: number;
  positions_value: number;
  total_value: number;
  total_cost_basis: number;
  total_unrealized_pnl: number;
  total_unrealized_pnl_pct: number;
  positions: Position[];
}

export interface WatchlistItem {
  ticker: string;
  added_at: string;
  price: number | null;
  previous_price: number | null;
  change: number | null;
  change_percent: number | null;
  direction: string | null;
  reference_price: number | null;
  day_change: number | null;
  day_change_percent: number | null;
}

export async function getPortfolio(request: APIRequestContext): Promise<Portfolio> {
  const res = await request.get('/api/portfolio');
  expect(res.status(), await res.text()).toBe(200);
  return res.json();
}

export async function getPosition(request: APIRequestContext, ticker: string): Promise<Position | undefined> {
  const p = await getPortfolio(request);
  return p.positions.find((x) => x.ticker === ticker);
}

export async function getWatchlist(request: APIRequestContext): Promise<WatchlistItem[]> {
  const res = await request.get('/api/watchlist');
  expect(res.status(), await res.text()).toBe(200);
  return (await res.json()).tickers;
}

/** POST a trade, retrying while the backend says "no price yet" (409). Returns the 200 body. */
export async function trade(
  request: APIRequestContext,
  ticker: string,
  side: 'buy' | 'sell',
  quantity: number,
): Promise<{ trade: Record<string, unknown>; portfolio: Portfolio }> {
  let body: any;
  await expect(async () => {
    const res = await request.post('/api/portfolio/trade', { data: { ticker, side, quantity } });
    const text = await res.text();
    expect(res.status(), `${side} ${quantity} ${ticker}: ${text}`).toBe(200);
    body = JSON.parse(text);
  }).toPass({ timeout: 15_000, intervals: [250, 500, 1000] });
  return body;
}

/** Sell any held quantity of `ticker` so the test starts flat. */
export async function flatten(request: APIRequestContext, ticker: string): Promise<void> {
  const pos = await getPosition(request, ticker);
  if (pos && pos.quantity > 0) {
    await trade(request, ticker, 'sell', pos.quantity);
  }
  expect(await getPosition(request, ticker)).toBeUndefined();
}

export async function removeFromWatchlistIfPresent(request: APIRequestContext, ticker: string): Promise<void> {
  const res = await request.delete(`/api/watchlist/${encodeURIComponent(ticker)}`);
  expect([204, 404], `DELETE watchlist ${ticker}: ${res.status()} ${await res.text()}`).toContain(res.status());
}

export async function addToWatchlistIfMissing(request: APIRequestContext, ticker: string): Promise<void> {
  const res = await request.post('/api/watchlist', { data: { ticker } });
  expect([201, 409], `POST watchlist ${ticker}: ${res.status()} ${await res.text()}`).toContain(res.status());
}

/** Wait until the backend has a live price for a watchlist ticker. */
export async function waitForWatchlistPrice(request: APIRequestContext, ticker: string): Promise<number> {
  let price = 0;
  await expect
    .poll(async () => {
      const item = (await getWatchlist(request)).find((t) => t.ticker === ticker);
      price = item?.price ?? 0;
      return price;
    }, { message: `price for ${ticker}`, timeout: 15_000 })
    .toBeGreaterThan(0);
  return price;
}

/**
 * Read a Server-Sent Events stream for up to `timeoutMs` using Node's fetch, collecting
 * `retry:` and `data:` frames. Stops after `maxEvents` data events.
 */
export async function readSse(
  url: string,
  { maxEvents = 2, timeoutMs = 10_000 }: { maxEvents?: number; timeoutMs?: number } = {},
): Promise<{ status: number; contentType: string | null; raw: string; retry: number | null; events: any[] }> {
  const controller = new AbortController();
  const timer = setTimeout(() => controller.abort(), timeoutMs);
  let raw = '';
  const events: any[] = [];
  let status = 0;
  let contentType: string | null = null;
  try {
    const res = await fetch(url, { signal: controller.signal, headers: { Accept: 'text/event-stream' } });
    status = res.status;
    contentType = res.headers.get('content-type');
    const reader = res.body!.getReader();
    const decoder = new TextDecoder();
    let buffer = '';
    while (events.length < maxEvents) {
      const { value, done } = await reader.read();
      if (done) break;
      const chunk = decoder.decode(value, { stream: true });
      raw += chunk;
      buffer += chunk;
      let idx: number;
      while ((idx = buffer.search(/\r?\n\r?\n/)) !== -1) {
        const frame = buffer.slice(0, idx);
        buffer = buffer.slice(idx).replace(/^\r?\n\r?\n/, '');
        const dataLines = frame
          .split(/\r?\n/)
          .filter((l) => l.startsWith('data:'))
          .map((l) => l.slice(5).trimStart());
        if (dataLines.length) events.push(JSON.parse(dataLines.join('\n')));
      }
    }
    controller.abort();
  } catch (err) {
    if (!(err instanceof Error && err.name === 'AbortError')) throw err;
  } finally {
    clearTimeout(timer);
  }
  const m = raw.match(/^retry:\s*(\d+)/m);
  return { status, contentType, raw, retry: m ? Number(m[1]) : null, events };
}
