"use client";

import {
  AreaSeries,
  LineStyle,
  createChart,
  type IChartApi,
  type IPriceLine,
  type ISeriesApi,
  type UTCTimestamp,
} from "lightweight-charts";
import { useEffect, useMemo, useRef } from "react";
import { useFlash } from "@/hooks/useFlash";
import { toChartSeries } from "@/lib/chartData";
import { COLORS, baseChartOptions } from "@/lib/chartTheme";
import { fmtPct, fmtPrice, fmtQty, fmtSigned, fmtSignedUsd, tone, toneClass } from "@/lib/format";
import type { LivePosition } from "@/lib/portfolio";
import type { PricePoint, PriceUpdate } from "@/lib/types";

function Stat({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex flex-col leading-tight">
      <span className="text-[11px] text-faint">{label}</span>
      <span className="text-[12px] text-fg">{children}</span>
    </div>
  );
}

export function MainChart({
  ticker,
  points,
  quote,
  position,
}: {
  ticker: string | null;
  points: PricePoint[];
  quote: PriceUpdate | undefined;
  position: LivePosition | undefined;
}) {
  const containerRef = useRef<HTMLDivElement>(null);
  const chartRef = useRef<IChartApi | null>(null);
  const seriesRef = useRef<ISeriesApi<"Area"> | null>(null);
  const loadedRef = useRef<{ ticker: string | null; lastTime: number }>({ ticker: null, lastTime: -Infinity });
  const linesRef = useRef<IPriceLine[]>([]);

  useEffect(() => {
    const el = containerRef.current;
    if (!el) return;
    // The chart always shows the whole session since page load (fitContent on every update),
    // so autoscale covers every point; panning/zooming would just be undone each tick.
    const chart = createChart(el, { ...baseChartOptions(), handleScroll: false, handleScale: false });
    const series = chart.addSeries(AreaSeries, {
      lineColor: COLORS.blue,
      lineWidth: 2,
      topColor: "rgba(32, 157, 215, 0.28)",
      bottomColor: "rgba(32, 157, 215, 0.02)",
      priceLineColor: COLORS.blue,
      crosshairMarkerBorderColor: COLORS.blue,
      crosshairMarkerBackgroundColor: COLORS.ink,
    });
    chartRef.current = chart;
    seriesRef.current = series;
    return () => {
      chart.remove();
      chartRef.current = null;
      seriesRef.current = null;
      linesRef.current = [];
      loadedRef.current = { ticker: null, lastTime: -Infinity };
    };
  }, []);

  // Full reload on ticker change (or a reset history); incremental updates otherwise.
  useEffect(() => {
    const series = seriesRef.current;
    const chart = chartRef.current;
    if (!series || !chart) return;
    const data = toChartSeries(points.map((p) => ({ time: p.time, value: p.price })));
    const loaded = loadedRef.current;
    const last = data[data.length - 1];
    if (loaded.ticker !== ticker || !last || last.time < loaded.lastTime) {
      series.setData(data.map((d) => ({ time: d.time as UTCTimestamp, value: d.value })));
      chart.timeScale().fitContent();
      loadedRef.current = { ticker, lastTime: last ? last.time : -Infinity };
      return;
    }
    for (const d of data) {
      if (d.time >= loaded.lastTime) series.update({ time: d.time as UTCTimestamp, value: d.value });
    }
    chart.timeScale().fitContent();
    loadedRef.current = { ticker, lastTime: last.time };
  }, [ticker, points]);

  // Reference lines: session open and, when held, the average cost.
  const reference = quote?.reference_price;
  const avgCost = position?.avg_cost;
  useEffect(() => {
    const series = seriesRef.current;
    if (!series) return;
    for (const line of linesRef.current) series.removePriceLine(line);
    linesRef.current = [];
    if (reference) {
      linesRef.current.push(
        series.createPriceLine({
          price: reference,
          color: COLORS.faint,
          lineStyle: LineStyle.Dashed,
          lineWidth: 1,
          axisLabelVisible: false,
          title: "Open",
        }),
      );
    }
    if (avgCost) {
      linesRef.current.push(
        series.createPriceLine({
          price: avgCost,
          color: COLORS.accent,
          lineStyle: LineStyle.Dotted,
          lineWidth: 1,
          axisLabelVisible: true,
          title: "Avg cost",
        }),
      );
    }
  }, [reference, avgCost, ticker]);

  const flash = useFlash(quote?.price);
  const { high, low } = useMemo(() => {
    let hi = -Infinity;
    let lo = Infinity;
    for (const p of points) {
      if (p.price > hi) hi = p.price;
      if (p.price < lo) lo = p.price;
    }
    return { high: Number.isFinite(hi) ? hi : null, low: Number.isFinite(lo) ? lo : null };
  }, [points]);
  const dayTone = tone(quote?.day_change);

  return (
    <section className="flex min-h-0 min-w-0 flex-1 flex-col border border-line bg-panel">
      <div className="flex shrink-0 flex-wrap items-end gap-x-6 gap-y-1 border-b border-line px-3 py-2">
        <div className="flex items-baseline gap-3">
          <span data-testid="selected-ticker" className="text-[24px] font-bold leading-none tracking-tight text-accent">
            {ticker ?? "—"}
          </span>
          <span className={`price-cell ${flash} px-1 text-[24px] font-semibold leading-none text-fg`}>
            {fmtPrice(quote?.price)}
          </span>
          <span className={`text-[13px] font-medium ${toneClass[dayTone]}`}>
            {quote ? `${fmtSigned(quote.day_change)} ${fmtPct(quote.day_change_percent)}` : ""}
          </span>
        </div>
        <div className="flex items-end gap-5">
          <Stat label="Open">{fmtPrice(quote?.reference_price)}</Stat>
          <Stat label="High">{fmtPrice(high)}</Stat>
          <Stat label="Low">{fmtPrice(low)}</Stat>
          {position ? (
            <>
              <Stat label="Holding">{fmtQty(position.quantity)} sh</Stat>
              <Stat label="Position P&L">
                <span className={toneClass[tone(position.unrealized_pnl)]}>
                  {fmtSignedUsd(position.unrealized_pnl)}
                </span>
              </Stat>
            </>
          ) : null}
        </div>
      </div>
      <div className="relative min-h-0 flex-1">
        <div ref={containerRef} data-testid="main-chart" className="absolute inset-0" />
        {points.length < 2 ? (
          <div className="pointer-events-none absolute inset-0 flex items-center justify-center text-[12px] text-faint">
            {ticker ? `Charting ${ticker} from the live stream…` : "Select a symbol from the watchlist"}
          </div>
        ) : null}
      </div>
    </section>
  );
}
