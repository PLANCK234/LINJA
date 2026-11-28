import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import { t } from "../i18n";

/* 本页目录 (owner, 2026-11-28): long pages (Settings, the AI step of the first-run guide) get a
 * small table of contents beside them, like a long PDF's outline: click to go there, the part in
 * view is marked, a triangle folds it away (remembered on this computer). It only reads the page's
 * own headings (`h2[id]`), or the parts it marks `data-outline="<label>"`. */

type Item = { key: string; label: string; el: HTMLElement };

const FOLDED = "linja-outline-folded";
// Settings lists its sections; the guide lists the stops it marks with data-outline.
export const SECTIONS = "h2[id]";
export const MARKED = "[data-outline]";
const AHEAD = 120; // px from the top at which a part counts as the one being read

function folded(): boolean {
  try {
    return localStorage.getItem(FOLDED) === "1";
  } catch {
    return false; // no storage (private window): open
  }
}

function keep(value: boolean): void {
  try {
    localStorage.setItem(FOLDED, value ? "1" : "0");
  } catch {
    // nothing to remember it in: it stays as it is for this visit
  }
}

export function Outlined({ children, of = SECTIONS }: { children: ReactNode; of?: string }) {
  const box = useRef<HTMLDivElement>(null);
  const [items, setItems] = useState<Item[]>([]);
  const [current, setCurrent] = useState("");
  const [closed, setClosed] = useState(folded);

  // The headings are read from the page as it is; parts that load later are picked up too.
  const collect = useCallback(() => {
    const root = box.current;
    if (!root) return;
    const found = Array.from(root.querySelectorAll<HTMLElement>(of))
      .map((el, i) => ({ key: el.id || `outline-${i}`, label: (el.dataset.outline ?? el.textContent ?? "").trim(), el }))
      .filter((x) => x.label);
    setItems((before) =>
      before.length === found.length && before.every((x, i) => x.el === found[i]!.el && x.label === found[i]!.label) ? before : found,
    );
  }, [of]);
  useEffect(() => {
    collect();
    const root = box.current;
    if (!root) return undefined;
    const watch = new MutationObserver(collect);
    watch.observe(root, { childList: true, subtree: true, characterData: true });
    return () => watch.disconnect();
  }, [collect]);

  useEffect(() => {
    const look = () => {
      let at = items[0]?.key ?? "";
      for (const x of items) if (x.el.getBoundingClientRect().top <= AHEAD) at = x.key;
      setCurrent(at);
    };
    look();
    // Captured: the page may scroll in the window or in a scrolling box around it.
    document.addEventListener("scroll", look, { capture: true, passive: true });
    window.addEventListener("resize", look, { passive: true });
    return () => {
      document.removeEventListener("scroll", look, { capture: true });
      window.removeEventListener("resize", look);
    };
  }, [items]);

  const fold = () => {
    keep(!closed);
    setClosed(!closed);
  };
  const go = (x: Item) => {
    x.el.scrollIntoView({ behavior: "smooth", block: "start" });
    setCurrent(x.key);
  };

  return (
    <div className={`outlined${items.length > 2 ? " has-outline" : ""}${closed ? " is-folded" : ""}`}>
      <div ref={box} className="outlined-main">
        {children}
      </div>
      {items.length > 2 && (
        <nav className="outline" aria-label={t("outline.label")}>
          <button className="outline-fold" type="button" aria-expanded={!closed} onClick={fold} title={t(closed ? "outline.show" : "outline.hide")}>
            <span className="outline-triangle" aria-hidden="true" />
            <span>{t("outline.label")}</span>
          </button>
          {!closed && (
            <ol className="outline-list">
              {items.map((x) => (
                <li key={x.key}>
                  <button type="button" className="outline-item" aria-current={x.key === current ? "location" : undefined} onClick={() => go(x)}>
                    {x.label}
                  </button>
                </li>
              ))}
            </ol>
          )}
        </nav>
      )}
    </div>
  );
}
