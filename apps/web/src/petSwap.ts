import { useEffect, useRef, useState } from "react";

/* Switching pets (DESIGN 五只桌宠与形态, 2026-11-27): the one going shrinks and fades, then the one
 * coming pops in. The old look is kept while it leaves, so nothing jumps or flashes empty. */

export const SWAP_OUT_MS = 200;
export const SWAP_IN_MS = 350;

export type SwapPhase = "" | "out" | "in";

export function useSwap<T>(value: T, key: string): { shown: T; phase: SwapPhase } {
  const [swap, setSwap] = useState<{ shown: T; phase: SwapPhase } | null>(null);
  const lastKey = useRef(key);
  const latest = useRef(value);
  latest.current = value;
  // The look before the key changed: on the render with the new key, the effect has not run yet.
  const steady = useRef(value);
  if (key === lastKey.current && swap === null) steady.current = value;
  const timers = useRef<number[]>([]);

  useEffect(() => {
    if (key === lastKey.current) return;
    lastKey.current = key;
    timers.current.forEach((id) => window.clearTimeout(id));
    if (window.matchMedia?.("(prefers-reduced-motion: reduce)").matches) {
      setSwap(null);
      return;
    }
    setSwap({ shown: steady.current, phase: "out" });
    timers.current = [
      window.setTimeout(() => setSwap({ shown: latest.current, phase: "in" }), SWAP_OUT_MS),
      window.setTimeout(() => setSwap(null), SWAP_OUT_MS + SWAP_IN_MS),
    ];
  }, [key]);
  useEffect(() => () => timers.current.forEach((id) => window.clearTimeout(id)), []);

  if (swap === null) return { shown: value, phase: "" };
  return swap.phase === "in" ? { shown: value, phase: "in" } : swap;
}
