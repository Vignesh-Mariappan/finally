"use client";

import { useCallback, useMemo, useState } from "react";
import { useChat } from "@/hooks/useChat";
import { useNow, usePolling } from "@/hooks/usePolling";
import { usePriceStream } from "@/hooks/usePriceStream";
import { useWatchlist } from "@/hooks/useWatchlist";
import { ApiError, api } from "@/lib/api";
import { deriveConnectionStatus } from "@/lib/connection";
import { computeLivePortfolio } from "@/lib/portfolio";
import type { ChatActions, PricePoint, Side } from "@/lib/types";
import { ChatPanel } from "./ChatPanel";
import { Header } from "./Header";
import { Heatmap } from "./Heatmap";
import { MainChart } from "./MainChart";
import { PnlChart } from "./PnlChart";
import { PositionsTable } from "./PositionsTable";
import { TradeBar, type TradeResult } from "./TradeBar";
import { Watchlist } from "./Watchlist";

const PORTFOLIO_REFRESH_MS = 15_000;
const HISTORY_REFRESH_MS = 30_000;
const HEALTH_REFRESH_MS = 15_000;
const NO_POINTS: PricePoint[] = [];

export function Terminal() {
  const stream = usePriceStream();
  const now = useNow(1000);
  const portfolio = usePolling(api.portfolio, PORTFOLIO_REFRESH_MS);
  const snapshots = usePolling(api.history, HISTORY_REFRESH_MS);
  const health = usePolling(api.health, HEALTH_REFRESH_MS);
  const watchlist = useWatchlist();

  const [chatOpen, setChatOpen] = useState(true);
  const [pickedTicker, setPickedTicker] = useState<string | null>(null);
  const [tradeTicker, setTradeTicker] = useState<string | null>(null);

  const selected = pickedTicker ?? watchlist.items?.[0]?.ticker ?? null;
  const select = useCallback((t: string) => {
    setPickedTicker(t);
    setTradeTicker(t);
  }, []);

  const live = useMemo(
    () => (portfolio.data ? computeLivePortfolio(portfolio.data, stream.prices) : null),
    [portfolio.data, stream.prices],
  );

  const status = deriveConnectionStatus({
    stream: stream.stream,
    marketHealthy: health.data ? health.data.market.healthy : null,
  });

  const { refresh: refreshPortfolio, set: setPortfolio } = portfolio;
  const { refresh: refreshSnapshots } = snapshots;
  const { refresh: refreshWatchlist } = watchlist;

  const trade = useCallback(
    async (ticker: string, quantity: number, side: Side): Promise<TradeResult> => {
      try {
        const res = await api.trade(ticker, quantity, side);
        setPortfolio(res.portfolio);
        void refreshSnapshots();
        return { ok: true, trade: res.trade };
      } catch (e) {
        return { ok: false, error: e instanceof ApiError || e instanceof Error ? e.message : String(e) };
      }
    },
    [setPortfolio, refreshSnapshots],
  );

  const onChatActions = useCallback(
    (actions: ChatActions) => {
      if (actions.trades.length > 0) {
        void refreshPortfolio();
        void refreshSnapshots();
      }
      if (actions.watchlist_changes.length > 0) void refreshWatchlist();
    },
    [refreshPortfolio, refreshSnapshots, refreshWatchlist],
  );
  const chat = useChat({ onActions: onChatActions });

  const selectedPosition = live?.positions.find((p) => p.ticker === selected);
  const selectedQuote = selected ? stream.prices[selected] : undefined;
  const tradeSymbol = tradeTicker ?? selected ?? "";
  const tradeQuote = stream.prices[tradeSymbol.trim().toUpperCase()];

  return (
    <div className="flex min-h-dvh flex-col lg:h-dvh lg:min-h-0">
      <Header
        live={live}
        status={status}
        chatOpen={chatOpen}
        onToggleChat={() => setChatOpen((o) => !o)}
      />
      <main
        className={`grid flex-1 grid-cols-1 gap-1 p-1 md:grid-cols-[280px_minmax(0,1fr)] lg:min-h-0 lg:overflow-hidden ${
          chatOpen
            ? "lg:grid-cols-[288px_minmax(0,1fr)_320px] 2xl:grid-cols-[300px_minmax(0,1fr)_380px]"
            : "lg:grid-cols-[288px_minmax(0,1fr)] 2xl:grid-cols-[300px_minmax(0,1fr)]"
        }`}
      >
        <Watchlist
          items={watchlist.items}
          prices={stream.prices}
          history={stream.history}
          streamStarted={stream.lastEventAt !== null}
          selected={selected}
          onSelect={select}
          onAdd={watchlist.add}
          onRemove={watchlist.remove}
          className="h-[440px] md:h-auto md:max-lg:max-h-[calc(100dvh-3.5rem)] md:max-lg:sticky md:max-lg:top-1"
        />

        <div className="flex min-h-0 min-w-0 flex-col gap-1">
          <div className="flex h-[440px] min-h-0 flex-col lg:h-auto lg:flex-[1.35]">
            <MainChart
              ticker={selected}
              points={(selected && stream.history[selected]) || NO_POINTS}
              quote={selectedQuote}
              position={selectedPosition}
            />
            <TradeBar
              ticker={tradeSymbol}
              onTickerChange={setTradeTicker}
              onTrade={trade}
              lastPrice={tradeQuote?.price ?? null}
            />
          </div>
          <div className="grid min-h-0 grid-cols-1 gap-1 sm:grid-cols-2 lg:flex-1">
            <Heatmap
              positions={live?.positions ?? []}
              selected={selected}
              onSelect={select}
              className="h-[240px] lg:h-auto"
            />
            <PnlChart
              snapshots={snapshots.data}
              liveTotal={live?.totalValue ?? null}
              now={now}
              className="h-[240px] lg:h-auto"
            />
          </div>
          <PositionsTable
            positions={live?.positions ?? null}
            selected={selected}
            onSelect={select}
            className="min-h-[180px] lg:min-h-0 lg:flex-[0.9]"
          />
        </div>

        {chatOpen ? (
          <ChatPanel
            messages={chat.messages}
            loading={chat.loading}
            onSend={chat.send}
            onClose={() => setChatOpen(false)}
            className="h-[560px] md:col-span-2 lg:col-span-1 lg:h-auto"
          />
        ) : null}
      </main>
    </div>
  );
}
