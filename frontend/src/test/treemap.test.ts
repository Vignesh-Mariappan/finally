import { describe, expect, it } from "vitest";
import { squarify } from "@/lib/treemap";

const W = 400;
const H = 200;

function overlap(a: { x: number; y: number; w: number; h: number }, b: typeof a) {
  const eps = 1e-6;
  return a.x + eps < b.x + b.w && b.x + eps < a.x + a.w && a.y + eps < b.y + b.h && b.y + eps < a.y + a.h;
}

describe("squarify", () => {
  const inputs = [6, 6, 4, 3, 2, 2, 1].map((v, i) => ({ value: v, item: `T${i}` }));
  const rects = squarify(inputs, W, H);

  it("returns one rect per positive input, largest first", () => {
    expect(rects).toHaveLength(7);
    expect(rects[0].item).toBe("T0");
  });

  it("makes areas proportional to values and fills the box", () => {
    const total = inputs.reduce((s, i) => s + i.value, 0);
    for (const r of rects) {
      const v = inputs.find((i) => i.item === r.item)!.value;
      expect(r.w * r.h).toBeCloseTo((v / total) * W * H, 6);
    }
    expect(rects.reduce((s, r) => s + r.w * r.h, 0)).toBeCloseTo(W * H, 6);
  });

  it("keeps rects inside the box without overlapping", () => {
    for (const r of rects) {
      expect(r.x).toBeGreaterThanOrEqual(-1e-9);
      expect(r.y).toBeGreaterThanOrEqual(-1e-9);
      expect(r.x + r.w).toBeLessThanOrEqual(W + 1e-6);
      expect(r.y + r.h).toBeLessThanOrEqual(H + 1e-6);
    }
    for (let i = 0; i < rects.length; i++)
      for (let j = i + 1; j < rects.length; j++) expect(overlap(rects[i], rects[j])).toBe(false);
  });

  it("produces reasonably square cells for equal values", () => {
    const sq = squarify([1, 1, 1, 1].map((v) => ({ value: v, item: v })), 200, 200);
    for (const r of sq) expect(Math.max(r.w / r.h, r.h / r.w)).toBeLessThanOrEqual(1.0001);
  });

  it("drops non-positive values and handles empty / zero-size input", () => {
    expect(squarify([{ value: 0, item: "a" }, { value: -1, item: "b" }], W, H)).toEqual([]);
    expect(squarify([], W, H)).toEqual([]);
    expect(squarify([{ value: 1, item: "a" }], 0, H)).toEqual([]);
    expect(squarify([{ value: 1, item: "a" }], W, H)).toEqual([{ x: 0, y: 0, w: W, h: H, item: "a" }]);
  });
});
