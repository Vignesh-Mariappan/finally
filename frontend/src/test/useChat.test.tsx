import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import { hasActions, useChat } from "@/hooks/useChat";
import { ApiError } from "@/lib/api";
import type { ChatMessage, ChatResponse } from "@/lib/types";

const history: ChatMessage[] = [
  { id: "1", role: "user", content: "hi", actions: null, created_at: "2026-12-08T10:00:00Z" },
  {
    id: "2",
    role: "assistant",
    content: "hello",
    actions: { trades: [], watchlist_changes: [] },
    created_at: "2026-12-08T10:00:01Z",
  },
];

function reply(actions: ChatResponse["actions"]): ChatResponse {
  return { id: "r1", role: "assistant", created_at: "2026-12-08T10:01:00Z", message: "Done", actions };
}

describe("useChat", () => {
  it("restores history on mount", async () => {
    const client = { chatHistory: vi.fn().mockResolvedValue(history), chat: vi.fn() };
    const { result } = renderHook(() => useChat({ client }));
    await waitFor(() => expect(result.current.messages).toHaveLength(2));
    expect(result.current.messages[1].content).toBe("hello");
  });

  it("shows the user message, a loading state, then the reply; reports actions", async () => {
    let resolve!: (r: ChatResponse) => void;
    const client = {
      chatHistory: vi.fn().mockResolvedValue([]),
      chat: vi.fn().mockImplementation(() => new Promise<ChatResponse>((r) => (resolve = r))),
    };
    const onActions = vi.fn();
    const { result } = renderHook(() => useChat({ client, onActions }));
    await waitFor(() => expect(client.chatHistory).toHaveBeenCalled());

    let pending!: Promise<void>;
    act(() => {
      pending = result.current.send("  Buy 5 AAPL ");
    });
    expect(client.chat).toHaveBeenCalledWith("Buy 5 AAPL");
    expect(result.current.loading).toBe(true);
    expect(result.current.messages.at(-1)).toMatchObject({ role: "user", content: "Buy 5 AAPL" });

    const actions = {
      trades: [{ ticker: "AAPL", side: "buy" as const, quantity: 5, status: "executed" as const, price: 190 }],
      watchlist_changes: [],
    };
    await act(async () => {
      resolve(reply(actions));
      await pending;
    });
    expect(result.current.loading).toBe(false);
    expect(result.current.messages.at(-1)).toMatchObject({ role: "assistant", content: "Done", actions });
    expect(onActions).toHaveBeenCalledWith(actions);
  });

  it("does not report empty actions", async () => {
    const client = {
      chatHistory: vi.fn().mockResolvedValue([]),
      chat: vi.fn().mockResolvedValue(reply({ trades: [], watchlist_changes: [] })),
    };
    const onActions = vi.fn();
    const { result } = renderHook(() => useChat({ client, onActions }));
    await act(async () => {
      await result.current.send("hello");
    });
    expect(onActions).not.toHaveBeenCalled();
  });

  it("shows errors (e.g. 503 not configured) as a system message", async () => {
    const client = {
      chatHistory: vi.fn().mockResolvedValue([]),
      chat: vi.fn().mockRejectedValue(new ApiError("AI assistant is not configured", 503)),
    };
    const { result } = renderHook(() => useChat({ client }));
    await act(async () => {
      await result.current.send("hello");
    });
    expect(result.current.loading).toBe(false);
    expect(result.current.messages.at(-1)).toMatchObject({
      role: "system",
      content: "AI assistant is not configured",
    });
  });

  it("ignores blank messages", async () => {
    const client = { chatHistory: vi.fn().mockResolvedValue([]), chat: vi.fn() };
    const { result } = renderHook(() => useChat({ client }));
    await act(async () => {
      await result.current.send("   ");
    });
    expect(client.chat).not.toHaveBeenCalled();
  });

  it("hasActions detects non-empty action lists", () => {
    expect(hasActions(null)).toBe(false);
    expect(hasActions({ trades: [], watchlist_changes: [] })).toBe(false);
    expect(
      hasActions({ trades: [], watchlist_changes: [{ ticker: "X", action: "add", status: "failed" }] }),
    ).toBe(true);
  });
});
