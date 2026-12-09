import { describe, expect, it } from "vitest";
import { isoToUnix, toChartSeries } from "@/lib/chartData";

describe("toChartSeries", () => {
  it("sorts, floors to seconds and keeps the last value per second", () => {
    const out = toChartSeries(
      [
        { time: 12.7, value: 3 },
        { time: 10.2, value: 1 },
        { time: 10.8, value: 2 },
        { time: Number.NaN, value: 9 },
      ],
      0,
    );
    expect(out).toEqual([
      { time: 10, value: 2 },
      { time: 12, value: 3 },
    ]);
  });

  it("shifts times by the timezone offset so the chart shows local time", () => {
    // UTC+5:30 has offset -330 minutes
    expect(toChartSeries([{ time: 0, value: 1 }], -330)).toEqual([{ time: 19800, value: 1 }]);
  });

  it("parses ISO timestamps", () => {
    expect(isoToUnix("2026-12-08T10:00:00+00:00")).toBe(Date.UTC(2026, 11, 8, 10) / 1000);
  });
});
