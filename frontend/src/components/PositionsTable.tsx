import { fmtPct, fmtPrice, fmtQty, fmtSignedUsd, fmtUsd, tone, toneClass } from "@/lib/format";
import type { LivePosition } from "@/lib/portfolio";
import { Panel } from "./Panel";

const COLS = ["Symbol", "Qty", "Avg cost", "Last", "Value", "Unrealized P&L", "Return", "Weight"];

export function PositionsTable({
  positions,
  selected,
  onSelect,
  className = "",
}: {
  positions: LivePosition[] | null;
  selected: string | null;
  onSelect: (ticker: string) => void;
  className?: string;
}) {
  return (
    <Panel
      title="Positions"
      aside={positions && positions.length > 0 ? <span>{positions.length} open</span> : null}
      className={className}
      bodyClassName="overflow-auto"
    >
      <table data-testid="positions-table" className="w-full min-w-[560px] border-collapse text-[12px]">
        <thead className="sticky top-0 z-10 bg-panel">
          <tr className="text-faint">
            {COLS.map((c, i) => (
              <th
                key={c}
                scope="col"
                className={`border-b border-line px-2.5 py-1 font-normal ${i === 0 ? "text-left" : "text-right"}`}
              >
                {c}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {positions === null ? (
            <tr>
              <td colSpan={COLS.length} className="px-2.5 py-3 text-faint">
                Loading positions…
              </td>
            </tr>
          ) : positions.length === 0 ? (
            <tr>
              <td colSpan={COLS.length} className="px-2.5 py-3 text-dim">
                No open positions. Place a market order above or ask the assistant to buy something.
              </td>
            </tr>
          ) : (
            positions.map((p) => {
              const t = toneClass[tone(p.unrealized_pnl)];
              return (
                <tr
                  key={p.ticker}
                  data-testid={`position-row-${p.ticker}`}
                  onClick={() => onSelect(p.ticker)}
                  className={`cursor-pointer border-b border-line/60 hover:bg-raised ${
                    selected === p.ticker ? "bg-raised" : ""
                  }`}
                >
                  <td className="px-2.5 py-1.5 text-left font-semibold text-fg">{p.ticker}</td>
                  <td className="px-2.5 py-1.5 text-right">{fmtQty(p.quantity)}</td>
                  <td className="px-2.5 py-1.5 text-right text-dim">{fmtPrice(p.avg_cost)}</td>
                  <td className="px-2.5 py-1.5 text-right">{fmtPrice(p.live_price)}</td>
                  <td className="px-2.5 py-1.5 text-right">{fmtUsd(p.market_value)}</td>
                  <td className={`px-2.5 py-1.5 text-right ${t}`}>{fmtSignedUsd(p.unrealized_pnl)}</td>
                  <td className={`px-2.5 py-1.5 text-right ${t}`}>{fmtPct(p.unrealized_pnl_pct)}</td>
                  <td className="px-2.5 py-1.5 text-right text-dim">{(p.weight * 100).toFixed(1)}%</td>
                </tr>
              );
            })
          )}
        </tbody>
      </table>
    </Panel>
  );
}
