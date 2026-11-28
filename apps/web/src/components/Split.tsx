import { useCallback, useRef, useState, type CSSProperties, type ReactNode } from "react";
import { t } from "../i18n";

/* Columns the student resizes by dragging the line between them, like VS Code (DESIGN 课程
 * 工作台, owner 2026-11-23). The side columns have a width in pixels, the middle one takes
 * the rest; widths are remembered per viewer (a convenience: lost storage just means the
 * defaults). Double-click a line to go back to the default. */

export type SideWidths = { left: number; right?: number };

function load(key: string, defaults: SideWidths): SideWidths {
  try {
    const raw = window.localStorage.getItem(key);
    if (raw) return { ...defaults, ...(JSON.parse(raw) as SideWidths) };
  } catch {
    // storage can be unavailable
  }
  return defaults;
}

export function Split({
  storeKey,
  defaults,
  min = 180,
  className,
  left,
  middle,
  right,
  folded = false,
  onUnfold,
  unfoldLabel,
}: {
  storeKey: string;
  defaults: SideWidths;
  min?: number;
  className: string;
  left: ReactNode;
  middle: ReactNode;
  right?: ReactNode;
  /** The left column folded to a narrow strip; clicking the strip calls ``onUnfold``. */
  folded?: boolean;
  onUnfold?: () => void;
  unfoldLabel?: string;
}) {
  const [w, setW] = useState<SideWidths>(() => load(storeKey, defaults));
  const [dragging, setDragging] = useState(false);
  const root = useRef<HTMLDivElement>(null);

  const save = useCallback(
    (next: SideWidths) => {
      try {
        window.localStorage.setItem(storeKey, JSON.stringify(next));
      } catch {
        // keep the widths for this session only
      }
    },
    [storeKey],
  );

  const drag = (side: "left" | "right") => (e: React.PointerEvent<HTMLDivElement>) => {
    if (e.button !== 0) return;
    e.preventDefault();
    const box = root.current?.getBoundingClientRect();
    if (!box) return;
    const handle = e.currentTarget;
    handle.setPointerCapture(e.pointerId);
    setDragging(true);
    let latest = w;
    const move = (ev: PointerEvent) => {
      // The middle column keeps at least `min` too.
      const other = side === "left" ? (latest.right ?? 0) : latest.left;
      const room = box.width - other - min;
      const raw = side === "left" ? ev.clientX - box.left : box.right - ev.clientX;
      latest = { ...latest, [side]: Math.round(Math.max(min, Math.min(room, raw))) };
      setW(latest);
    };
    const up = () => {
      handle.removeEventListener("pointermove", move);
      handle.removeEventListener("pointerup", up);
      handle.removeEventListener("pointercancel", up);
      setDragging(false);
      save(latest);
    };
    handle.addEventListener("pointermove", move);
    handle.addEventListener("pointerup", up);
    handle.addEventListener("pointercancel", up);
  };
  const reset = (side: "left" | "right") => () => {
    const next = { ...w, [side]: defaults[side] };
    setW(next);
    save(next);
  };
  const nudge = (side: "left" | "right") => (e: React.KeyboardEvent) => {
    const step = e.key === "ArrowLeft" ? -16 : e.key === "ArrowRight" ? 16 : 0;
    if (!step) return;
    e.preventDefault();
    const delta = side === "left" ? step : -step;
    const next = { ...w, [side]: Math.max(min, (w[side] ?? min) + delta) };
    setW(next);
    save(next);
  };

  const style = { "--split-left": folded ? "var(--split-folded)" : `${w.left}px`, "--split-right": `${w.right ?? 0}px` } as CSSProperties;
  return (
    <div
      ref={root}
      className={`split ${right ? "split-3" : "split-2"} ${className}${dragging ? " is-resizing" : ""}${folded ? " is-left-folded" : ""}`}
      style={style}
    >
      {folded ? (
        <button className="split-unfold" type="button" onClick={onUnfold} aria-label={unfoldLabel} title={unfoldLabel}>
          <span className="fold-triangle is-closed" aria-hidden="true" />
        </button>
      ) : (
        left
      )}
      <div
        className="split-gutter"
        role="separator"
        aria-orientation="vertical"
        aria-label={t("split.resize")}
        tabIndex={0}
        title={t("split.hint")}
        onPointerDown={drag("left")}
        onDoubleClick={reset("left")}
        onKeyDown={nudge("left")}
      />
      {middle}
      {right && (
        <>
          <div
            className="split-gutter"
            role="separator"
            aria-orientation="vertical"
            aria-label={t("split.resize")}
            tabIndex={0}
            title={t("split.hint")}
            onPointerDown={drag("right")}
            onDoubleClick={reset("right")}
            onKeyDown={nudge("right")}
          />
          {right}
        </>
      )}
    </div>
  );
}
