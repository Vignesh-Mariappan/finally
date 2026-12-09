import { describe, expect, it } from "vitest";
import { applyPriceEvent, initialPriceState, parsePriceEvent } from "@/lib/prices";
import { update } from "./fixtures";

describe("parsePriceEvent", () => {
  it("parses a map of tickers", () => {
    const raw = JSON.stringify({ AAPL: update("AAPL", 190.5, 1), MSFT: update("MSFT", 410, 1) });
    const ev = parsePriceEvent(raw);
    expect(Object.keys(ev!)).toEqual(["AAPL", "MSFT"]);
    expect(ev!.AAPL.price).toBe(190.5);
  });

  it("treats {} as nothing tracked", () => {
    expect(parsePriceEvent("{}")).toEqual({});
  });

  it("rejects non-object payloads", () => {
    expect(parsePriceEvent("not json")).toBeNull();
    expect(parsePriceEvent("[1,2]")).toBeNull();
    expect(parsePriceEvent("null")).toBeNull();
    expect(parsePriceEvent("42")).toBeNull();
  });

  it("drops malformed entries but keeps valid ones", () => {
    const raw = JSON.stringify({
      AAPL: update("AAPL", 190, 1),
      BAD: { ticker: "BAD", price: "x" },
      NOPE: null,
    });
    expect(Object.keys(parsePriceEvent(raw)!)).toEqual(["AAPL"]);
  });
});

describe("applyPriceEvent", () => {
  it("replaces prices and appends history when timestamps advance", () => {
    let s = applyPriceEvent(initialPriceState, { AAPL: update("AAPL", 100, 1) }, 1000);
    s = applyPriceEvent(s, { AAPL: update("AAPL", 101, 2) }, 1500);
    expect(s.prices.AAPL.price).toBe(101);
    expect(s.history.AAPL).toEqual([
      { time: 1, price: 100 },
      { time: 2, price: 101 },
    ]);
    expect(s.lastEventAt).toBe(1500);
  });

  it("does not duplicate a point when a ticker's timestamp is unchanged", () => {
    let s = applyPriceEvent(initialPriceState, { AAPL: update("AAPL", 100, 1), MSFT: update("MSFT", 400, 1) }, 0);
    s = applyPriceEvent(s, { AAPL: update("AAPL", 100, 1), MSFT: update("MSFT", 401, 2) }, 1);
    expect(s.history.AAPL).toHaveLength(1);
    expect(s.history.MSFT).toHaveLength(2);
  });

  it("drops tickers missing from an event (untracked)", () => {
    let s = applyPriceEvent(initialPriceState, { AAPL: update("AAPL", 100, 1), TSLA: update("TSLA", 250, 1) }, 0);
    s = applyPriceEvent(s, { AAPL: update("AAPL", 100.5, 2) }, 1);
    expect(s.prices.TSLA).toBeUndefined();
    expect(s.history.TSLA).toBeUndefined();
    s = applyPriceEvent(s, {}, 2);
    expect(s.prices).toEqual({});
    expect(s.history).toEqual({});
  });

  it("caps history length", () => {
    let s = initialPriceState;
    for (let t = 1; t <= 10; t++) s = applyPriceEvent(s, { AAPL: update("AAPL", t, t) }, t, 4);
    expect(s.history.AAPL.map((p) => p.price)).toEqual([7, 8, 9, 10]);
  });

  it("does not mutate the previous state", () => {
    const s1 = applyPriceEvent(initialPriceState, { AAPL: update("AAPL", 100, 1) }, 0);
    const snapshot = JSON.stringify(s1);
    applyPriceEvent(s1, { AAPL: update("AAPL", 101, 2) }, 1);
    expect(JSON.stringify(s1)).toBe(snapshot);
  });
});
