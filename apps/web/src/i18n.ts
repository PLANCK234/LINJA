import catalog from "./i18n/zh-CN.json";

type Key = keyof typeof catalog;

/** All user-facing copy comes from the catalog (DESIGN.md §8). */
export function t(key: Key | string, params: Record<string, string | number> = {}): string {
  const template = (catalog as Record<string, string>)[key];
  if (template === undefined) {
    // Missing copy is a bug; show the key rather than an empty string.
    return key;
  }
  return template.replace(/\{(\w+)\}/g, (_, name: string) => String(params[name] ?? `{${name}}`));
}

/** Times are stored in UTC and shown in the viewer's local time zone. */
export function localTime(iso: string | null | undefined): string {
  if (!iso) return t("detail.noDue");
  const d = new Date(iso);
  return d.toLocaleString("zh-CN", { month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
