import { useSyncExternalStore } from "react";
import en from "./i18n/en.json";
import zh from "./i18n/zh-CN.json";

/* Two languages, switched on the spot (DESIGN §8, owner 2026-11-23): both catalogs are in
 * the page and content carries its translation, so a switch needs no request. */

export type Lang = "en" | "zh";
type Key = keyof typeof en;

const CATALOGS: Record<Lang, Record<string, string>> = { en, zh };
const LOCALES: Record<Lang, string> = { en: "en-GB", zh: "zh-CN" };
const STORE = "linja.lang";

function remembered(): Lang {
  try {
    return window.localStorage.getItem(STORE) === "zh" ? "zh" : "en";
  } catch {
    return "en";
  }
}

let current: Lang = typeof window === "undefined" ? "en" : remembered();
const watchers = new Set<() => void>();

function show(): void {
  document.documentElement.lang = LOCALES[current];
}

/** Use ``next`` here and in every other LINJA window (they hear the storage event). */
export function applyLang(next: Lang): void {
  if (next === current) return;
  current = next;
  show();
  try {
    window.localStorage.setItem(STORE, next);
  } catch {
    // Without storage the choice lives in this window and in the backend's settings.
  }
  watchers.forEach((fn) => fn());
}

if (typeof window !== "undefined") {
  show();
  window.addEventListener("storage", (e) => {
    if (e.key === STORE && (e.newValue === "en" || e.newValue === "zh")) applyLang(e.newValue);
  });
}

export function lang(): Lang {
  return current;
}

/** Re-renders the component when the language changes. The App uses it, so everything does. */
export function useLang(): Lang {
  return useSyncExternalStore(
    (fn) => {
      watchers.add(fn);
      return () => watchers.delete(fn);
    },
    () => current,
  );
}

/** A translation made ahead of time by the Translator; only fields it translated. */
export type Tr = { lang: Lang; title?: string; chapter?: string; body?: string; text?: string };

/** Content as it should read now: the translation when it is in the current language. */
export function inLang<T extends { tr?: Tr | null }>(item: T): T {
  if (!item.tr || item.tr.lang !== current) return item;
  const { lang: _lang, ...fields } = item.tr;
  return { ...item, ...fields };
}

/** True when ``text`` is written in the other language and no translation is there yet. */
export function waiting(text: string, tr: Tr | { lang: Lang } | null | undefined): boolean {
  if (tr?.lang === current) return false;
  const plain = text.replace(/```[\s\S]*?```|`[^`]*`|\$\$[\s\S]*?\$\$|\$[^$\n]*\$/g, " ");
  const han = (plain.match(/[一-鿿]/g) ?? []).length;
  const words = (plain.match(/[A-Za-z]{2,}/g) ?? []).length;
  const isZh = han > words * 0.5;
  return current === "zh" ? !isZh && words > 3 : isZh;
}

/** All user-facing copy comes from the catalogs (DESIGN.md §8). */
export function t(key: Key | string, params: Record<string, string | number> = {}): string {
  const template = CATALOGS[current][key];
  if (template === undefined) {
    // Missing copy is a bug; show the key rather than an empty string.
    return key;
  }
  return template.replace(/\{(\w+)\}/g, (_, name: string) => String(params[name] ?? `{${name}}`));
}

/** Times are stored in UTC and shown in the viewer's local time zone. */
/** A calendar day, e.g. exam dates (stored at 09:00 UTC of that day). */
export function localDate(iso: string): string {
  const month = current === "en" ? "short" : "numeric";
  return new Date(iso).toLocaleDateString(LOCALES[current], { year: "numeric", month, day: "numeric" });
}

/** Month and day of a local calendar day ("2026-11-24"), for charts. */
export function localDay(day: string): string {
  const month = current === "en" ? "short" : "numeric";
  return new Date(`${day}T12:00:00`).toLocaleDateString(LOCALES[current], { month, day: "numeric" });
}

/** Hours and minutes only, for the work log (DESIGN 作业详情 工作记录). */
export function clockTime(iso: string): string {
  return new Date(iso).toLocaleTimeString(LOCALES[current], { hour: "2-digit", minute: "2-digit" });
}

export function localTime(iso: string | null | undefined): string {
  if (!iso) return t("detail.noDue");
  const d = new Date(iso);
  // The year only when it is not this year: "12/1" for a date two years away would mislead.
  const year = d.getFullYear() !== new Date().getFullYear() ? ("numeric" as const) : undefined;
  const month = current === "en" ? "short" : "numeric";
  return d.toLocaleString(LOCALES[current], { year, month, day: "numeric", hour: "2-digit", minute: "2-digit" });
}
