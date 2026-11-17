import { useEffect, useRef, useState } from "react";
import { api } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";

/** The desktop pet window (loaded by the shell). It only renders what /api/pet decides
 * (ARCHITECTURE §14). The figure is a PLACEHOLDER (the app icon with a state badge):
 * the real character is the project owner's design decision (DESIGN.md §6). */
/** In the desktop shell, links ask the shell to open the Dashboard (linja://open/...);
 * the shell intercepts that navigation, so the pet page needs no IPC permissions. */
function openHref(hashHref: string): { href: string; target?: string } {
  const route = hashHref.replace(/^#/, "") || "/";
  if (document.documentElement.classList.contains("in-shell")) return { href: `linja://open${route}` };
  return { href: `#${route}`, target: "linja-dashboard" };
}

export function PetPage() {
  const focus = new URLSearchParams(window.location.hash.split("?")[1] ?? "").get("focus") === "1";
  const { data } = useData(() => api.pet(focus), [focus]);
  const [hidden, setHidden] = useState(false);
  const bubbleKey = data?.bubble?.text ?? "";

  useEffect(() => {
    setHidden(false);
    if (data?.bubble && !data.bubble.sticky) {
      const timer = window.setTimeout(() => setHidden(true), 8000); // ordinary bubbles fold after 8 s
      return () => window.clearTimeout(timer);
    }
    return undefined;
  }, [bubbleKey, data?.bubble]);

  // In the shell, press-and-move drags the pet (the shell starts the native drag on
  // linja://drag); a plain click still opens the Dashboard.
  const press = useRef<{ x: number; y: number; dragged: boolean } | null>(null);
  const inShell = document.documentElement.classList.contains("in-shell");
  const onPointerDown = (e: React.PointerEvent) => {
    if (inShell && e.button === 0) press.current = { x: e.clientX, y: e.clientY, dragged: false };
  };
  const onPointerMove = (e: React.PointerEvent) => {
    const p = press.current;
    if (!p || p.dragged || (e.buttons & 1) === 0) return;
    if (Math.hypot(e.clientX - p.x, e.clientY - p.y) > 4) {
      p.dragged = true;
      window.location.href = "linja://drag";
    }
  };
  const onClick = (e: React.MouseEvent) => {
    if (press.current?.dragged) e.preventDefault(); // the gesture was a drag, not a click
    press.current = null;
  };

  if (!data) return null;
  return (
    <div className="pet">
      {data.bubble && !hidden && (
        <div className="pet-bubble" role="status">
          <p>{data.bubble.text}</p>
          <div className="card-row">
            {data.bubble.actions.slice(0, 2).map((a) => (
              <a key={a.href} className="button" {...openHref(a.href)}>
                {a.label}
              </a>
            ))}
            <button className="button" type="button" onClick={() => setHidden(true)}>
              {t("pet.dismiss")}
            </button>
          </div>
        </div>
      )}
      <a className={`pet-figure pet-${data.state}${data.urgent ? " pet-urgent" : ""}`} {...openHref(data.target)}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onClick={onClick}
        draggable={false}
        aria-label={t(`pet.state.${data.state}`)}>
        <img className="pet-body" src="/app-icon.png" alt="" draggable={false} />
        <span className="pet-badge" aria-hidden="true" />
      </a>
    </div>
  );
}
