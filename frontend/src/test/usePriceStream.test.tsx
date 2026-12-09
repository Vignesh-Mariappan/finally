import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { REOPEN_DELAY_MS, usePriceStream } from "@/hooks/usePriceStream";
import { update } from "./fixtures";

class FakeEventSource {
  static CONNECTING = 0;
  static OPEN = 1;
  static CLOSED = 2;
  static instances: FakeEventSource[] = [];
  readyState = FakeEventSource.CONNECTING;
  onopen: (() => void) | null = null;
  onmessage: ((e: { data: string }) => void) | null = null;
  onerror: (() => void) | null = null;
  closed = false;
  constructor(public url: string) {
    FakeEventSource.instances.push(this);
  }
  close() {
    this.closed = true;
    this.readyState = FakeEventSource.CLOSED;
  }
  open() {
    this.readyState = FakeEventSource.OPEN;
    this.onopen?.();
  }
  emit(data: unknown) {
    this.onmessage?.({ data: typeof data === "string" ? data : JSON.stringify(data) });
  }
  fail(closed: boolean) {
    this.readyState = closed ? FakeEventSource.CLOSED : FakeEventSource.CONNECTING;
    this.onerror?.();
  }
}

describe("usePriceStream", () => {
  beforeEach(() => {
    FakeEventSource.instances = [];
    vi.stubGlobal("EventSource", FakeEventSource);
    vi.useFakeTimers();
  });
  afterEach(() => {
    vi.useRealTimers();
    vi.unstubAllGlobals();
  });

  it("opens exactly one EventSource on the price stream", () => {
    renderHook(() => usePriceStream());
    expect(FakeEventSource.instances).toHaveLength(1);
    expect(FakeEventSource.instances[0].url).toBe("/api/stream/prices");
  });

  it("folds events into prices and history and tracks stream state", () => {
    const { result } = renderHook(() => usePriceStream());
    const es = FakeEventSource.instances[0];
    expect(result.current.stream).toBe("connecting");
    act(() => es.open());
    expect(result.current.stream).toBe("open");
    act(() => es.emit({ AAPL: update("AAPL", 190, 1), MSFT: update("MSFT", 400, 1) }));
    act(() => es.emit({ AAPL: update("AAPL", 191, 2) }));
    expect(result.current.prices.AAPL.price).toBe(191);
    expect(result.current.prices.MSFT).toBeUndefined();
    expect(result.current.history.AAPL.map((p) => p.price)).toEqual([190, 191]);
    expect(result.current.lastEventAt).not.toBeNull();
  });

  it("ignores malformed events", () => {
    const { result } = renderHook(() => usePriceStream());
    act(() => FakeEventSource.instances[0].emit("garbage"));
    expect(result.current.prices).toEqual({});
    expect(result.current.lastEventAt).toBeNull();
  });

  it("reports reconnecting while the browser retries", () => {
    const { result } = renderHook(() => usePriceStream());
    const es = FakeEventSource.instances[0];
    act(() => es.open());
    act(() => es.fail(false));
    expect(result.current.stream).toBe("connecting");
    expect(FakeEventSource.instances).toHaveLength(1);
  });

  it("reopens the stream itself after a fatal close", () => {
    const { result } = renderHook(() => usePriceStream());
    act(() => FakeEventSource.instances[0].fail(true));
    expect(result.current.stream).toBe("closed");
    act(() => vi.advanceTimersByTime(REOPEN_DELAY_MS));
    expect(FakeEventSource.instances).toHaveLength(2);
  });

  it("closes the stream on unmount", () => {
    const { unmount } = renderHook(() => usePriceStream());
    unmount();
    expect(FakeEventSource.instances[0].closed).toBe(true);
  });
});
