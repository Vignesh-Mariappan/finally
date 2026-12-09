import { describe, expect, it } from "vitest";
import { deriveConnectionStatus } from "@/lib/connection";

describe("deriveConnectionStatus", () => {
  it("is connected whenever the stream is open and the market is not unhealthy", () => {
    expect(deriveConnectionStatus({ stream: "open", marketHealthy: true })).toBe("connected");
    // Unknown health (not yet fetched / fetch failed) does not downgrade the dot.
    expect(deriveConnectionStatus({ stream: "open", marketHealthy: null })).toBe("connected");
  });

  it("is reconnecting while connecting", () => {
    expect(deriveConnectionStatus({ stream: "connecting", marketHealthy: true })).toBe("reconnecting");
    expect(deriveConnectionStatus({ stream: "connecting", marketHealthy: null })).toBe("reconnecting");
  });

  it("is disconnected when closed", () => {
    expect(deriveConnectionStatus({ stream: "closed", marketHealthy: true })).toBe("disconnected");
  });

  it("is disconnected when the market source is unhealthy, even with the stream open", () => {
    expect(deriveConnectionStatus({ stream: "open", marketHealthy: false })).toBe("disconnected");
    expect(deriveConnectionStatus({ stream: "connecting", marketHealthy: false })).toBe("disconnected");
  });
});
