import { describe, expect, it } from "vitest";
import { sparklinePath } from "@/lib/sparkline";

describe("sparklinePath", () => {
  it("is empty for fewer than two points", () => {
    expect(sparklinePath([], 60, 20)).toBe("");
    expect(sparklinePath([5], 60, 20)).toBe("");
  });

  it("maps min to the bottom and max to the top, spanning the width", () => {
    expect(sparklinePath([1, 3, 2], 100, 20, 0)).toBe("M0 20 L50 0 L100 10");
  });

  it("respects vertical padding", () => {
    expect(sparklinePath([0, 10], 10, 20, 2)).toBe("M0 18 L10 2");
  });

  it("draws a flat series through the middle", () => {
    expect(sparklinePath([4, 4, 4], 10, 20)).toBe("M0 10 L5 10 L10 10");
  });
});
