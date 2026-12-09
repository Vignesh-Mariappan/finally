"use client";

import { useCallback, useState } from "react";
import { api as defaultApi, type Api } from "@/lib/api";
import type { WatchlistItem } from "@/lib/types";
import { usePolling } from "./usePolling";

/** Watchlist from /api/watchlist with add/remove. add/remove resolve to an error message or null. */
export function useWatchlist(client: Pick<Api, "watchlist" | "addTicker" | "removeTicker"> = defaultApi) {
  const { data, refresh, set } = usePolling(client.watchlist, 0);
  const [pending, setPending] = useState(false);

  const add = useCallback(
    async (raw: string): Promise<string | null> => {
      const ticker = raw.trim().toUpperCase();
      if (!ticker) return "Enter a ticker symbol";
      setPending(true);
      try {
        const item = await client.addTicker(ticker);
        set((items) => (items?.some((i) => i.ticker === item.ticker) ? items : [...(items ?? []), item]));
        return null;
      } catch (e) {
        return e instanceof Error ? e.message : String(e);
      } finally {
        setPending(false);
      }
    },
    [client, set],
  );

  const remove = useCallback(
    async (ticker: string): Promise<string | null> => {
      try {
        await client.removeTicker(ticker);
        set((items) => (items ?? []).filter((i) => i.ticker !== ticker));
        return null;
      } catch (e) {
        return e instanceof Error ? e.message : String(e);
      }
    },
    [client, set],
  );

  return { items: data as WatchlistItem[] | null, add, remove, refresh, pending };
}
