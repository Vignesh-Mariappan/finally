import { act, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { Watchlist, quoteFor } from "@/components/Watchlist";
import type { PriceUpdate } from "@/lib/types";
import { update, watchItem } from "./fixtures";

function setup(prices: Record<string, PriceUpdate> = {}, overrides: Partial<Parameters<typeof Watchlist>[0]> = {}) {
  const props = {
    items: [watchItem("AAPL", 190), watchItem("MSFT", 410)],
    prices,
    history: {},
    streamStarted: Object.keys(prices).length > 0,
    selected: "AAPL",
    onSelect: vi.fn(),
    onAdd: vi.fn().mockResolvedValue(null),
    onRemove: vi.fn().mockResolvedValue(null),
    ...overrides,
  };
  const utils = render(<Watchlist {...props} />);
  return { ...utils, props };
}

describe("quoteFor", () => {
  it("prefers the live price", () => {
    expect(quoteFor(watchItem("AAPL", 190), update("AAPL", 191, 1, { day_change_percent: 0.5 }), true)).toEqual({
      price: 191,
      dayChangePercent: 0.5,
    });
  });
  it("uses the REST snapshot before the stream starts", () => {
    expect(quoteFor(watchItem("AAPL", 190), undefined, false)).toEqual({ price: 190, dayChangePercent: 1.5 });
  });
  it("shows no price for a ticker the stream no longer tracks", () => {
    expect(quoteFor(watchItem("AAPL", 190), undefined, true)).toEqual({ price: null, dayChangePercent: null });
  });
});

describe("Watchlist", () => {
  it("renders a row per ticker with prices", () => {
    setup({ AAPL: update("AAPL", 191.25, 1), MSFT: update("MSFT", 411, 1) });
    expect(screen.getByTestId("watchlist-row-AAPL")).toBeInTheDocument();
    expect(screen.getByTestId("watchlist-price-AAPL")).toHaveTextContent("191.25");
    expect(screen.getByTestId("watchlist-price-MSFT")).toHaveTextContent("411.00");
  });

  it("flashes a price cell when the live price changes", () => {
    vi.useFakeTimers();
    const { rerender, props } = setup({ AAPL: update("AAPL", 191, 1) });
    rerender(<Watchlist {...props} prices={{ AAPL: update("AAPL", 192, 2) }} />);
    expect(screen.getByTestId("watchlist-price-AAPL")).toHaveClass("flash-up");
    act(() => vi.advanceTimersByTime(500));
    expect(screen.getByTestId("watchlist-price-AAPL")).not.toHaveClass("flash-up");
    vi.useRealTimers();
  });

  it("adds a ticker from the input (upper-cased) and clears it", async () => {
    const { props } = setup();
    const input = screen.getByTestId("watchlist-add-input");
    await userEvent.type(input, "pypl");
    expect(input).toHaveValue("PYPL");
    await userEvent.click(screen.getByTestId("watchlist-add-button"));
    expect(props.onAdd).toHaveBeenCalledWith("PYPL");
    expect(input).toHaveValue("");
  });

  it("shows the error when adding fails and keeps the input", async () => {
    setup({}, { onAdd: vi.fn().mockResolvedValue("AAPL is already in the watchlist") });
    const input = screen.getByTestId("watchlist-add-input");
    await userEvent.type(input, "AAPL{Enter}");
    expect(await screen.findByRole("alert")).toHaveTextContent("AAPL is already in the watchlist");
    expect(input).toHaveValue("AAPL");
  });

  it("removes a ticker without selecting it", async () => {
    const { props } = setup();
    await userEvent.click(screen.getByTestId("watchlist-remove-MSFT"));
    expect(props.onRemove).toHaveBeenCalledWith("MSFT");
    expect(props.onSelect).not.toHaveBeenCalled();
  });

  it("selects a ticker on row click", async () => {
    const { props } = setup();
    await userEvent.click(screen.getByTestId("watchlist-row-MSFT"));
    expect(props.onSelect).toHaveBeenCalledWith("MSFT");
  });
});
