/**
 * UI helpers built on the stable data-testid hooks (planning/TEAM_CONTRACT.md §7).
 */
import { Locator, Page, expect } from '@playwright/test';

export const tid = (page: Page | Locator, id: string): Locator => page.getByTestId(id);

/** "$10,000.00" / "Cash: $9,812.33" / "−$5.20" → number. Throws if no number is present. */
export function parseMoney(text: string): number {
  const normalized = text.replace(/−/g, '-'); // unicode minus
  const m = normalized.match(/-?\s*\$?\s*-?[\d,]+(?:\.\d+)?/);
  if (!m) throw new Error(`No numeric value in ${JSON.stringify(text)}`);
  const cleaned = m[0].replace(/[\s$,]/g, '');
  const value = Number(cleaned);
  if (!Number.isFinite(value)) throw new Error(`Could not parse money from ${JSON.stringify(text)}`);
  return value;
}

/** Read a money value from an element; returns NaN while the element has no number yet. */
export async function readMoney(locator: Locator): Promise<number> {
  const text = (await locator.innerText()).trim();
  try {
    return parseMoney(text);
  } catch {
    return NaN;
  }
}

export async function gotoApp(page: Page): Promise<void> {
  await page.goto('/');
  await expect(tid(page, 'watchlist')).toBeVisible();
}

export async function expectConnected(page: Page, timeout = 15_000): Promise<void> {
  await expect(tid(page, 'connection-status')).toHaveAttribute('data-status', 'connected', { timeout });
}

/** Snapshot of the price text of every visible watchlist ticker. */
export async function watchlistPriceTexts(page: Page, tickers: readonly string[]): Promise<string> {
  const texts: string[] = [];
  for (const t of tickers) {
    const loc = tid(page, `watchlist-price-${t}`);
    texts.push((await loc.count()) ? (await loc.innerText()).trim() : '');
  }
  return texts.join('|');
}

/** Wait until the displayed prices change (proves the SSE stream is delivering). */
export async function expectPricesToMove(page: Page, tickers: readonly string[], timeout = 20_000): Promise<void> {
  const before = await watchlistPriceTexts(page, tickers);
  await expect
    .poll(() => watchlistPriceTexts(page, tickers), {
      message: 'watchlist prices should change while streaming',
      timeout,
      intervals: [250, 500, 1000],
    })
    .not.toBe(before);
}

export async function placeTrade(page: Page, ticker: string, quantity: number, side: 'buy' | 'sell'): Promise<void> {
  await tid(page, 'trade-ticker-input').fill(ticker);
  await tid(page, 'trade-quantity-input').fill(String(quantity));
  await tid(page, side === 'buy' ? 'trade-buy-button' : 'trade-sell-button').click();
}

/**
 * Send a chat message and return the locator of the NEW assistant message
 * (counts existing messages first, so persisted history from earlier tests is ignored).
 */
export async function sendChat(page: Page, message: string): Promise<{ reply: Locator; actionsBefore: number }> {
  const assistant = page.locator('[data-testid="chat-message"][data-role="assistant"]');
  const before = await assistant.count();
  const actionsBefore = await tid(page, 'chat-action').count();
  await tid(page, 'chat-input').fill(message);
  await tid(page, 'chat-send-button').click();
  await expect(assistant).toHaveCount(before + 1, { timeout: 30_000 });
  return { reply: assistant.nth(before), actionsBefore };
}

/** A quantity rendered as a standalone token in a row's text, e.g. "2" or "2.00". */
export function quantityToken(qty: number): RegExp {
  return new RegExp(`(^|[\\s|])${qty}(\\.0+)?(?=[\\s|]|$)`, 'm');
}

/**
 * The first non-transparent colour painted by an element or its descendants
 * (CSS background-color, or SVG fill for treemaps drawn with <rect>).
 */
export async function paintedColor(locator: Locator): Promise<{ r: number; g: number; b: number; a: number } | null> {
  return locator.evaluate((root) => {
    const parse = (c: string | null) => {
      if (!c) return null;
      const m = c.match(/rgba?\(\s*([\d.]+)[,\s]+([\d.]+)[,\s]+([\d.]+)(?:[,\s/]+([\d.]+%?))?\s*\)/);
      if (!m) return null;
      let a = m[4] === undefined ? 1 : m[4].endsWith('%') ? parseFloat(m[4]) / 100 : parseFloat(m[4]);
      if (a === 0) return null;
      return { r: +m[1], g: +m[2], b: +m[3], a };
    };
    const nodes: Element[] = [root, ...Array.from(root.querySelectorAll('*'))];
    for (const el of nodes) {
      const cs = getComputedStyle(el);
      const isSvg = el instanceof SVGElement;
      const color = parse(isSvg ? cs.fill : cs.backgroundColor) ?? (isSvg ? null : parse(cs.backgroundImage.match(/rgba?\([^)]*\)/)?.[0] ?? null));
      if (color) return color;
    }
    return null;
  });
}

export function colorSign(c: { r: number; g: number; b: number } | null): 'green' | 'red' | 'neutral' {
  if (!c) return 'neutral';
  if (c.g > c.r + 20) return 'green';
  if (c.r > c.g + 20) return 'red';
  return 'neutral';
}
