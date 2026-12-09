"use client";

import { useEffect, useRef, useState } from "react";
import { fmtPct, fmtUsd } from "@/lib/format";
import type { LivePosition } from "@/lib/portfolio";
import { squarify } from "@/lib/treemap";
import { Panel } from "./Panel";

/** P&L % at which a cell reaches full color intensity. */
const FULL_SCALE_PCT = 5;

/** Diverging fill: green for gains, red for losses, deeper with magnitude. */
export function heatColor(pnlPct: number): string {
  const t = Math.min(Math.abs(pnlPct) / FULL_SCALE_PCT, 1);
  if (Math.abs(pnlPct) < 0.005) return "rgb(36, 45, 58)";
  const [r, g, b] = pnlPct > 0 ? [47, 191, 138] : [240, 96, 93];
  const alpha = 0.22 + 0.58 * t;
  return `rgba(${r}, ${g}, ${b}, ${alpha.toFixed(3)})`;
}

function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ w: 0, h: 0 });
  useEffect(() => {
    const el = ref.current;
    if (!el || typeof ResizeObserver === "undefined") return;
    const ro = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setSize({ w: Math.floor(width), h: Math.floor(height) });
    });
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, size] as const;
}

export function Heatmap({
  positions,
  selected,
  onSelect,
  className = "",
}: {
  positions: LivePosition[];
  selected: string | null;
  onSelect: (ticker: string) => void;
  className?: string;
}) {
  const [ref, { w, h }] = useSize<HTMLDivElement>();
  const rects = squarify(
    positions.map((p) => ({ value: p.market_value, item: p })),
    w,
    h,
  );

  return (
    <Panel title="Allocation" aside={<span>size = weight, color = P&L</span>} className={className}>
      <div ref={ref} data-testid="heatmap" className="absolute inset-1">
        {positions.length === 0 ? (
          <div className="flex h-full items-center justify-center px-4 text-center text-[12px] text-faint">
            Your holdings will appear here, sized by weight and colored by profit or loss.
          </div>
        ) : (
          rects.map(({ x, y, w: rw, h: rh, item: p }) => {
            const roomy = rw > 64 && rh > 38;
            return (
              <button
                type="button"
                key={p.ticker}
                data-testid={`heatmap-cell-${p.ticker}`}
                title={`${p.ticker}: ${fmtUsd(p.market_value)} (${(p.weight * 100).toFixed(1)}%), P&L ${fmtPct(p.unrealized_pnl_pct)}`}
                onClick={() => onSelect(p.ticker)}
                style={{
                  left: x,
                  top: y,
                  width: rw,
                  height: rh,
                  background: heatColor(p.unrealized_pnl_pct),
                }}
                className={`absolute flex flex-col items-start justify-between overflow-hidden border border-ink p-1.5 text-left transition-[filter] hover:brightness-125 ${
                  selected === p.ticker ? "outline outline-1 -outline-offset-2 outline-accent" : ""
                }`}
              >
                <span className="text-[13px] font-semibold leading-none text-white">{p.ticker}</span>
                {roomy ? (
                  <span className="text-[11px] leading-tight text-white/85">
                    {fmtPct(p.unrealized_pnl_pct)}
                    <br />
                    {(p.weight * 100).toFixed(1)}%
                  </span>
                ) : null}
              </button>
            );
          })
        )}
      </div>
    </Panel>
  );
}
