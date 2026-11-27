import { api } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";

/* What LINJA found already set up on this computer (REQUIREMENTS §7.0, 2026-11-27): Codex and
 * whether it is signed in, model servers with their models, keys saved before. Shown where the
 * student chooses an AI, so they start from what they have. */

export function FoundAI() {
  const backends = useData(api.backends, []);
  const local = useData(api.localModels, []);
  if (!backends.data) return null;
  const codex = backends.data.find((b) => b.name === "codex");
  const keys = backends.data.filter((b) => b.api && b.logged_in && !b.key_optional).map((b) => t(`ai.kind.${b.name}`));
  const servers = (local.data?.servers ?? []).filter((s) => s.models.length > 0);
  const lines: string[] = [];
  if (codex?.installed) lines.push(t(codex.logged_in ? "found.codexReady" : "found.codexSignIn"));
  else if (codex?.desktop_app) lines.push(t("found.codexDesktop"));
  for (const s of servers) lines.push(t("found.local", { name: s.name, n: s.models.length }));
  if (keys.length) lines.push(t("found.keys", { names: keys.join(t("list.sep")) }));
  return (
    <div className="card stack stack-tight found-ai" role="status">
      <strong>{t("found.title")}</strong>
      {lines.length ? (
        <ul className="found-list">
          {lines.map((l) => (
            <li key={l}>{l}</li>
          ))}
        </ul>
      ) : (
        <p className="muted small">{t("found.none")}</p>
      )}
    </div>
  );
}
