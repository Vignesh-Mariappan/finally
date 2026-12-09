import { act, renderHook } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { FLASH_MS, useFlash } from "@/hooks/useFlash";

describe("useFlash", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("does not flash on the first value", () => {
    const { result } = renderHook(({ p }) => useFlash(p), { initialProps: { p: 100 as number | null } });
    expect(result.current).toBe("");
  });

  it("flashes up on an uptick and clears after ~500ms", () => {
    const { result, rerender } = renderHook(({ p }) => useFlash(p), { initialProps: { p: 100 } });
    rerender({ p: 101 });
    expect(result.current).toBe("flash-up");
    act(() => vi.advanceTimersByTime(FLASH_MS - 1));
    expect(result.current).toBe("flash-up");
    act(() => vi.advanceTimersByTime(1));
    expect(result.current).toBe("");
  });

  it("flashes down on a downtick", () => {
    const { result, rerender } = renderHook(({ p }) => useFlash(p), { initialProps: { p: 100 } });
    rerender({ p: 99.5 });
    expect(result.current).toBe("flash-down");
  });

  it("restarts the timer on consecutive changes and follows the latest direction", () => {
    const { result, rerender } = renderHook(({ p }) => useFlash(p), { initialProps: { p: 100 } });
    rerender({ p: 101 });
    act(() => vi.advanceTimersByTime(300));
    rerender({ p: 100.5 });
    expect(result.current).toBe("flash-down");
    act(() => vi.advanceTimersByTime(300));
    expect(result.current).toBe("flash-down");
    act(() => vi.advanceTimersByTime(200));
    expect(result.current).toBe("");
  });

  it("does not flash when the price is unchanged or arrives from null", () => {
    const { result, rerender } = renderHook(({ p }) => useFlash(p), {
      initialProps: { p: null as number | null },
    });
    rerender({ p: 100 });
    expect(result.current).toBe("");
    rerender({ p: 100 });
    expect(result.current).toBe("");
  });
});
