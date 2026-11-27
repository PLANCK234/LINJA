import { useState } from "react";
import { api } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";

/** "On the desktop" (DESIGN 首页, 2026-11-27): a sliding switch that shows or hides the desk pet.
 * The backend keeps the choice; the desktop shell follows it at once and at the next start. */
export function PetSwitch({ name }: { name: string }) {
  const settings = useData(api.settings, []);
  const [pending, setPending] = useState<boolean | null>(null);
  const [error, setError] = useState<string | null>(null);
  const shown = pending ?? settings.data?.pet.visible ?? true;
  const flip = () => {
    const next = !shown;
    setPending(next);
    setError(null);
    void api.updateSettings({ "pet.visible": next }).then(
      () => {
        settings.reload();
        setPending(null);
      },
      (e: unknown) => {
        setPending(null);
        setError(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
      },
    );
  };
  return (
    <span className="pet-switch-row">
      <button type="button" className={`slide-switch${shown ? " is-on" : ""}`} role="switch" aria-checked={shown} onClick={flip}>
        <span className="slide-knob" aria-hidden="true" />
      </button>
      <span className="small">{t(shown ? "home.petShown" : "home.petHidden", { name })}</span>
      {error && (
        <span className="pet-wrong small" role="alert">
          {error}
        </span>
      )}
    </span>
  );
}
