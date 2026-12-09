"use client";

import { useState, type FormEvent } from "react";
import { useFlash } from "@/hooks/useFlash";
import { fmtPct, fmtPrice, tone, toneClass } from "@/lib/format";
import type { PricePoint, PriceUpdate, WatchlistItem } from "@/lib/types";
import { Panel } from "./Panel";
import { Sparkline } from "./Sparkline";

export const SPARKLINE_POINTS = 90;

export interface WatchlistQuote {
  price: number | null;
  dayChangePercent: number | null;
}

/**
 * Quote for a watchlist row: the SSE price once the stream has delivered anything
 * (a ticker missing from the stream is untracked → no price), else the REST snapshot.
 */
export function quoteFor(
  item: WatchlistItem,
  live: PriceUpdate | undefined,
  streamStarted: boolean,
): WatchlistQuote {
  if (live) return { price: live.price, dayChangePercent: live.day_change_percent };
  if (streamStarted) return { price: null, dayChangePercent: null };
  return { price: item.price, dayChangePercent: item.day_change_percent };
}

function WatchlistRow({
  ticker,
  quote,
  history,
  selected,
  onSelect,
  onRemove,
}: {
  ticker: string;
  quote: WatchlistQuote;
  history: PricePoint[] | undefined;
  selected: boolean;
  onSelect: (t: string) => void;
  onRemove: (t: string) => void;
}) {
  const flash = useFlash(quote.price);
  const values = (history ?? []).slice(-SPARKLINE_POINTS).map((p) => p.price);
  const dayTone = tone(quote.dayChangePercent);
  return (
    <li
      data-testid={`watchlist-row-${ticker}`}
      aria-current={selected ? "true" : undefined}
      onClick={() => onSelect(ticker)}
      className={`group relative grid cursor-pointer grid-cols-[3.75rem_1fr_4.75rem_3.75rem_1.25rem] items-center gap-1.5 border-b border-line/60 py-1.5 pl-2.5 pr-1 hover:bg-raised ${
        selected ? "bg-raised" : ""
      }`}
    >
      {selected ? <span className="absolute inset-y-0 left-0 w-[2px] bg-accent" aria-hidden="true" /> : null}
      <button
        type="button"
        onClick={(e) => {
          e.stopPropagation();
          onSelect(ticker);
        }}
        className={`truncate text-left text-[13px] font-semibold ${selected ? "text-accent" : "text-fg"}`}
      >
        {ticker}
      </button>
      <Sparkline values={values} width={64} height={20} />
      <span
        data-testid={`watchlist-price-${ticker}`}
        className={`price-cell ${flash} px-1 text-right text-[13px] font-medium text-fg`}
      >
        {fmtPrice(quote.price)}
      </span>
      <span className={`text-right text-[12px] ${toneClass[dayTone]}`}>{fmtPct(quote.dayChangePercent)}</span>
      <button
        type="button"
        data-testid={`watchlist-remove-${ticker}`}
        aria-label={`Remove ${ticker} from watchlist`}
        onClick={(e) => {
          e.stopPropagation();
          onRemove(ticker);
        }}
        className="flex h-5 w-5 items-center justify-center text-faint opacity-40 hover:text-down group-hover:opacity-100 focus-visible:opacity-100"
      >
        <svg width="9" height="9" viewBox="0 0 10 10" aria-hidden="true">
          <path d="M1 1l8 8M9 1L1 9" stroke="currentColor" strokeWidth="1.4" />
        </svg>
      </button>
    </li>
  );
}

export function Watchlist({
  items,
  prices,
  history,
  streamStarted,
  selected,
  onSelect,
  onAdd,
  onRemove,
  className = "",
}: {
  items: WatchlistItem[] | null;
  prices: Record<string, PriceUpdate>;
  history: Record<string, PricePoint[]>;
  streamStarted: boolean;
  selected: string | null;
  onSelect: (ticker: string) => void;
  onAdd: (ticker: string) => Promise<string | null>;
  onRemove: (ticker: string) => Promise<string | null>;
  className?: string;
}) {
  const [draft, setDraft] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (!draft.trim() || busy) return;
    setBusy(true);
    const err = await onAdd(draft);
    setBusy(false);
    setError(err);
    if (!err) setDraft("");
  };

  const remove = async (ticker: string) => {
    setError(await onRemove(ticker));
  };

  return (
    <Panel
      title="Watchlist"
      aside={items ? <span>{items.length} symbols</span> : null}
      className={className}
      bodyClassName="flex flex-col"
      testId="watchlist"
    >
      <form onSubmit={submit} className="flex shrink-0 gap-1 border-b border-line p-1.5">
        <input
          data-testid="watchlist-add-input"
          value={draft}
          onChange={(e) => {
            setDraft(e.target.value.toUpperCase());
            if (error) setError(null);
          }}
          placeholder="Add symbol, e.g. PYPL"
          aria-label="Ticker to add"
          maxLength={10}
          autoComplete="off"
          spellCheck={false}
          className="h-7 min-w-0 flex-1 border border-line bg-ink px-2 text-[12px] text-fg placeholder:text-faint focus:border-blue focus:outline-none"
        />
        <button
          type="submit"
          data-testid="watchlist-add-button"
          disabled={busy || !draft.trim()}
          className="h-7 border border-line-strong px-2.5 text-[12px] font-medium text-fg hover:border-blue hover:text-blue disabled:opacity-40 disabled:hover:border-line-strong disabled:hover:text-fg"
        >
          Add
        </button>
      </form>
      {error ? (
        <p role="alert" className="shrink-0 border-b border-line bg-down/10 px-2.5 py-1 text-[11px] text-down">
          {error}
        </p>
      ) : null}
      <div className="grid shrink-0 grid-cols-[3.75rem_1fr_4.75rem_3.75rem_1.25rem] gap-1.5 border-b border-line py-1 pl-2.5 pr-1 text-[11px] text-faint">
        <span>Symbol</span>
        <span>Trend</span>
        <span className="text-right">Last</span>
        <span className="text-right">Day</span>
        <span />
      </div>
      <ul className="min-h-0 flex-1 overflow-y-auto">
        {items === null ? (
          <li className="px-2.5 py-3 text-[12px] text-faint">Loading watchlist…</li>
        ) : items.length === 0 ? (
          <li className="px-2.5 py-3 text-[12px] text-dim">Your watchlist is empty. Add a symbol above.</li>
        ) : (
          items.map((item) => (
            <WatchlistRow
              key={item.ticker}
              ticker={item.ticker}
              quote={quoteFor(item, prices[item.ticker], streamStarted)}
              history={history[item.ticker]}
              selected={selected === item.ticker}
              onSelect={onSelect}
              onRemove={remove}
            />
          ))
        )}
      </ul>
      <p className="shrink-0 border-t border-line px-2.5 py-1 text-[10px] text-faint">
        Charts by{" "}
        <a
          href="https://www.tradingview.com/lightweight-charts/"
          target="_blank"
          rel="noreferrer"
          className="underline decoration-line-strong underline-offset-2 hover:text-dim"
        >
          TradingView Lightweight Charts
        </a>
      </p>
    </Panel>
  );
}
