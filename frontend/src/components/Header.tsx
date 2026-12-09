import { fmtPct, fmtSignedUsd, fmtUsd, tone, toneClass } from "@/lib/format";
import type { LivePortfolio } from "@/lib/portfolio";
import type { ConnectionStatus } from "@/lib/types";

const STATUS_LABEL: Record<ConnectionStatus, string> = {
  connected: "Live",
  reconnecting: "Reconnecting",
  disconnected: "Offline",
};

const STATUS_DOT: Record<ConnectionStatus, string> = {
  connected: "bg-up live-pulse",
  reconnecting: "bg-accent",
  disconnected: "bg-down",
};

function Metric({
  label,
  children,
  testId,
}: {
  label: string;
  children: React.ReactNode;
  testId?: string;
}) {
  return (
    <div className="flex min-w-0 flex-col justify-center leading-tight">
      <span className="text-[11px] text-faint">{label}</span>
      <span data-testid={testId} className="truncate text-[15px] font-medium text-fg">
        {children}
      </span>
    </div>
  );
}

export function Header({
  live,
  status,
  chatOpen,
  onToggleChat,
}: {
  live: LivePortfolio | null;
  status: ConnectionStatus;
  chatOpen: boolean;
  onToggleChat: () => void;
}) {
  const pnlTone = tone(live?.unrealizedPnl);
  return (
    <header className="flex h-12 shrink-0 items-center gap-6 border-b border-line bg-ink px-3">
      <div className="flex items-center gap-2 pr-1">
        <svg width="18" height="18" viewBox="0 0 18 18" aria-hidden="true">
          <rect x="1" y="10" width="3.5" height="7" fill="#209dd7" />
          <rect x="7.25" y="5" width="3.5" height="12" fill="#ecad0a" />
          <rect x="13.5" y="1" width="3.5" height="16" fill="#753991" />
        </svg>
        <span className="text-[16px] font-semibold tracking-tight text-fg">FinAlly</span>
      </div>

      <div className="flex min-w-0 items-center gap-6 border-l border-line pl-5">
        <div className="flex flex-col justify-center leading-tight">
          <span className="text-[11px] text-faint">Portfolio value</span>
          <span
            data-testid="header-total-value"
            className="text-[20px] font-semibold tracking-tight text-accent"
          >
            {live ? fmtUsd(live.totalValue) : "—"}
          </span>
        </div>
        <Metric label="Cash" testId="header-cash">
          {live ? fmtUsd(live.cash) : "—"}
        </Metric>
        <div className="hidden sm:block">
          <Metric label="Invested">{live ? fmtUsd(live.positionsValue) : "—"}</Metric>
        </div>
        <div className="hidden md:block">
          <Metric label="Unrealized P&L">
            <span className={toneClass[pnlTone]}>
              {live ? `${fmtSignedUsd(live.unrealizedPnl)} ${fmtPct(live.unrealizedPnlPct)}` : "—"}
            </span>
          </Metric>
        </div>
      </div>

      <div className="ml-auto flex items-center gap-3">
        <div
          data-testid="connection-status"
          data-status={status}
          role="status"
          aria-label={`Price stream ${STATUS_LABEL[status].toLowerCase()}`}
          className="flex items-center gap-2 text-[12px] text-dim"
        >
          <span className={`inline-block h-2 w-2 rounded-full ${STATUS_DOT[status]}`} />
          <span>{STATUS_LABEL[status]}</span>
        </div>
        <button
          type="button"
          onClick={onToggleChat}
          aria-pressed={chatOpen}
          className={`h-7 border px-2.5 text-[12px] font-medium transition-colors ${
            chatOpen
              ? "border-purple bg-purple/20 text-fg"
              : "border-line-strong text-dim hover:border-purple hover:text-fg"
          }`}
        >
          {chatOpen ? "Hide assistant" : "Ask assistant"}
        </button>
      </div>
    </header>
  );
}
