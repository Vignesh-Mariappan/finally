import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { Header } from "@/components/Header";
import { computeLivePortfolio } from "@/lib/portfolio";
import { portfolio, position, update } from "./fixtures";

describe("Header", () => {
  it("shows the live total value, cash and connection status", () => {
    const live = computeLivePortfolio(portfolio(8100, [position("AAPL", 10, 190, 190)]), {
      AAPL: update("AAPL", 195, 1),
    });
    render(<Header live={live} status="connected" chatOpen onToggleChat={() => {}} />);
    expect(screen.getByTestId("header-total-value")).toHaveTextContent("$10,050.00");
    expect(screen.getByTestId("header-cash")).toHaveTextContent("$8,100.00");
    expect(screen.getByTestId("connection-status")).toHaveAttribute("data-status", "connected");
  });

  it("renders placeholders before the portfolio loads", () => {
    render(<Header live={null} status="disconnected" chatOpen={false} onToggleChat={() => {}} />);
    expect(screen.getByTestId("header-total-value")).toHaveTextContent("—");
    expect(screen.getByTestId("connection-status")).toHaveAttribute("data-status", "disconnected");
  });
});
