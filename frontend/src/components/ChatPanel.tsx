"use client";

import { useEffect, useRef, useState, type FormEvent, type KeyboardEvent } from "react";
import { fmtPrice, fmtQty } from "@/lib/format";
import type { ActionStatus, ChatActions, ChatMessage, TradeAction, WatchlistAction } from "@/lib/types";

export interface ActionView {
  key: string;
  status: ActionStatus;
  text: string;
}

export function describeTrade(t: TradeAction): string {
  const qty = fmtQty(t.quantity);
  if (t.status === "executed") {
    const verb = t.side === "buy" ? "Bought" : "Sold";
    return `${verb} ${qty} ${t.ticker}${t.price != null ? ` at $${fmtPrice(t.price)}` : ""}`;
  }
  return `${t.side === "buy" ? "Buy" : "Sell"} ${qty} ${t.ticker} failed${t.error ? `: ${t.error}` : ""}`;
}

export function describeWatchlistChange(w: WatchlistAction): string {
  if (w.status === "executed") {
    return w.action === "add" ? `Added ${w.ticker} to watchlist` : `Removed ${w.ticker} from watchlist`;
  }
  const verb = w.action === "add" ? "Add" : "Remove";
  return `${verb} ${w.ticker} failed${w.error ? `: ${w.error}` : ""}`;
}

export function actionViews(actions: ChatActions | null | undefined): ActionView[] {
  if (!actions) return [];
  return [
    ...(actions.trades ?? []).map((t, i) => ({ key: `t${i}`, status: t.status, text: describeTrade(t) })),
    ...(actions.watchlist_changes ?? []).map((w, i) => ({
      key: `w${i}`,
      status: w.status,
      text: describeWatchlistChange(w),
    })),
  ];
}

const SUGGESTIONS = [
  "How is my portfolio doing?",
  "Buy 5 AAPL",
  "Add PYPL to my watchlist",
  "Which position is most concentrated?",
];

function Message({ m }: { m: ChatMessage }) {
  const actions = actionViews(m.actions);
  if (m.role === "user") {
    return (
      <div data-testid="chat-message" data-role="user" className="flex justify-end">
        <p className="max-w-[85%] whitespace-pre-wrap border border-line-strong bg-raised px-2.5 py-1.5 text-[13px] text-fg">
          {m.content}
        </p>
      </div>
    );
  }
  if (m.role === "system") {
    return (
      <div data-testid="chat-message" data-role="system" role="alert" className="border-l-2 border-down pl-2.5 text-[12px] text-down">
        {m.content}
      </div>
    );
  }
  return (
    <div data-testid="chat-message" data-role="assistant" className="flex flex-col gap-1.5 border-l-2 border-blue/60 pl-2.5">
      <p className="whitespace-pre-wrap text-[13px] leading-[1.45] text-fg">{m.content}</p>
      {actions.length > 0 ? (
        <ul className="flex flex-col gap-1">
          {actions.map((a) => (
            <li
              key={a.key}
              data-testid="chat-action"
              data-status={a.status}
              className={`flex items-start gap-1.5 border px-2 py-1 text-[12px] ${
                a.status === "executed"
                  ? "border-up/40 bg-up/10 text-up"
                  : "border-down/40 bg-down/10 text-down"
              }`}
            >
              <span aria-hidden="true" className="mt-px">
                {a.status === "executed" ? "✓" : "✕"}
              </span>
              <span>{a.text}</span>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}

export function ChatPanel({
  messages,
  loading,
  onSend,
  onClose,
  className = "",
}: {
  messages: ChatMessage[];
  loading: boolean;
  onSend: (text: string) => void;
  onClose?: () => void;
  className?: string;
}) {
  const [draft, setDraft] = useState("");
  const scrollRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages.length, loading]);

  const submit = (e?: FormEvent) => {
    e?.preventDefault();
    const text = draft.trim();
    if (!text || loading) return;
    onSend(text);
    setDraft("");
  };

  const onKeyDown = (e: KeyboardEvent<HTMLTextAreaElement>) => {
    if (e.key === "Enter" && !e.shiftKey) {
      e.preventDefault();
      submit();
    }
  };

  return (
    <aside
      data-testid="chat-panel"
      aria-label="AI assistant"
      className={`flex min-h-0 flex-col border border-line bg-panel ${className}`}
    >
      <header className="flex h-7 shrink-0 items-center justify-between border-b border-line px-2.5">
        <h2 className="text-[12px] font-medium text-dim">Assistant</h2>
        {onClose ? (
          <button
            type="button"
            onClick={onClose}
            aria-label="Collapse assistant"
            className="flex h-5 w-5 items-center justify-center text-faint hover:text-fg"
          >
            <svg width="10" height="10" viewBox="0 0 10 10" aria-hidden="true">
              <path d="M3 1l4 4-4 4" stroke="currentColor" strokeWidth="1.4" fill="none" />
            </svg>
          </button>
        ) : null}
      </header>

      <div ref={scrollRef} className="flex min-h-0 flex-1 flex-col gap-3 overflow-y-auto px-2.5 py-3" aria-live="polite">
        {messages.length === 0 && !loading ? (
          <div className="flex flex-col gap-2 text-[12px] text-dim">
            <p>
              Ask about your portfolio, or tell me to trade. I can buy, sell and manage your watchlist for you.
            </p>
            <div className="flex flex-wrap gap-1.5">
              {SUGGESTIONS.map((s) => (
                <button
                  key={s}
                  type="button"
                  onClick={() => onSend(s)}
                  className="border border-line-strong px-2 py-1 text-left text-[12px] text-fg hover:border-blue hover:text-blue"
                >
                  {s}
                </button>
              ))}
            </div>
          </div>
        ) : null}
        {messages.map((m) => (
          <Message key={m.id} m={m} />
        ))}
        {loading ? (
          <div data-testid="chat-loading" role="status" className="flex items-center gap-2 pl-2.5 text-[12px] text-dim">
            <span className="flex h-3 items-end gap-[2px]" aria-hidden="true">
              {[0, 150, 300].map((d) => (
                <span key={d} className="thinking-bar h-3 w-[3px] bg-blue" style={{ animationDelay: `${d}ms` }} />
              ))}
            </span>
            Thinking…
          </div>
        ) : null}
      </div>

      <form onSubmit={submit} className="flex shrink-0 items-end gap-1.5 border-t border-line p-1.5">
        <textarea
          data-testid="chat-input"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onKeyDown={onKeyDown}
          rows={2}
          maxLength={2000}
          placeholder="Message the assistant"
          aria-label="Message the assistant"
          className="min-h-0 flex-1 resize-none border border-line bg-ink px-2 py-1.5 text-[13px] text-fg placeholder:text-faint focus:border-blue focus:outline-none"
        />
        <button
          type="submit"
          data-testid="chat-send-button"
          disabled={loading || !draft.trim()}
          className="h-[46px] bg-purple px-3 text-[13px] font-semibold text-white hover:bg-purple-hover disabled:opacity-40"
        >
          Send
        </button>
      </form>
    </aside>
  );
}
