import { describe, expect, it } from "vitest";
import { fmtPct, fmtPrice, fmtSignedUsd, fmtUsd, tone } from "@/lib/format";

describe("format", () => {
  it("formats currency and missing values", () => {
    expect(fmtUsd(10000)).toBe("$10,000.00");
    expect(fmtUsd(null)).toBe("—");
    expect(fmtSignedUsd(-3.1)).toBe("−$3.10");
    expect(fmtSignedUsd(12.4)).toBe("+$12.40");
  });
  it("formats percent values that are already in percent units", () => {
    expect(fmtPct(0.2632)).toBe("+0.26%");
    expect(fmtPct(-1.5)).toBe("−1.50%");
    expect(fmtPct(0)).toBe("0.00%");
    expect(fmtPct(-0.001)).toBe("0.00%");
    expect(fmtSignedUsd(-0.001)).toBe("$0.00");
  });
  it("formats prices", () => {
    expect(fmtPrice(1234.5)).toBe("1,234.50");
    expect(fmtPrice(0.5)).toBe("0.5000");
  });
  it("derives tone", () => {
    expect(tone(1)).toBe("up");
    expect(tone(-1)).toBe("down");
    expect(tone(0)).toBe("flat");
    expect(tone(null)).toBe("flat");
    expect(tone(-0.001)).toBe("flat");
  });
});
