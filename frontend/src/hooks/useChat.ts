"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { api as defaultApi, type Api } from "@/lib/api";
import type { ChatActions, ChatMessage } from "@/lib/types";

export function hasActions(a: ChatActions | null | undefined): a is ChatActions {
  return !!a && ((a.trades?.length ?? 0) > 0 || (a.watchlist_changes?.length ?? 0) > 0);
}

let localSeq = 0;
const localId = (prefix: string) => `${prefix}-${Date.now()}-${++localSeq}`;

/**
 * Chat state: restores history on mount, sends messages, and reports executed actions
 * through `onActions` so the caller can refetch portfolio / watchlist.
 */
export function useChat(opts: {
  onActions?: (actions: ChatActions) => void;
  client?: Pick<Api, "chat" | "chatHistory">;
}) {
  const client = opts.client ?? defaultApi;
  const [messages, setMessages] = useState<ChatMessage[]>([]);
  const [loading, setLoading] = useState(false);
  const onActionsRef = useRef(opts.onActions);
  useEffect(() => {
    onActionsRef.current = opts.onActions;
  }, [opts.onActions]);

  useEffect(() => {
    let cancelled = false;
    client
      .chatHistory()
      .then((history) => {
        // Keep anything typed before history arrived after the restored messages.
        if (!cancelled) setMessages((current) => [...history, ...current]);
      })
      .catch(() => {});
    return () => {
      cancelled = true;
    };
  }, [client]);

  const send = useCallback(
    async (raw: string) => {
      const text = raw.trim();
      if (!text || loading) return;
      const now = new Date().toISOString();
      setMessages((m) => [
        ...m,
        { id: localId("user"), role: "user", content: text, actions: null, created_at: now },
      ]);
      setLoading(true);
      try {
        const res = await client.chat(text);
        const actions: ChatActions = {
          trades: res.actions?.trades ?? [],
          watchlist_changes: res.actions?.watchlist_changes ?? [],
        };
        setMessages((m) => [
          ...m,
          { id: res.id, role: "assistant", content: res.message, actions, created_at: res.created_at },
        ]);
        if (hasActions(actions)) onActionsRef.current?.(actions);
      } catch (e) {
        setMessages((m) => [
          ...m,
          {
            id: localId("system"),
            role: "system",
            content: e instanceof Error ? e.message : String(e),
            actions: null,
            created_at: new Date().toISOString(),
          },
        ]);
      } finally {
        setLoading(false);
      }
    },
    [client, loading],
  );

  return { messages, loading, send };
}
