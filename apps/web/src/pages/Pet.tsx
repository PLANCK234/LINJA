import { useEffect, useState } from "react";
import { api } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";

/** The desktop pet window (loaded by the shell). It only renders what /api/pet decides
 * (ARCHITECTURE §14). The figure is a neutral PLACEHOLDER: the real character is the
 * project owner's design decision (DESIGN.md §6 "具体形象由你决定"). */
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

  if (!data) return null;
  return (
    <div className="pet">
      {data.bubble && !hidden && (
        <div className="pet-bubble" role="status">
          <p>{data.bubble.text}</p>
          <div className="card-row">
            {data.bubble.actions.slice(0, 2).map((a) => (
              <a key={a.href} className="button" href={a.href} target="linja-dashboard">
                {a.label}
              </a>
            ))}
            <button className="button" type="button" onClick={() => setHidden(true)}>
              {t("pet.dismiss")}
            </button>
          </div>
        </div>
      )}
      <a className={`pet-figure pet-${data.state}${data.urgent ? " pet-urgent" : ""}`} href={data.target} target="linja-dashboard" aria-label={t(`pet.state.${data.state}`)}>
        <span className="pet-body" aria-hidden="true" />
        <span className="pet-prop" aria-hidden="true" />
      </a>
    </div>
  );
}
