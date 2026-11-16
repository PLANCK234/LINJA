import { t } from "../i18n";

/** Loading / error states. Loading text appears only after 400 ms (DESIGN.md §7). */
export function Feedback({ error, authError }: { error: string | null; authError: boolean }) {
  if (authError) return <p className="notice">{t("error.auth")}</p>;
  if (error) return <p className="notice urgent">{t("error.generic", { detail: error })}</p>;
  return <p className="loading">{t("loading")}</p>;
}
