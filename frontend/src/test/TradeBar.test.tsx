import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { TradeBar, type TradeResult } from "@/components/TradeBar";

function Harness({ onTrade }: { onTrade: (t: string, q: number, s: "buy" | "sell") => Promise<TradeResult> }) {
  const [ticker, setTicker] = useState("AAPL");
  return <TradeBar ticker={ticker} onTickerChange={setTicker} onTrade={onTrade} lastPrice={190} />;
}

const filled = (side: "buy" | "sell"): TradeResult => ({
  ok: true,
  trade: { id: "t", ticker: "AAPL", side, quantity: 10, price: 190.5, executed_at: "" },
});

describe("TradeBar", () => {
  it("buys and confirms the fill", async () => {
    const onTrade = vi.fn().mockResolvedValue(filled("buy"));
    render(<Harness onTrade={onTrade} />);
    await userEvent.type(screen.getByTestId("trade-quantity-input"), "10");
    await userEvent.click(screen.getByTestId("trade-buy-button"));
    expect(onTrade).toHaveBeenCalledWith("AAPL", 10, "buy");
    expect(await screen.findByTestId("trade-confirmation")).toHaveTextContent("Bought 10 AAPL at $190.50");
  });

  it("sells with the ticker typed in the input", async () => {
    const onTrade = vi.fn().mockResolvedValue(filled("sell"));
    render(<Harness onTrade={onTrade} />);
    const ticker = screen.getByTestId("trade-ticker-input");
    await userEvent.clear(ticker);
    await userEvent.type(ticker, "tsla");
    await userEvent.type(screen.getByTestId("trade-quantity-input"), "2.5");
    await userEvent.click(screen.getByTestId("trade-sell-button"));
    expect(onTrade).toHaveBeenCalledWith("TSLA", 2.5, "sell");
  });

  it("shows the server detail inline on failure", async () => {
    const onTrade = vi.fn().mockResolvedValue({ ok: false, error: "Insufficient cash: need $1,905.00, have $100.00" });
    render(<Harness onTrade={onTrade} />);
    await userEvent.type(screen.getByTestId("trade-quantity-input"), "10");
    await userEvent.click(screen.getByTestId("trade-buy-button"));
    expect(await screen.findByTestId("trade-error")).toHaveTextContent("Insufficient cash");
  });

  it("validates quantity before calling the API", async () => {
    const onTrade = vi.fn();
    render(<Harness onTrade={onTrade} />);
    await userEvent.click(screen.getByTestId("trade-buy-button"));
    expect(screen.getByTestId("trade-error")).toHaveTextContent("Enter a quantity greater than 0");
    expect(onTrade).not.toHaveBeenCalled();
  });
});
