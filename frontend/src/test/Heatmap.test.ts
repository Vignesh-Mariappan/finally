import { describe, expect, it } from "vitest";
import { heatColor } from "@/components/Heatmap";

describe("heatColor", () => {
  it("is neutral near zero", () => {
    expect(heatColor(0)).toBe("rgb(36, 45, 58)");
  });
  it("is green for gains and red for losses, deeper with magnitude", () => {
    expect(heatColor(1)).toMatch(/^rgba\(47, 191, 138/);
    expect(heatColor(-1)).toMatch(/^rgba\(240, 96, 93/);
    const alpha = (c: string) => Number(c.match(/([\d.]+)\)$/)![1]);
    expect(alpha(heatColor(4))).toBeGreaterThan(alpha(heatColor(1)));
    expect(alpha(heatColor(50))).toBe(alpha(heatColor(5)));
  });
});
