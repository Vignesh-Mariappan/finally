"use client";

import { useState, type FormEvent } from "react";
import { fmtPrice, fmtQty } from "@/lib/format";
import type { Side, Trade } from "@/lib/types";

export type TradeResult = { ok: true; trade: Trade } | { ok: false; error: string };

export function TradeBar({
  ticker,
  onTickerChange,
  onTrade,
  lastPrice,
}: {
  ticker: string;
  onTickerChange: (t: string) => void;
  onTrade: (ticker: string, quantity: number, side: Side) => Promise<TradeResult>;
  lastPrice: number | null;
}) {
  const [qty, setQty] = useState("");
  const [busy, setBusy] = useState<Side | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [filled, setFilled] = useState<Trade | null>(null);

  const submit = async (side: Side, e?: FormEvent) => {
    e?.preventDefault();
    const symbol = ticker.trim().toUpperCase();
    const quantity = Number(qty);
    setFilled(null);
    if (!symbol) return setError("Enter a ticker symbol");
    if (!qty.trim() || !Number.isFinite(quantity) || quantity <= 0) {
      return setError("Enter a quantity greater than 0");
    }
    setBusy(side);
    setError(null);
    const res = await onTrade(symbol, quantity, side);
    setBusy(null);
    if (res.ok) setFilled(res.trade);
    else setError(res.error);
  };

  const estimate = lastPrice !== null && Number(qty) > 0 ? lastPrice * Number(qty) : null;

  return (
    <form
      onSubmit={(e) => submit("buy", e)}
      className="flex shrink-0 flex-wrap items-center gap-2 border border-t-0 border-line bg-panel px-2.5 py-2"
      aria-label="Place a market order"
    >
      <span className="text-[12px] text-dim">Market order</span>
      <input
        data-testid="trade-ticker-input"
        value={ticker}
        onChange={(e) => {
          onTickerChange(e.target.value.toUpperCase());
          setError(null);
        }}
        aria-label="Ticker"
        placeholder="Ticker"
        maxLength={10}
        autoComplete="off"
        spellCheck={false}
        className="h-8 w-24 border border-line bg-ink px-2 text-[13px] font-semibold text-accent placeholder:font-normal placeholder:text-faint focus:border-blue focus:outline-none"
      />
      <input
        data-testid="trade-quantity-input"
        value={qty}
        onChange={(e) => {
          setQty(e.target.value);
          setError(null);
        }}
        aria-label="Quantity"
        placeholder="Shares"
        inputMode="decimal"
        type="number"
        min="0"
        step="any"
        className="h-8 w-24 border border-line bg-ink px-2 text-[13px] text-fg placeholder:text-faint focus:border-blue focus:outline-none [appearance:textfield] [&::-webkit-inner-spin-button]:appearance-none [&::-webkit-outer-spin-button]:appearance-none"
      />
      <button
        type="submit"
        data-testid="trade-buy-button"
        disabled={busy !== null}
        className="h-8 min-w-16 bg-purple px-4 text-[13px] font-semibold text-white hover:bg-purple-hover disabled:opacity-50"
      >
        {busy === "buy" ? "Buying…" : "Buy"}
      </button>
      <button
        type="button"
        data-testid="trade-sell-button"
        disabled={busy !== null}
        onClick={() => submit("sell")}
        className="h-8 min-w-16 border border-purple px-4 text-[13px] font-semibold text-fg hover:bg-purple/25 disabled:opacity-50"
      >
        {busy === "sell" ? "Selling…" : "Sell"}
      </button>
      <span className="text-[12px] text-faint">
        {estimate !== null ? `≈ $${fmtPrice(estimate)} at ${fmtPrice(lastPrice)}` : ""}
      </span>
      <div className="ml-auto min-w-0 text-[12px]" aria-live="polite">
        {error ? (
          <span data-testid="trade-error" role="alert" className="text-down">
            {error}
          </span>
        ) : filled ? (
          <span data-testid="trade-confirmation" className="text-up">
            {filled.side === "buy" ? "Bought" : "Sold"} {fmtQty(filled.quantity)} {filled.ticker} at $
            {fmtPrice(filled.price)}
          </span>
        ) : null}
      </div>
    </form>
  );
}
