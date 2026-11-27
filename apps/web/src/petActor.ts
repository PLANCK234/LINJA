import { useCallback, useEffect, useRef, useState } from "react";
import { api, type PetGrowth } from "./api";
import type { PetId } from "./petKinds";
import { Life, type Context, type Feeling } from "./petLife";
import { motion as motionOf, type MotionId } from "./petMotions";

/* What the pet window and the companion page share: one motion at a time, chosen by petLife.ts,
 * and telling the backend which ones have now been seen. */

export type Act = { id: MotionId; side: 1 | -1; take: number };

export function contextOf(growth: PetGrowth | undefined, character: PetId, hush = false): Context {
  return {
    character,
    feeling: (growth?.emotion.id ?? "calm") as Feeling,
    learned: growth?.learned ?? [],
    learns: growth?.learns ?? {},
    seen: growth?.motions ?? [],
    hush,
    at: new Date(),
  };
}

/** Collects the motions she has just shown and reports the new ones together. */
export function useSeen(known: readonly string[] | undefined): (id: MotionId | null) => void {
  const waiting = useRef(new Set<string>());
  const told = useRef(new Set<string>());
  const timer = useRef(0);
  const before = useRef(known);
  before.current = known;
  const tell = useCallback(() => {
    window.clearTimeout(timer.current);
    const ids = [...waiting.current];
    waiting.current.clear();
    if (ids.length) api.petMotions(ids).catch(() => ids.forEach((x) => told.current.delete(x)));
  }, []);
  useEffect(() => {
    return tell; // leaving the page does not lose the last ones
  }, [tell]);
  return useCallback(
    (id: MotionId | null) => {
      if (!id || !before.current || before.current.includes(id) || told.current.has(id)) return;
      told.current.add(id);
      waiting.current.add(id);
      window.clearTimeout(timer.current);
      timer.current = window.setTimeout(tell, 1200);
    },
    [tell],
  );
}

/** Her motions on a page: ``answer`` a cue, ``perform`` one, and something of her own now and then. */
export function useActor(growth: PetGrowth | undefined, character: PetId, lively = true) {
  const [act, setAct] = useState<Act | null>(null);
  const life = useRef(new Life());
  const timer = useRef(0);
  const take = useRef(0);
  const now = useRef({ growth, character });
  now.current = { growth, character };
  const seen = useSeen(growth?.motions);

  const perform = useCallback(
    (id: MotionId) => {
      window.clearTimeout(timer.current);
      take.current += 1;
      setAct({ id, side: Math.random() < 0.5 ? 1 : -1, take: take.current });
      life.current.did(id, new Date());
      seen(id);
      const m = motionOf(id);
      timer.current = window.setTimeout(() => setAct(null), (m.loop ? Math.min(m.secs, 4) : m.secs) * 1000);
    },
    [seen],
  );
  const answer = useCallback(
    (cue: string) => {
      const id = life.current.choose(cue, contextOf(now.current.growth, now.current.character));
      if (id) perform(id);
    },
    [perform],
  );
  const busy = useRef(false);
  busy.current = act !== null;
  useEffect(() => {
    if (!lively) return undefined;
    let next = 0;
    const something = () => {
      const c = contextOf(now.current.growth, now.current.character);
      if (!busy.current && !document.hidden && now.current.growth) {
        const own = life.current.idle(c);
        if (own) perform(own.id);
      }
      next = window.setTimeout(something, life.current.pace(c));
    };
    next = window.setTimeout(something, 5000);
    return () => window.clearTimeout(next);
  }, [lively, perform]);
  useEffect(() => {
    return () => window.clearTimeout(timer.current);
  }, []);
  return { act, perform, answer };
}

/** Blinking, for pages that show her. */
export function useBlink(): boolean {
  const [blink, setBlink] = useState(false);
  useEffect(() => {
    let timer = 0;
    const shut = () => {
      setBlink(true);
      timer = window.setTimeout(open, 130);
    };
    const open = () => {
      setBlink(false);
      timer = window.setTimeout(shut, 2600 + Math.random() * 3900);
    };
    timer = window.setTimeout(shut, 2500);
    return () => window.clearTimeout(timer);
  }, []);
  return blink;
}
