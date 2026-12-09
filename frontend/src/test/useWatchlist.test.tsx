import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { useWatchlist } from "@/hooks/useWatchlist";
import { ApiError } from "@/lib/api";
import { watchItem } from "./fixtures";

function client() {
  return {
    watchlist: vi.fn().mockResolvedValue([watchItem("AAPL"), watchItem("MSFT")]),
    addTicker: vi.fn().mockImplementation(async (t: string) => watchItem(t)),
    removeTicker: vi.fn().mockResolvedValue(undefined),
  };
}

describe("useWatchlist", () => {
  it("loads the watchlist", async () => {
    const c = client();
    const { result } = renderHook(() => useWatchlist(c));
    await waitFor(() => expect(result.current.items?.map((i) => i.ticker)).toEqual(["AAPL", "MSFT"]));
  });

  it("adds an upper-cased, trimmed ticker and appends it", async () => {
    const c = client();
    const { result } = renderHook(() => useWatchlist(c));
    await waitFor(() => expect(result.current.items).not.toBeNull());
    let err: string | null = "x";
    await act(async () => {
      err = await result.current.add("  pypl ");
    });
    expect(err).toBeNull();
    expect(c.addTicker).toHaveBeenCalledWith("PYPL");
    expect(result.current.items?.map((i) => i.ticker)).toEqual(["AAPL", "MSFT", "PYPL"]);
  });

  it("returns the server detail when adding fails", async () => {
    const c = client();
    c.addTicker.mockRejectedValueOnce(new ApiError("AAPL is already in the watchlist", 409));
    const { result } = renderHook(() => useWatchlist(c));
    await waitFor(() => expect(result.current.items).not.toBeNull());
    let err: string | null = null;
    await act(async () => {
      err = await result.current.add("AAPL");
    });
    expect(err).toBe("AAPL is already in the watchlist");
    expect(result.current.items).toHaveLength(2);
  });

  it("rejects an empty ticker without calling the API", async () => {
    const c = client();
    const { result } = renderHook(() => useWatchlist(c));
    let err: string | null = null;
    await act(async () => {
      err = await result.current.add("   ");
    });
    expect(err).toBe("Enter a ticker symbol");
    expect(c.addTicker).not.toHaveBeenCalled();
  });

  it("removes a ticker", async () => {
    const c = client();
    const { result } = renderHook(() => useWatchlist(c));
    await waitFor(() => expect(result.current.items).not.toBeNull());
    await act(async () => {
      await result.current.remove("AAPL");
    });
    expect(c.removeTicker).toHaveBeenCalledWith("AAPL");
    expect(result.current.items?.map((i) => i.ticker)).toEqual(["MSFT"]);
  });

  it("keeps the ticker when removal fails", async () => {
    const c = client();
    c.removeTicker.mockRejectedValueOnce(new ApiError("AAPL is not in the watchlist", 404));
    const { result } = renderHook(() => useWatchlist(c));
    await waitFor(() => expect(result.current.items).not.toBeNull());
    let err: string | null = null;
    await act(async () => {
      err = await result.current.remove("AAPL");
    });
    expect(err).toBe("AAPL is not in the watchlist");
    expect(result.current.items).toHaveLength(2);
  });
});
