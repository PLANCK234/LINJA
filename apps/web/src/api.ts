/** Thin client for the LINJA backend. No business logic lives here (ARCHITECTURE §1). */

export type Todo = {
  id: number;
  assignment_id: number | null;
  kind: string;
  level: "blocking" | "info";
  body: string;
  excerpt: string | null;
  source_ref: string | null;
  assignment_title: string | null;
  course_code: string | null;
  due_at: string | null;
};

export type AssignmentSummary = {
  id: number;
  title: string;
  due_at: string | null;
  state: string;
  course_code: string;
  blocking_todos: number;
};

export type Version = {
  id: number;
  origin: "ai" | "user" | "mixed";
  version: number;
  path: string;
  is_candidate: number;
  created_at: string;
};

export type Review = {
  id: number;
  round: number;
  estimated_score: string;
  needs_revision: number;
  summary: string;
  issues: { severity: "major" | "minor"; criterion: string; problem: string; suggestion: string }[];
};

export type Fallback = {
  mode: "off" | "on_done" | "before_deadline";
  minutes: number;
  allowed_attempts?: number | null;
  can_resubmit_later?: boolean;
};

export type AssignmentDetail = AssignmentSummary & {
  course_name: string;
  html_url: string | null;
  allowed_attempts: number | null;
  can_start: boolean;
  versions: Version[];
  reviews: Review[];
  todos: Todo[];
  submission: { id: number; status: string } | null;
  fallback: Fallback;
};

export type Today = {
  needs_you: Todo[];
  due_soon: { id: number; title: string; due_at: string; state: string; course_code: string }[];
  recently_finished: { run_id: number; status: string; finished_at: string; assignment_id: number; title: string; course_code: string }[];
};

export type PetState = {
  state: "idle" | "new_assignment" | "working" | "done" | "needs_you" | "deadline" | "submission";
  urgent: boolean;
  target: string;
  bubble: { text: string; actions: { label: string; href: string }[]; sticky: boolean } | null;
};

export type Settings = {
  trigger: "ask" | "manual";
  workspace: string;
  onboarded: boolean;
  sync_interval_hours: number;
  canvas: { base_url: string; auth: "token" | "cookie"; logged_in: boolean };
  backend: { kind: string; model: string | null; max_run_tokens: number; max_run_minutes: number };
  packs: string[];
};

export type FileEntry = {
  id: number;
  origin: "ai" | "user" | "mixed";
  version: number;
  path: string;
  is_candidate: number;
  created_at: string;
  assignment_id: number;
  title: string;
  course_code: string;
  manifest: { path: string; size: number }[];
};

export type MineStatus = {
  draft_path: string;
  exists: boolean;
  files: number;
  unsaved_changes: boolean;
  seeded_from: { artifact_id: number; origin: string; version: number } | null;
};

export type Documents = { task: string; study: { name: string; text: string }[]; attachments: string[] };

export class AuthError extends Error {}

const TOKEN_KEY = "linja-token";

/** The token arrives in the URL fragment (never sent to the server): `#token=...`
 * from `linja dashboard`, or `#/pet?token=...&shell=1` from the desktop shell. The
 * token is removed from the address bar; the route and other parameters are kept. */
export function captureToken(): void {
  const { route, params, token: found } = parseFragment(window.location.hash);
  if (found) {
    try {
      sessionStorage.setItem(TOKEN_KEY, found);
    } catch {
      // Storage can be unavailable (private mode); the token then lives for this page only.
      memoryToken = found;
    }
    const query = params.toString();
    history.replaceState(null, "", `${window.location.pathname}#${route}${query ? `?${query}` : ""}`);
  }
  let inShell = params.get("shell") === "1";
  try {
    if (inShell) sessionStorage.setItem("linja-shell", "1");
    inShell = inShell || sessionStorage.getItem("linja-shell") === "1";
  } catch {
    /* the class below still applies for this page */
  }
  if (inShell) document.documentElement.classList.add("in-shell");
}

