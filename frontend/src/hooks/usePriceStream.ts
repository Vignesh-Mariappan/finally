"use client";

import { useEffect, useState } from "react";
import type { StreamState } from "@/lib/connection";
import { applyPriceEvent, initialPriceState, parsePriceEvent, type PriceState } from "@/lib/prices";

export const STREAM_URL = "/api/stream/prices";
/** Delay before reopening a stream the browser gave up on (EventSource only auto-retries some failures). */
export const REOPEN_DELAY_MS = 3000;

export interface PriceStream extends PriceState {
  stream: StreamState;
}

/** One EventSource on the price stream, folded into prices + per-ticker history. */
export function usePriceStream(url: string = STREAM_URL): PriceStream {
  const [state, setState] = useState<PriceState>(initialPriceState);
  const [stream, setStream] = useState<StreamState>("connecting");

  useEffect(() => {
    if (typeof EventSource === "undefined") return;
    let es: EventSource | null = null;
    let reopenTimer: ReturnType<typeof setTimeout> | null = null;
    let disposed = false;

    const open = () => {
      if (disposed) return;
      es = new EventSource(url);
      es.onopen = () => setStream("open");
      es.onmessage = (ev: MessageEvent<string>) => {
        const event = parsePriceEvent(ev.data);
        if (!event) return;
        setStream("open");
        setState((s) => applyPriceEvent(s, event, Date.now()));
      };
      es.onerror = () => {
        if (!es) return;
        if (es.readyState === EventSource.CLOSED) {
          // The browser will not retry (e.g. a non-200 response): reopen ourselves.
          setStream("closed");
          es.close();
          es = null;
          reopenTimer = setTimeout(open, REOPEN_DELAY_MS);
        } else {
          setStream("connecting");
        }
      };
    };

    open();
    return () => {
      disposed = true;
      if (reopenTimer) clearTimeout(reopenTimer);
      es?.close();
    };
  }, [url]);

  return { ...state, stream };
}
