import { useId } from "react";
import { api } from "../api";
import { applyLang, t, type Lang } from "../i18n";

/* Each language is named in itself, so a student who reads only one of them finds it. */
const NAMES: Record<Lang, string> = { en: "English", zh: "中文" };

/** What new content is written in (REQUIREMENTS §4.10.01, owner 2026-11-24). The page
 * follows at once; the EN / 中 switch afterwards changes only what is shown. */
export function DefaultLanguage({ value, onChanged }: { value: Lang; onChanged: () => void }) {
  const id = useId();
  const choose = (next: Lang) => {
    if (next === value) return;
    void api.updateSettings({ "ui.default_language": next }).then(() => {
      applyLang(next);
      onChanged();
    });
  };
  return (
    <div className="stack stack-tight">
      <div className="card-row">
        <span id={id}>{t("settings.defaultLanguage")}</span>
        <div className="segmented" role="group" aria-labelledby={id}>
          {(["en", "zh"] as const).map((l) => (
            <button key={l} type="button" lang={l} aria-pressed={value === l} onClick={() => choose(l)}>
              {NAMES[l]}
            </button>
          ))}
        </div>
      </div>
      <span className="muted small">{t("settings.defaultLanguageHint")}</span>
    </div>
  );
}
