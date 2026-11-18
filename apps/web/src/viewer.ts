/** Open files as tabs, like a browser (owner, 2026-11-17). Module state with
 * listeners; remembered per window session so a reload keeps the tabs. */

export type ViewSource =
  | { kind: "library"; id: number }
  | { kind: "assignment"; id: number; area: "attachments" | "ai" | "mine" | "learn"; path: string };

export type ViewTab = { key: string; title: string; src: ViewSource };

const STORE = "linja-viewer";
const listeners = new Set<() => void>();

function load(): { tabs: ViewTab[]; active: string | null } {
  try {
    const raw = sessionStorage.getItem(STORE);
    if (raw) return JSON.parse(raw) as { tabs: ViewTab[]; active: string | null };
  } catch {
    /* storage can be unavailable; start empty */
  }
  return { tabs: [], active: null };
}

let state = load();

function save(): void {
  try {
    sessionStorage.setItem(STORE, JSON.stringify(state));
  } catch {
    /* keep working without persistence */
  }
  listeners.forEach((fn) => fn());
}

export function keyOf(src: ViewSource): string {
  return src.kind === "library" ? `lib:${src.id}` : `a:${src.id}:${src.area}:${src.path}`;
}

export function openFile(title: string, src: ViewSource): void {
  const key = keyOf(src);
  if (!state.tabs.some((t) => t.key === key)) state = { ...state, tabs: [...state.tabs, { key, title, src }] };
  state = { ...state, active: key };
  save();
  window.location.hash = "#/viewer";
}

export function activate(key: string): void {
  state = { ...state, active: key };
  save();
}

export function closeTab(key: string): void {
  const i = state.tabs.findIndex((t) => t.key === key);
  const tabs = state.tabs.filter((t) => t.key !== key);
  const active = state.active === key ? (tabs[Math.max(0, i - 1)]?.key ?? null) : state.active;
  state = { tabs, active };
  save();
}

export function viewerState(): { tabs: ViewTab[]; active: string | null } {
  return state;
}

export function onViewerChange(fn: () => void): () => void {
  listeners.add(fn);
  return () => listeners.delete(fn);
}

export function viewQuery(src: ViewSource): string {
  const q = new URLSearchParams({ kind: src.kind, id: String(src.id) });
  if (src.kind === "assignment") {
    q.set("area", src.area);
    q.set("path", src.path);
  }
  return q.toString();
}

const EXT = (name: string) => (name.split(".").pop() ?? "").toLowerCase();
export const IMAGE = new Set(["png", "jpg", "jpeg", "gif", "webp", "svg", "bmp"]);
export const CODE = new Set([
  "py", "txt", "csv", "tsv", "json", "tex", "bib", "m", "c", "h", "cpp", "hpp", "java", "js", "ts", "r", "jl",
  "yaml", "yml", "toml", "sh", "ps1", "log", "sql", "go", "rs", "html", "css", "xml", "cfg", "ini",
]); // prettier-ignore

export function kindOf(name: string): "pdf" | "image" | "markdown" | "text" | "code" | "none" {
  const e = EXT(name);
  if (e === "pdf") return "pdf";
  if (IMAGE.has(e)) return "image";
  if (e === "md" || e === "markdown" || e === "ipynb") return "markdown";
  if (e === "docx") return "text";
  if (CODE.has(e)) return "code";
  return "none";
}
