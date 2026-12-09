import { sparklinePath } from "@/lib/sparkline";

/** Inline SVG sparkline; colored by direction of the visible window. */
export function Sparkline({
  values,
  width = 64,
  height = 20,
}: {
  values: number[];
  width?: number;
  height?: number;
}) {
  const d = sparklinePath(values, width, height, 2);
  const first = values[0];
  const last = values[values.length - 1];
  const color = last > first ? "var(--color-up)" : last < first ? "var(--color-down)" : "var(--color-dim)";
  return (
    <svg width={width} height={height} viewBox={`0 0 ${width} ${height}`} aria-hidden="true" className="block">
      {d ? (
        <path d={d} fill="none" stroke={color} strokeWidth={1.25} strokeLinejoin="round" strokeLinecap="round" />
      ) : (
        <line
          x1={0}
          x2={width}
          y1={height / 2}
          y2={height / 2}
          stroke="var(--color-line-strong)"
          strokeDasharray="2 3"
        />
      )}
    </svg>
  );
}
