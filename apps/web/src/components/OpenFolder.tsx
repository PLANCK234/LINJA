import { useState } from "react";
import { api } from "../api";
import { t } from "../i18n";

/** "在文件夹中打开": the backend opens the system file manager (local only). */
export function OpenFolder({
  kind,
  id,
  area = "folder",
  path,
  label,
}: {
  kind: "assignment" | "course" | "library" | "term" | "version";
  id: number;
  area?: string;
  /** A file inside the area: its folder opens with the file selected. */
  path?: string;
  label?: string;
}) {
  const [state, setState] = useState<"idle" | "done" | "failed">("idle");
  const open = () =>
    void api
      .openFolder(kind, id, area, path)
      .then(() => setState("done"))
      .catch(() => setState("failed"))
      .finally(() => window.setTimeout(() => setState("idle"), 1800));
  // An icon, not a sentence on every row (owner, 2026-11-17); the words are the tooltip.
  const words = state === "failed" ? t("folder.failed") : state === "done" ? t("folder.opened") : (label ?? t("folder.open"));
  return (
    <button className={`icon-button button-folder is-${state}`} type="button" onClick={open} title={words} aria-label={words}>
      <span className="folder-glyph" aria-hidden="true" />
    </button>
  );
}
