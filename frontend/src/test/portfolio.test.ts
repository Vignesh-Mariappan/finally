import { describe, expect, it } from "vitest";
import { computeLivePortfolio } from "@/lib/portfolio";
import { portfolio, position, update } from "./fixtures";

describe("computeLivePortfolio", () => {
  it("values positions at live SSE prices", () => {
    const p = portfolio(8000, [position("AAPL", 10, 190, 190)]);
    const live = computeLivePortfolio(p, { AAPL: update("AAPL", 200, 1) });
    expect(live.totalValue).toBeCloseTo(8000 + 2000);
    expect(live.positionsValue).toBeCloseTo(2000);
    expect(live.unrealizedPnl).toBeCloseTo(100);
    expect(live.unrealizedPnlPct).toBeCloseTo((100 / 1900) * 100);
    expect(live.positions[0].is_live).toBe(true);
  });

  it("falls back to REST current_price, then avg_cost", () => {
    const p = portfolio(1000, [position("AAPL", 10, 100, 110), position("ZZZ", 5, 50, null)]);
    const live = computeLivePortfolio(p, {});
    expect(live.totalValue).toBeCloseTo(1000 + 1100 + 250);
    const zzz = live.positions.find((x) => x.ticker === "ZZZ")!;
    expect(zzz.live_price).toBe(50);
    expect(zzz.unrealized_pnl).toBe(0);
    expect(zzz.is_live).toBe(false);
  });

  it("recomputes weights and sorts by market value", () => {
    const p = portfolio(0, [position("A", 1, 100, 100), position("B", 1, 100, 100)]);
    const live = computeLivePortfolio(p, { B: update("B", 300, 1) });
    expect(live.positions.map((x) => x.ticker)).toEqual(["B", "A"]);
    expect(live.positions[0].weight).toBeCloseTo(0.75);
    expect(live.positions[1].weight).toBeCloseTo(0.25);
  });

  it("handles a cash-only portfolio", () => {
    const live = computeLivePortfolio(portfolio(10000, []), {});
    expect(live.totalValue).toBe(10000);
    expect(live.unrealizedPnlPct).toBe(0);
    expect(live.positions).toEqual([]);
  });
});
