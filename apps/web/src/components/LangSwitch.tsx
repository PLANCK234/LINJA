import { api } from "../api";
import { applyLang, t, useLang } from "../i18n";

/** The EN / 中 switch (DESIGN §8, owner 2026-11-23): a small face slides onto the language
 * in use and blinks. The page changes at once; the backend is told afterwards, so what it
 * words itself (pet lines, to-dos) follows. */
export function LangSwitch() {
  const lang = useLang();
  const flip = () => {
    const next = lang === "en" ? "zh" : "en";
    applyLang(next);
    // Without a backend the page has switched anyway; the next load asks the backend again.
    void api.updateSettings({ "ui.language": next }).catch(() => undefined);
  };
  return (
    <button
      type="button"
      className={`lang-switch lang-switch-${lang}`}
      role="switch"
      aria-checked={lang === "zh"}
      aria-label={t(lang === "en" ? "lang.toZh" : "lang.toEn")}
      title={t(lang === "en" ? "lang.toZh" : "lang.toEn")}
      onClick={flip}
    >
      <span className="lang-side lang-side-en">EN</span>
      <span className="lang-side lang-side-zh">中</span>
      <span className="lang-face" aria-hidden="true">
        <svg viewBox="0 0 32 32">
          <path className="lang-ear" d="M7 10 6.5 3.8 13 7.2 M25 10l.5-6.2L19 7.2" />
          <circle className="lang-head" cx="16" cy="17" r="11.5" />
          <g className="lang-eyes">
            <ellipse cx="12" cy="16.5" rx="1.6" ry="2.2" />
            <ellipse cx="20" cy="16.5" rx="1.6" ry="2.2" />
          </g>
          <path className="lang-mouth" d="M13.6 20.6q1.2 1.5 2.4 0q1.2 1.5 2.4 0" />
          <circle className="lang-cheek" cx="9" cy="20.4" r="1.7" />
          <circle className="lang-cheek" cx="23" cy="20.4" r="1.7" />
        </svg>
      </span>
    </button>
  );
}
