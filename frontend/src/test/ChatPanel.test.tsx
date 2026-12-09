import { fireEvent, render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import { ChatPanel, actionViews, describeTrade, describeWatchlistChange } from "@/components/ChatPanel";
import type { ChatMessage } from "@/lib/types";

const messages: ChatMessage[] = [
  { id: "1", role: "user", content: "Buy 5 AAPL and add PYPL", actions: null, created_at: "" },
  {
    id: "2",
    role: "assistant",
    content: "Done.",
    created_at: "",
    actions: {
      trades: [{ ticker: "AAPL", side: "buy", quantity: 5, status: "executed", price: 190.5, error: null }],
      watchlist_changes: [
        { ticker: "PYPL", action: "add", status: "failed", error: "PYPL is already in the watchlist" },
      ],
    },
  },
];

describe("action descriptions", () => {
  it("describes executed and failed trades", () => {
    expect(describeTrade({ ticker: "AAPL", side: "buy", quantity: 5, status: "executed", price: 190.5 })).toBe(
      "Bought 5 AAPL at $190.50",
    );
    expect(
      describeTrade({ ticker: "TSLA", side: "sell", quantity: 2, status: "failed", error: "Insufficient shares" }),
    ).toBe("Sell 2 TSLA failed: Insufficient shares");
  });

  it("describes watchlist changes", () => {
    expect(describeWatchlistChange({ ticker: "PYPL", action: "add", status: "executed" })).toBe(
      "Added PYPL to watchlist",
    );
    expect(describeWatchlistChange({ ticker: "PYPL", action: "remove", status: "executed" })).toBe(
      "Removed PYPL from watchlist",
    );
    expect(describeWatchlistChange({ ticker: "PYPL", action: "remove", status: "failed", error: "nope" })).toBe(
      "Remove PYPL failed: nope",
    );
  });

  it("lists trades then watchlist changes", () => {
    expect(actionViews(messages[1].actions).map((a) => a.status)).toEqual(["executed", "failed"]);
    expect(actionViews(null)).toEqual([]);
  });
});

describe("ChatPanel", () => {
  it("renders messages with roles and inline action confirmations", () => {
    render(<ChatPanel messages={messages} loading={false} onSend={() => {}} />);
    const rendered = screen.getAllByTestId("chat-message");
    expect(rendered.map((m) => m.getAttribute("data-role"))).toEqual(["user", "assistant"]);
    const actions = screen.getAllByTestId("chat-action");
    expect(actions.map((a) => a.getAttribute("data-status"))).toEqual(["executed", "failed"]);
    expect(actions[0]).toHaveTextContent("Bought 5 AAPL at $190.50");
    expect(actions[1]).toHaveTextContent("PYPL is already in the watchlist");
    expect(screen.queryByTestId("chat-loading")).not.toBeInTheDocument();
  });

  it("shows the loading indicator and disables sending while waiting", async () => {
    render(<ChatPanel messages={messages} loading onSend={() => {}} />);
    expect(screen.getByTestId("chat-loading")).toBeInTheDocument();
    await userEvent.type(screen.getByTestId("chat-input"), "hello");
    expect(screen.getByTestId("chat-send-button")).toBeDisabled();
  });

  it("sends with the button and clears the input", async () => {
    const onSend = vi.fn();
    render(<ChatPanel messages={[]} loading={false} onSend={onSend} />);
    const input = screen.getByTestId("chat-input");
    await userEvent.type(input, "How am I doing?");
    await userEvent.click(screen.getByTestId("chat-send-button"));
    expect(onSend).toHaveBeenCalledWith("How am I doing?");
    expect(input).toHaveValue("");
  });

  it("sends on Enter but not Shift+Enter", () => {
    const onSend = vi.fn();
    render(<ChatPanel messages={[]} loading={false} onSend={onSend} />);
    const input = screen.getByTestId("chat-input");
    fireEvent.change(input, { target: { value: "Buy 1 NVDA" } });
    fireEvent.keyDown(input, { key: "Enter", shiftKey: true });
    expect(onSend).not.toHaveBeenCalled();
    fireEvent.keyDown(input, { key: "Enter" });
    expect(onSend).toHaveBeenCalledWith("Buy 1 NVDA");
  });

  it("offers suggestions when empty", async () => {
    const onSend = vi.fn();
    render(<ChatPanel messages={[]} loading={false} onSend={onSend} />);
    await userEvent.click(screen.getByRole("button", { name: "Buy 5 AAPL" }));
    expect(onSend).toHaveBeenCalledWith("Buy 5 AAPL");
  });

  it("renders error messages as system messages", () => {
    render(
      <ChatPanel
        messages={[{ id: "e", role: "system", content: "AI assistant is not configured", actions: null, created_at: "" }]}
        loading={false}
        onSend={() => {}}
      />,
    );
    expect(screen.getByTestId("chat-message")).toHaveAttribute("data-role", "system");
  });
});
