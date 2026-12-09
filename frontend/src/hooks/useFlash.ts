"use client";

import { useEffect, useState } from "react";

export type FlashClass = "" | "flash-up" | "flash-down";
export const FLASH_MS = 500;

/**
 * Returns `flash-up` / `flash-down` for `duration` ms after `price` rises / falls,
 * then "". The first value (and transitions to or from null) never flash.
 */
export function useFlash(price: number | null | undefined, duration: number = FLASH_MS): FlashClass {
  const [state, setState] = useState<{ price: number | null | undefined; flash: FlashClass; seq: number }>(
    { price, flash: "", seq: 0 },
  );

  // Derive the flash during render when the price changes (no effect round-trip).
  if (price !== state.price) {
    let flash = state.flash;
    if (typeof price === "number" && typeof state.price === "number" && price !== state.price) {
      flash = price > state.price ? "flash-up" : "flash-down";
    }
    setState({ price, flash, seq: state.seq + 1 });
  }

  const { flash, seq } = state;
  useEffect(() => {
    if (!flash) return;
    const t = setTimeout(() => setState((s) => (s.seq === seq ? { ...s, flash: "" } : s)), duration);
    return () => clearTimeout(t);
  }, [flash, seq, duration]);

  return flash;
}
