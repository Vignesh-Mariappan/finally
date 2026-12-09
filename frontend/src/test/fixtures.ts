import type { Portfolio, Position, PriceUpdate, WatchlistItem } from "@/lib/types";

export function update(ticker: string, price: number, timestamp: number, extra: Partial<PriceUpdate> = {}): PriceUpdate {
  return {
    ticker,
    price,
    previous_price: price,
    timestamp,
    change: 0,
    change_percent: 0,
    direction: "flat",
    reference_price: price,
    day_change: 0,
    day_change_percent: 0,
    ...extra,
  };
}

export function position(ticker: string, quantity: number, avg_cost: number, current_price: number | null): Position {
  const price = current_price ?? avg_cost;
  return {
    ticker,
    quantity,
    avg_cost,
    current_price,
    market_value: quantity * price,
    cost_basis: quantity * avg_cost,
    unrealized_pnl: quantity * (price - avg_cost),
    unrealized_pnl_pct: ((price - avg_cost) / avg_cost) * 100,
    weight: 0,
    updated_at: "2026-12-08T10:00:00+00:00",
  };
}

export function portfolio(cash: number, positions: Position[]): Portfolio {
  const pv = positions.reduce((s, p) => s + p.market_value, 0);
  const cb = positions.reduce((s, p) => s + p.cost_basis, 0);
  return {
    cash_balance: cash,
    positions_value: pv,
    total_value: cash + pv,
    total_cost_basis: cb,
    total_unrealized_pnl: pv - cb,
    total_unrealized_pnl_pct: cb ? ((pv - cb) / cb) * 100 : 0,
    positions,
  };
}

export function watchItem(ticker: string, price: number | null = 100): WatchlistItem {
  return {
    ticker,
    added_at: "2026-12-08T10:00:00+00:00",
    price,
    previous_price: price,
    change: 0,
    change_percent: 0,
    direction: "flat",
    reference_price: price,
    day_change: 0,
    day_change_percent: price === null ? null : 1.5,
  };
}
