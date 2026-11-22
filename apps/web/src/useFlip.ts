import { useLayoutEffect, useRef } from "react";

const lessMotion = () => window.matchMedia("(prefers-reduced-motion: reduce)").matches;

function uiDuration(): number {
  const raw = getComputedStyle(document.documentElement).getPropertyValue("--duration-ui").trim();
  const ms = raw.endsWith("ms") ? parseFloat(raw) : raw.endsWith("s") ? parseFloat(raw) * 1000 : NaN;
  return Number.isFinite(ms) ? ms : 180;
}

/** Rows slide to where a change put them instead of jumping (DESIGN §7 丝滑), and new
 * rows fade in. Put the returned ref on the list and `data-flip={id}` on each row.
 * Positions are kept relative to the list (offsetTop), so scrolling in between does not
 * count as movement. Uses the browser's Web Animations; nothing to install. */
export function useFlip<T extends HTMLElement>(signature: unknown) {
  const ref = useRef<T>(null);
  const last = useRef(new Map<string, { x: number; y: number }>());

  useLayoutEffect(() => {
    const list = ref.current;
    if (!list) return;
    const animate = !lessMotion() && last.current.size > 0; // not on the first paint
    const duration = uiDuration();
    const next = new Map<string, { x: number; y: number }>();
    for (const row of Array.from(list.querySelectorAll<HTMLElement>(":scope > [data-flip]"))) {
      const id = row.dataset.flip ?? "";
      const pos = { x: row.offsetLeft, y: row.offsetTop };
      next.set(id, pos);
      if (!animate || duration <= 0) continue;
      const prev = last.current.get(id);
      if (prev === undefined) {
        row.animate([{ opacity: 0, transform: "translateY(4px)" }, { opacity: 1, transform: "none" }], {
          duration,
          easing: "ease-out",
        });
      } else if (prev.x !== pos.x || prev.y !== pos.y) {
        row.animate(
          [{ transform: `translate(${prev.x - pos.x}px, ${prev.y - pos.y}px)` }, { transform: "none" }],
          { duration: duration * 1.3, easing: "cubic-bezier(0.2, 0, 0, 1)" },
        );
      }
    }
    last.current = next;
  }, [signature]);

  return ref;
}