/** Split `#/route?a=b` (or the legacy `#token=...`) into route, params and token. */
export function parseFragment(hash: string): { route: string; params: URLSearchParams; token: string | null } {
  const body = hash.replace(/^#/, "");
  if (body.startsWith("token=")) {
    return { route: "/", params: new URLSearchParams(), token: decodeURIComponent(body.slice(6).split("&")[0] ?? "") || null };
  }
  const [path = "", query = ""] = body.split("?");
  const params = new URLSearchParams(query);
  const token = params.get("token");
  params.delete("token");
  return { route: path || "/", params, token };
}

let memoryToken: string | null = null;

function token(): string {
  try {
    return sessionStorage.getItem(TOKEN_KEY) ?? memoryToken ?? "";
  } catch {
    return memoryToken ?? "";
  }
}

async function call<T>(method: string, path: string, body?: unknown): Promise<T> {
  const res = await fetch(path, {
    method,
    headers: { Authorization: `Bearer ${token()}`, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  if (res.status === 401) throw new AuthError();
  if (!res.ok) {
    const detail = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(typeof detail.detail === "string" ? detail.detail : res.statusText);
  }
  return (await res.json()) as T;
}

export const api = {
  today: () => call<Today>("GET", "/api/today"),
  assignments: () => call<AssignmentSummary[]>("GET", "/api/assignments"),
  assignment: (id: number) => call<AssignmentDetail>("GET", `/api/assignments/${id}`),
  documents: (id: number) => call<Documents>("GET", `/api/assignments/${id}/documents`),
  start: (id: number, fresh = false) => call<{ queued: number }>("POST", `/api/assignments/${id}/start`, { fresh }),
  setCandidate: (id: number, artifactId: number) =>
    call<{ candidate: number }>("POST", `/api/assignments/${id}/candidate/${artifactId}`),
  submit: (id: number) =>
    call<{ outcome: string; reason: string }>("POST", `/api/assignments/${id}/submit`),
  setFallback: (id: number, mode: Fallback["mode"], minutes: number) =>
    call<Fallback>("PUT", `/api/assignments/${id}/fallback`, { mode, minutes }),
  todoDone: (id: number) => call<{ done: number }>("POST", `/api/todos/${id}/done`),
  files: () => call<FileEntry[]>("GET", "/api/files"),
  backends: () =>
    call<{ name: string; installed: boolean; logged_in: boolean; detail: string }[]>("GET", "/api/backends"),
  pet: (focus = false) => call<PetState>("GET", `/api/pet${focus ? "?focus=true" : ""}`),
  settings: () => call<Settings>("GET", "/api/settings"),
  updateSettings: (changes: Record<string, unknown>) => call<Settings>("PATCH", "/api/settings", changes),
  canvasLogin: (secret: string) => call<{ logged_in: boolean; courses: number }>("POST", "/api/sources/canvas/login", { secret }),
  canvasLogout: () => call<{ logged_in: boolean }>("DELETE", "/api/sources/canvas/login"),
  sync: () => call<{ new: number; changed: number; unchanged: number }>("POST", "/api/sources/canvas/sync", {}),
  mine: (id: number) => call<MineStatus>("GET", `/api/assignments/${id}/mine`),
  mineSeed: (id: number, artifactId: number) => call<MineStatus>("POST", `/api/assignments/${id}/mine/seed/${artifactId}`),
  mineSnapshot: (id: number) => call<{ artifact_id: number; version: number }>("POST", `/api/assignments/${id}/mine/snapshot`),
  requestReview: (artifactId: number) => call<{ request_id: number }>("POST", `/api/artifacts/${artifactId}/review`),
};

/** Re-run `onChange` whenever the backend records an event (SSE, no polling). */
export function subscribe(onChange: () => void): () => void {
  const source = new EventSource(`/api/events?token=${encodeURIComponent(token())}&after=-1`);
  let timer: number | undefined;
  const handler = () => {
    window.clearTimeout(timer);
    timer = window.setTimeout(onChange, 300); // coalesce bursts of events
  };
  source.onmessage = handler;
  // Named events (state_changed, todo_added, ...) arrive with their type; listen to all.
  source.addEventListener("state_changed", handler);
  source.addEventListener("todo_added", handler);
  source.addEventListener("todo_resolved", handler);
  source.addEventListener("run_finished", handler);
  source.addEventListener("submission_status", handler);
  source.addEventListener("teacher_reviewed", handler);
  source.addEventListener("mine_changed", handler);
  source.addEventListener("mine_snapshot", handler);
  return () => {
    window.clearTimeout(timer);
    source.close();
  };
}
