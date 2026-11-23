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
/** A calendar day, e.g. exam dates (stored at 09:00 UTC of that day). */
export function localDate(iso: string): string {
  return new Date(iso).toLocaleDateString("zh-CN", { year: "numeric", month: "numeric", day: "numeric" });
}

/** Hours and minutes only, for the work log (DESIGN 作业详情 工作记录). */
export function clockTime(iso: string): string {
  return new Date(iso).toLocaleTimeString("zh-CN", { hour: "2-digit", minute: "2-digit" });
}

export function localTime(iso: string | null | undefined): string {
  if (!iso) return t("detail.noDue");
  const d = new Date(iso);
  // The year only when it is not this year: "12/1" for a date two years away would mislead.
  const year = d.getFullYear() !== new Date().getFullYear() ? ("numeric" as const) : undefined;
  return d.toLocaleString("zh-CN", { year, month: "numeric", day: "numeric", hour: "2-digit", minute: "2-digit" });
}
