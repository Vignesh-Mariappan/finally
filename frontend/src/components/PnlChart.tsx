"use client";

import { BaselineSeries, createChart, type IChartApi, type ISeriesApi, type UTCTimestamp } from "lightweight-charts";
import { useEffect, useMemo, useRef } from "react";
import { isoToUnix, toChartSeries } from "@/lib/chartData";
import { COLORS, baseChartOptions } from "@/lib/chartTheme";
import { fmtPct, fmtSignedUsd, tone, toneClass } from "@/lib/format";
import type { Snapshot } from "@/lib/types";
import { Panel } from "./Panel";

/** Portfolio value over time from snapshots, with the live total as the newest point. */
export function PnlChart({
  snapshots,
  liveTotal,
  now,
  className = "",
}: {
  snapshots: Snapshot[] | null;
  liveTotal: number | null;
  /** Current time (ms) */
  now: number;
  className?: string;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Baseline"> | null>(null);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    const chart = createChart(el, {
      ...baseChartOptions(),
      handleScroll: false,
      handleScale: false,
    });
    seriesRef.current = chart.addSeries(BaselineSeries, {
      lineWidth: 2,
      topLineColor: COLORS.up,
      topFillColor1: "rgba(47, 191, 138, 0.25)",
      topFillColor2: "rgba(47, 191, 138, 0.02)",
      bottomLineColor: COLORS.down,
      bottomFillColor1: "rgba(240, 96, 93, 0.02)",
      bottomFillColor2: "rgba(240, 96, 93, 0.25)",
      priceLineVisible: false,
    });
    chartRef.current = chart;
    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
    };
  }, []);

  const base = snapshots && snapshots.length > 0 ? snapshots[0].total_value : null;

  // Refresh the live point at most every few seconds so the line doesn't jitter.
  const liveBucket = liveTotal === null ? null : Math.round(liveTotal * 100) / 100;
  const nowBucket = Math.floor(now / 5000);
  const data = useMemo(() => {
    const pts = (snapshots ?? []).map((s) => ({ time: isoToUnix(s.recorded_at), value: s.total_value }));
    if (liveBucket !== null && pts.length > 0) {
      const lastSnap = pts[pts.length - 1].time;
      pts.push({ time: Math.max(nowBucket * 5, lastSnap), value: liveBucket });
    }
    return toChartSeries(pts);
  }, [snapshots, liveBucket, nowBucket]);

  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    if (base !== null) series.applyOptions({ baseValue: { type: "price", price: base } });
    series.setData(data.map((d) => ({ time: d.time as UTCTimestamp, value: d.value })));
    chartRef.current?.timeScale().fitContent();
  }, [data, base]);

  const last = data.length > 0 ? data[data.length - 1].value : null;
  const change = base !== null && last !== null ? last - base : null;
  const changePct = change !== null && base ? (change / base) * 100 : null;

  return (
    <Panel
      title="Portfolio value"
      aside={
        change !== null ? (
          <span className={toneClass[tone(change)]}>
            {fmtSignedUsd(change)} {fmtPct(changePct)} since first snapshot
          </span>
        ) : null
      }
      className={className}
    >
      <div ref={containerRef} data-testid="pnl-chart" className="absolute inset-0" />
      {data.length < 2 ? (
        <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-[12px] text-faint">
          {snapshots === null ? "Loading history…" : "Value is recorded every 30 seconds; the line fills in as you trade."}
        </div>
      ) : null}
    </Panel>
  );
}
