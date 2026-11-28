import type { Form, PetId } from "./petKinds";
import type { Lang, Tr } from "./i18n";
import { viewQuery, type ViewSource } from "./viewer";

/** Thin client for the LINJA backend. No business logic lives here (ARCHITECTURE §1). */

export type School = { name: string; url: string };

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
  active?: boolean;
  /** REQUIREMENTS §4.6.1: open, missing (within a week), or why it is not shown. */
  status?: "open" | "missing" | "submitted" | "graded" | "excused" | "old_missing" | "closed" | "offline" | "hidden" | "not_work";
  missing?: boolean;
  hidden?: boolean;
  submitted_at?: string | null;
  /** REQUIREMENTS §4.6.2: Main's sorting; null before it has sorted (or without an AI). */
  sort?: { work: boolean; group: string; due: string; due_quote: string; why: string } | null;
  /** A due date the description states when Canvas has none (local time, YYYY-MM-DDTHH:MM). */
  stated_due?: string | null;
};

export type Version = {
  id: number;
  origin: "ai" | "user" | "mixed";
  version: number;
  path: string;
  is_candidate: number;
  created_at: string;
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
  active: boolean;
  versions: Version[];
  todos: Todo[];
  submission: { id: number; status: string } | null;
  fallback: Fallback;
};

export type Today = {
  needs_you: Todo[];
  due_soon: { id: number; title: string; due_at: string; state: string; course_code: string }[];
  recently_finished: { run_id: number; status: string; finished_at: string; assignment_id: number; title: string; course_code: string }[];
};

export type PetAttr = "insight" | "memory" | "logic" | "words" | "craft" | "grit";
export type PetQuest = { id: string; have: number; need: number; done: boolean; paid: boolean };
export type PetGrowth = {
  pet: PetId;
  form: Form;
  level: number;
  xp: number;
  xp_need: number;
  bond: number;
  stage: "new" | "familiar" | "close" | "partner";
  days: number;
  run: number;
  stars: number;
  attrs: Record<PetAttr, number>;
  needs: { fullness: number; energy: number; joy: number };
  emotion: { id: string; why: string; params: Record<string, number> };
  quests: PetQuest[];
  snacks: { id: string; n: number; fullness: number; joy: number; energy: number; cost: number }[];
  wear: { id: string; slot: string; level: number; cost: number; owned: boolean }[];
  wearing: Record<string, string>;
  learned: string[];
  learns: Record<string, number>;
  motions: string[];
  memories: { kind: string; at: string; item: string }[];
  follow: { id: number; look: number } | null;
};
/** The five, side by side (REQUIREMENTS 五只桌宠): each grows by itself. */
export type PetRosterEntry = { pet: PetId; level: number; form: Form; xp: number; xp_need: number; active: boolean; emotion: string; unlocked: boolean };
/** Which pets are open (REQUIREMENTS 五只桌宠: one to begin with, more as the levels add up). */
export type PetUnlocks = { unlocked: PetId[]; free: number; total_level: number; next_at: number | null; first: boolean };
/** A conversation with the pet: Main answering in its voice (ARCHITECTURE §13.1 桌宠说话). */
export type PetChatLine = { id: number; speaker: "user" | "pet"; body: string | null; motion: string; href: string; status: "pending" | "done" | "failed"; at: string };
export type PetInteraction = "meet" | "pat" | "highfive" | "rps" | "play" | "dance" | "poke";
export type PetMoment = { id: number; moment: string } & Record<string, unknown>;

/** Spirits and challenges (ARCHITECTURE §13.1). */
export type SpiritView = { id: number; look: number; rarity: 1 | 2 | 3; state: "unknown" | "met" | "friend" | "mastered"; wins: number };
export type SpiritPlace = { id: number; title: string; points: number; around: number[] };
export type Spirits = {
  meadow: { open: boolean; around: number[] };
  courses: { id: number; code: string; name: string; units: SpiritPlace[] }[];
  spirits: SpiritView[];
};
export type Throw = "rock" | "scissors" | "paper";
export type Battle = {
  id: number;
  course_id: number | null;
  game: "study" | "meadow";
  status: "open" | "won" | "lost" | "left";
  spirit: SpiritView;
  hearts: number;
  hearts_full: number;
  foe: number;
  foe_full: number;
  combo: number;
  left: number;
  question: Question | null;
  last?: { correct: boolean | null; hit: number; given: string; theirs?: Throw; question: Question | null };
  won?: { friend?: boolean; mastered?: boolean; counted?: boolean };
};

export type PetState = {
  state: "idle" | "new_assignment" | "working" | "done" | "needs_you" | "deadline" | "submission";
  urgent: boolean;
  target: string;
  bubble: { text: string; actions: { label: string; href: string }[]; sticky: boolean } | null;
  talk_every_s: number;
  character: PetId; // DESIGN 五只桌宠: which one is out
  sound: boolean; // off in focus mode and after "安静一会儿"
  volume: number;
  quiet: boolean;
  growth: PetGrowth;
  last: number; // the newest event
  moments: PetMoment[];
};
export type PetLine = {
  kind: "tip" | "nudge" | "quiz" | "remark";
  text: string;
  /** A remark comes with what to do while saying it (a cue of petLife.ts). */
  motion?: string;
  actions: { label: string; href: string }[];
  quiz: { question_id: number; kind: "true_false" | "choice"; stem: string; options: string[]; tr?: QuestionTr | null } | null;
};

export type Settings = {
  trigger: "ask" | "manual";
  workspace: string;
  onboarded: boolean;
  updates: { auto: boolean };
  term: { term: string; folder: string; shortcut: string; error: string; desktop_shortcut: boolean };
  sync_interval_hours: number;
  canvas: { base_url: string; auth: "token" | "cookie"; logged_in: boolean; lost: boolean };
  backend: {
    kind: string;
    model: string | null;
    max_run_tokens: number;
    max_run_minutes: number;
    roles: Record<Role, RoleChoice>;
  };
  packs: string[];
  profile: Profile;
  learning: { auto: boolean; run_code: boolean; external: boolean; collect: boolean; runtimes: Record<string, boolean> };
  pet: { talk: "off" | "sometimes" | "often"; quiz: boolean; character: PetId; sound: boolean; volume: number; visible: boolean };
  executor: { parallel_runs: number };
  ui: { language: Lang; default_language: Lang };
  translator: { older: boolean; has_older: boolean };
};

export type SyncStatus = {
  running: boolean;
  first: boolean; // no sync has ever finished
  logged_in: boolean;
  shortcut: boolean;
  workspace: string;
  choices: { path: string; free: number | null }[];
  max_file_mb: number;
  interval_hours: number;
  progress: { total: number; index: number; course: string; files: number; bytes: number; last_file: string };
  last: { ok?: boolean; auth?: boolean; error?: string; problems?: number };
};

export type UpdateInfo = {
  state: "unsupported" | "idle" | "checking" | "latest" | "available" | "downloading" | "installing" | "failed";
  current: string;
  version: string;
  notes: string;
  error: string;
  percent: number;
  can_install: boolean;
  page: string;
  running: number;
};

export type PhoneStatus = {
  open: boolean;
  firewall: "none" | "allowed" | "unknown";
  url?: string;
  questions?: number;
  courses?: number;
  devices?: { name: string; at: string }[];
};

export type BackendInfo = {
  name: string;
  installed: boolean;
  logged_in: boolean;
  /** Codex only: the desktop app is installed (its own command cannot be run by other programs). */
  desktop_app?: boolean;
  detail: string;
  api?: boolean;
  base_url?: string;
  model?: string;
  max_tokens?: number;
  model_hint?: string;
  recommended?: string;
  key_page?: string;
  key_optional?: boolean;
};

export type LocalServer = { name: string; url: string; models: string[] };

export type Role = "main" | "solver" | "coach" | "translator" | "searcher";
export const ROLES: Role[] = ["main", "solver", "coach", "translator", "searcher"];
/** REQUIREMENTS §4.10.3: learn is null until the student decides; working: being organised now. */
export type LearnCourse = { id: number; name: string; code: string; files: number; learn: number | null; working: boolean };
export type LearnChoice = { courses: LearnCourse[]; ask: LearnCourse[] };
export type TriedModel = { id: string; about: string; efforts: string[]; ok: boolean; error: string; reason?: string; seconds?: number };
export type ModelsView = { services: Record<string, { at: number; models: TriedModel[] }>; testing: boolean };
export type RoleChoice = { kind: string; model: string; effort?: string; effective_kind: string; effective_model: string | null; auto?: boolean };

export type FlowStep = {
  role: Role;
  step: "analyze" | "solve" | "distill";
  status: "pending" | "active" | "done" | "failed" | "blocked" | "skipped";
  model: string | null;
  backend?: string | null;
  rounds?: number;
};
export type Flow = { run_id: number | null; run_status?: string; steps: FlowStep[] };

export type Course = {
  id: number;
  name: string;
  code: string;
  term: string;
  files: number;
  points: number;
  questions: number;
  reviews_due: number;
  learning: string | null;
  current: number; // 1: this term (DESIGN 课程列表的交互)
  hidden: number;
  pinned: number; // an earlier-term course added back to the list
  source: string; // "self": a course of one's own (REQUIREMENTS §4.15)
  goal: string;
};

/** A course of one's own (REQUIREMENTS §4.15): its folders, what was found, collected and asked for. */
export type PlanItem = { what: string; search: string; why: string };
export type CoursePlan = {
  goal: string;
  level: string;
  hours_per_week: number;
  deadline: string;
  stages: { title: string; covers: string }[];
  materials: { have: string[]; find: PlanItem[]; ask_user: PlanItem[] };
};
export type SelfCourse = {
  id: number;
  name: string;
  goal: string;
  folders: { root: string; materials: string; collected: string; view: string };
  files: {
    id: number;
    title: string;
    where: "materials" | "collected";
    location: string;
    chars: number;
    removed: boolean;
    unreadable: boolean;
    /** Scanned pages read by Main from their pictures (selfcourse/scanread.py). */
    reading: ScanReading | null;
  }[];
  collected: { id: number; url: string; title: string; status: "pending" | "saved" | "failed"; reason: string }[];
  asked: { id: number; body: string; done: boolean }[];
  scanned_at: string | null;
  plan: { status: "none" | "asking" | "planned" | "failed"; plan: Partial<CoursePlan>; talk: { who: "user" | "coach" | "error"; text: string }[]; waiting?: boolean };
  lessons: { count: number; done: number; how: LessonCut | null };
  busy: ("refresh" | "plan" | "collect" | "scan" | "scope")[];
  /** 资料目录 (REQUIREMENTS §4.15 先有索引、学什么拆什么): what is in the scope is cut into lessons. */
  index?: StudyFile[];
  /** The course's own requirements; 0 or "" is the default. */
  study?: { lesson_minutes: number; max_lessons: number; questions_per_lesson: number; notes: string };
};
export type Depth = "deep" | "normal" | "light";
export type StudyChapter = { title: string; from: number; to: number; minutes: number; about: string; in_scope: boolean; depth: Depth };
export type StudyFile = { file_id: number; title: string; pages: number; minutes: number; chapters: StudyChapter[] };
export type ScanReading = { id: number; title: string; done: number; total: number; failed: number; finished: boolean; stopped: string; later?: number };
/** How the lessons were last cut (event lessons_planned, ARCHITECTURE §7 拆课说明). */
export type LessonCut = {
  lessons: number;
  by: "coach" | "cut" | "none";
  minutes?: number;
  stages?: number;
  weights?: { core: number; normal: number; minor: number };
  // A course of one's own: at most `most` lessons; minutes of material left out to keep within it.
  most?: number | null;
  condensed?: number;
  files?: { id?: number; title: string; source: "bookmarks" | "contents" | "headings" | "none"; kind: string; entries: number; pages: number; whole?: boolean }[];
  skipped?: { title: string; from: number; to: number; why: string }[];
  // whole: cut by its structure already; its pages are read in the order the lessons need them.
  waiting?: { title: string; pages: number; whole?: boolean }[];
  problems?: string[];
};
export type TodayLesson = {
  course_id: number;
  course: string;
  self: boolean;
  total: number;
  done: number;
  next: { id: number; title: string; minutes: number | null; stage: string } | null;
};
export type SkippedPoint = { point: number; title: string; chapter: string; course_id: number; course: string; reason: SkipReason; at: string; questions: number };
export type SkipReason = "known" | "unimportant" | "outdated";
/** The model check-up (REQUIREMENTS §7 模型体检). */
export type AiCheck = {
  running: boolean;
  report: { kind: string; model?: string | null; ok: boolean; error?: string; items: { id: string; ok: boolean; seconds: number; tokens: number; detail: string }[] } | null;
};
export type Param = { key: string; group: string; value: unknown; default: unknown; kind: "int" | "intlist" | "langs"; min: number; max: number; by: "default" | "main" | "user"; why: string; at: string | null };
export type ParamChange = { id: number; key: string; old: unknown; new: unknown; by: "main" | "user"; why: string; undone: boolean; at: string };
export type SayResult = {
  request: { intent: string; topic: string; details: string; reason: string; said: string };
  reply?: string;
  unavailable?: string; // Main could not be asked; the page falls back and says why
  course_id?: number;
  skipped?: { point: number; title: string }[];
  adjusted?: { key: string; value: unknown }[];
  refused?: string[];
};

export type LibraryFile = {
  id: number;
  kind: string;
  title: string;
  category: string;
  location: string;
  size: number | null;
  content_type: string;
  skipped_reason: string | null;
  version: number;
  updated_at: string;
  has_text: boolean;
  viewable: boolean;
  downloaded: boolean;
  canvas_url: string | null;
  user_category: boolean; // the student chose this category (REQUIREMENTS §4.10.0)
  ext: string; // the saved copy's real extension ("md" for the syllabus), "" when not downloaded
  units: string[]; // the learning units this file belongs to
};
export type Library = {
  course: { id: number; name: string; code: string; source?: string };
  root: string;
  categories: { id: string; name: string }[];
  files: LibraryFile[];
};

export type KnowledgePoint = {
  id: number;
  title: string;
  body: string;
  importance: number;
  source_hint: string;
  questions: number;
  origin: "course" | "external";
  skipped?: number | boolean; // REQUIREMENTS §4.10.2
  tr?: Tr | null;
};
export type Knowledge = {
  chapters: { name: string; points: KnowledgePoint[] }[];
  batches: { id: number; reason: string; status: string; points_added: number; questions_added: number; error: string | null }[];
};

export type ErrorType = "none" | "misconception" | "careless" | "unanswered";
export type CodeRun = { ran: boolean; passed: number; total: number; output: string; error: string };
export type Attempt = {
  answer: string;
  seconds: number | null;
  graded_by: string;
  checking: boolean;
  check_failed: boolean;
  score: number | null;
  correct: boolean | null;
  error_type: ErrorType | null;
  feedback: string;
  analysis: string;
  run: CodeRun | null;
  revealed?: boolean; // judged by the student after looking at the answer
};
export type Question = {
  id: number;
  course_id: number;
  kind: "choice" | "true_false" | "fill" | "calculation" | "short_answer" | "code";
  stem: string;
  options: string[];
  difficulty: number;
  point: string;
  point_id?: number | null;
  skipped?: boolean; // its knowledge point was skipped (REQUIREMENTS §4.10.2)
  origin: "course" | "external";
  code?: { language: string; variant: string; starter: string; example: string; verified: boolean; solution?: string };
  answer?: string;
  explanation?: string;
  accept?: string[];
  review_due?: string;
  cause?: "misconception" | "careless";
  analysis?: string;
  saved_to_mistakes?: boolean;
  detail?: MistakeDetail | null;
  attempt?: Attempt;
  tr?: QuestionTr | null;
  /** The answer was looked at without answering (REQUIREMENTS §4.10 直接看答案). */
  peeked?: boolean;
  /** The Coach's detailed explanation (让 Coach 讲详细). */
  explained?: { status: "pending" | "done" | "failed"; text: string; asked: string } | null;
};
export type MistakeVariant = {
  kind: Question["kind"];
  stem: string;
  options: string[];
  answer: string;
  explanation: string;
  language: string;
  starter: string;
  solution: string;
  example: string;
  verified: boolean;
};
export type MistakeDetail = {
  manual: boolean;
  status: "pending" | "done" | "failed";
  summary: string;
  lesson: string;
  variants: MistakeVariant[];
  error: string;
  tr?: { lang: Lang; summary: string; lesson: string; variants: MistakeVariant[] } | null;
};
/** Shown instead of the original; what is sent and graded stays the original. */
export type QuestionTr = { lang: Lang; stem: string; options: string[]; point?: string; answer?: string; explanation?: string };
export type Practice = {
  id: number;
  kind: "daily" | "chapter" | "mock" | "weekly" | "exam";
  course_id: number | null;
  title: string;
  time_limit_min: number;
  started_at: string;
  finished_at: string | null;
  score: number | null;
  checking: number;
  questions: Question[];
};
export type Exam = { id: number | null; course_id: number; title: string; at: string; source: "main" | "user" | "assignment" };
export type WeeklyPack = {
  id: number;
  week_start: string;
  label: string;
  status: "pending" | "running" | "done" | "failed" | "skipped";
  new_points: number;
  practice_id: number | null;
  score: number | null;
  path: string | null;
  text: string;
  tr?: Tr | null;
  error: string | null;
};
export type AnswerInput = { question_id: number; answer: string; seconds?: number };

export type Spans = [number, number][];
export type Brief = {
  id: number;
  title: string;
  course_code: string;
  course_name: string;
  due_at: string | null;
  lock_at: string | null;
  submission_types: string[];
  allowed_attempts: number | null;
  html_url: string | null;
  en: { text: string; highlights: Spans };
  zh: { text: string; highlights: Spans } | null;
  attachments: { name: string; size: number }[];
  ai_versions: { id: number; version: number; files: number; created_at: string }[];
};

export type ChatMessage = {
  id: number;
  speaker: "user" | "solver" | "main";
  kind?: "message" | "instruction";
  body: string;
  status: "pending" | "done" | "failed";
  created_at: string;
};
/** One line of the work log in the chat (REQUIREMENTS §4.12, ARCHITECTURE §13). */
export type WorkStep = {
  at: string;
  role: Role;
  kind: string;
  text: string;
  detail: { state?: string; round?: number; action?: string; node?: string; what?: string };
};
export type RunActivity = {
  run: { id: number; status: string; started_at: string; finished_at: string | null } | null;
  steps: WorkStep[];
  activity_total: number;
  queue: { ahead: number; running: number; limit: number; blocked: UsageBlock } | null;
};
export type Slide = { id: number; title: string };

/* Learning units of the course workspace (REQUIREMENTS §4.10.0). */
export type UnitPart = {
  file_id: number;
  title: string;
  page_from: number | null;
  page_to: number | null;
  readable: boolean;
  downloaded: boolean;
};
export type Unit = {
  id: number;
  title: string;
  edited: boolean;
  points: number;
  questions: number;
  due: number;
  parts: UnitPart[];
  // A lesson cut by the Coach (REQUIREMENTS §4.15).
  lesson?: boolean;
  minutes?: number | null;
  goals?: string[];
  stage?: number | null;
  stage_title?: string;
  has_brief?: boolean;
  done?: boolean;
  // REQUIREMENTS §4.15 分轻重: a minor lesson is in the path once the student opened it.
  weight?: "core" | "normal" | "minor";
  chosen?: boolean;
};
export type Units = { units: Unit[]; other: { points: number; questions: number; due: number }; created?: number };
/* The prompt compiler (ARCHITECTURE 9.1). */
export type Subject = { id: string; en: string; zh: string; area_en: string; area_zh: string };
export type CourseSubject = { subject: string | null; secondary: string[]; by: "main" | "similarity" | "user" | null };
export type LabBrief = { folder: string; body: string; created_at: string; tr?: Tr | null };
export type UnitPartInput = { file_id: number; page_from?: number | null; page_to?: number | null };
export type CourseChatMessage = {
  id: number;
  speaker: "user" | "coach" | "main";
  kind: "message" | "plan" | "open_slides" | "learning";
  body: string;
  status: "pending" | "done" | "failed";
  created_at: string;
  slides?: Slide[];
};
export type Profile = { name: string; student_id: string; email: string; notes: string };

export type AgentState = {
  role: Role;
  state: "working" | "idle" | "sleeping";
  task: string;
  assignment_id: number | null;
  course_id: number | null;
};
export type UsageWindow = { pct: number; minutes: number | null; resets_at: number | null };
type UsageScale = { usd: number | null; windows: number | null; windows_range: [number, number] | null };
export type UsageTotal = UsageScale & { calls: number; input: number; cached: number; output: number; unpriced: number };
export type UsageRow = UsageScale & { role: Role; kind: string; model: string; calls: number; failed: number; input: number; cached: number; output: number };
export type UsageDay = { date: string; tokens: number; calls: number };
export type UsageBlock = "paused" | "daily" | "window" | "week" | null;
export type Usage = {
  windows: { plan: string; read_at: string; primary: UsageWindow | null; secondary: UsageWindow | null } | null;
  windows_error: string | null;
  size: { credits: number; usd: number; measured_at: string; plan: string } | null;
  today: UsageTotal;
  week: UsageTotal;
  rows: UsageRow[];
  days: UsageDay[];
  limits: {
    paused: boolean;
    daily_tokens: number;
    background_5h_pct: number;
    background_week_pct: number;
    cny_per_usd: number;
    tokens_today: number;
  };
  blocked: Record<"background" | "start" | "ask", UsageBlock>;
  prices: { checked: string; sources: string[] };
};
export type Agents = { agents: AgentState[]; edges: { from: Role; to: Role; active: boolean; back: boolean }[] };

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

export type Documents = { task: string; study: { name: string; text: string; tr?: Tr | null }[]; attachments: string[] };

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
  // A shell whose window has no system material behind it (Linux, DESIGN §4.1).
  let solid = params.get("material") === "0";
  try {
    if (solid) sessionStorage.setItem("linja-solid", "1");
    solid = solid || sessionStorage.getItem("linja-solid") === "1";
  } catch {
    /* the class below still applies for this page */
  }
  if (solid) document.documentElement.classList.add("solid");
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
  hideAssignment: (id: number, hidden: boolean) => call<{ id: number; hidden: boolean }>("PUT", `/api/assignments/${id}/hidden`, { hidden }),
  assignments: (all = false) => call<AssignmentSummary[]>("GET", `/api/assignments${all ? "?all=true" : ""}`),
  flow: (id: number) => call<Flow>("GET", `/api/assignments/${id}/flow`),
  brief: (id: number) => call<Brief>("GET", `/api/assignments/${id}/brief`),
  translate: (id: number) => call<Brief>("POST", `/api/assignments/${id}/translate`),
  agents: () => call<Agents>("GET", "/api/agents"),
  areaFiles: (id: number, area: string) => call<{ path: string; size: number }[]>("GET", `/api/assignments/${id}/area/${area}`),
  viewText: (src: ViewSource) => call<{ text: string; format: string }>("GET", `/api/view?${viewQuery(src)}&text=true`),
  viewBlob: async (src: ViewSource): Promise<string> => {
    const res = await fetch(`/api/view?${viewQuery(src)}`, { headers: { Authorization: `Bearer ${token()}` } });
    if (res.status === 401) throw new AuthError();
    if (!res.ok) throw new Error(res.statusText);
    return URL.createObjectURL(await res.blob());
  },
  libraryDownload: (fileId: number) => call<{ path: string }>("POST", `/api/library/${fileId}/download`),
  // Everything listed for a course; a history course has its list read first (2026-11-22).
  libraryDownloadAll: (courseId: number) =>
    call<{ started: boolean }>("POST", `/api/courses/${courseId}/library/download-all`),
  libraryDownloadMany: (courseId: number, category: string, folder?: string) =>
    call<{ queued: number }>("POST", `/api/courses/${courseId}/library/download`, { category, folder }),
  chat: (id: number) => call<ChatMessage[]>("GET", `/api/assignments/${id}/chat`),
  activity: (id: number) => call<RunActivity>("GET", `/api/assignments/${id}/activity`),
  // then: the work starts with these words ("从头重做" / "在原来的基础上继续", REQUIREMENTS §4.12).
  sendChat: (id: number, text: string, then: "" | "redo" | "carry_on" = "") =>
    call<{ reply_id: number }>("POST", `/api/assignments/${id}/chat`, { text, then }),
  revise: (id: number) => call<{ queued: number }>("POST", `/api/assignments/${id}/revise`),
  openFolder: (kind: "assignment" | "course" | "library" | "term" | "version", id: number, area = "folder", path = "") =>
    call<{ opened: string }>("POST", "/api/open", { kind, id, area, path }),
  slidePdf: async (fileId: number): Promise<string> => {
    // The PDF needs the auth header, so it is fetched and shown from a blob URL.
    const res = await fetch(`/api/library/${fileId}/pdf`, { headers: { Authorization: `Bearer ${token()}` } });
    if (res.status === 401) throw new AuthError();
    if (!res.ok) throw new Error(res.statusText);
    return URL.createObjectURL(await res.blob());
  },
  courses: () => call<Course[]>("GET", "/api/courses"),
  courseHistory: () => call<Course[]>("GET", "/api/courses/history"),
  orderCourses: (ids: number[]) => call<Course[]>("POST", "/api/courses/order", { ids }),
  setCourseHidden: (id: number, value: boolean) =>
    call<{ current: Course[]; history: Course[] }>("POST", `/api/courses/${id}/hidden`, { value }),
  setCoursePinned: (id: number, value: boolean) =>
    call<{ current: Course[]; history: Course[] }>("POST", `/api/courses/${id}/pinned`, { value }),
  courseSlides: (courseId: number) => call<Slide[]>("GET", `/api/courses/${courseId}/slides`),
  courseChat: (courseId: number) => call<CourseChatMessage[]>("GET", `/api/courses/${courseId}/chat`),
  // slide_id: the slide open next to the chat; the Coach reads it first (ARCHITECTURE §13).
  sendCourseChat: (courseId: number, text: string, slideId?: number) =>
    call<{ reply_id: number }>("POST", `/api/courses/${courseId}/chat`, { text, slide_id: slideId ?? null }),
  library: (courseId: number) => call<Library>("GET", `/api/courses/${courseId}/library`),
  libraryPreview: (fileId: number) =>
    call<{ id: number; title: string; path: string | null; text: string; truncated: boolean }>("GET", `/api/library/${fileId}`),
  knowledge: (courseId: number) => call<Knowledge>("GET", `/api/courses/${courseId}/knowledge`),
  learn: (courseId: number) => call<{ batch_id: number }>("POST", `/api/courses/${courseId}/learn`),
  practiceSummary: () => call<{ today: number; reviews: number; exams: Exam[] }>("GET", "/api/practice/summary"),
  mistakes: (courseId?: number) =>
    call<Question[]>("GET", `/api/practice/mistakes${courseId ? `?course_id=${courseId}` : ""}`),
  saveMistake: (pid: number, qid: number) => call<{ saved: boolean }>("POST", `/api/practice/${pid}/mistakes/${qid}`),
  retryMistake: (qid: number) => call<{ saved: boolean }>("POST", `/api/practice/mistakes/${qid}/retry`),
  subjects: () => call<Subject[]>("GET", "/api/subjects"),
  courseSubject: (courseId: number) => call<CourseSubject>("GET", `/api/courses/${courseId}/subject`),
  setCourseSubject: (courseId: number, subject: string) =>
    call<CourseSubject>("PATCH", `/api/courses/${courseId}/subject`, { subject, secondary: [] }),
  organizeCourse: (courseId: number) => call<{ started: boolean }>("POST", `/api/courses/${courseId}/organize`),
  courseLabs: (courseId: number) => call<LabBrief[]>("GET", `/api/courses/${courseId}/labs`),
  rewriteLab: (courseId: number, folder: string) =>
    call<{ started: boolean }>("POST", `/api/courses/${courseId}/labs/brief`, { folder }),
  courseUnits: (courseId: number) => call<Units>("GET", `/api/courses/${courseId}/units`),
  learnChoice: () => call<LearnChoice>("GET", "/api/courses/learn-choice"),
  chooseLearning: (chosen: number[], asked: number[]) => call<LearnChoice>("POST", "/api/courses/learn-choice", { chosen, asked }),
  stopLearning: (courseId: number) => call<LearnChoice>("POST", `/api/courses/${courseId}/learn/stop`),
  selfCourseNew: (name: string, goal = "") => call<SelfCourse>("POST", "/api/self-courses", { name, goal }),
  selfCourse: (id: number) => call<SelfCourse>("GET", `/api/self-courses/${id}`),
  selfScan: (id: number) => call<{ started: boolean }>("POST", `/api/self-courses/${id}/scan`),
  selfReread: (id: number, fileId: number) => call<SelfCourse>("POST", `/api/self-courses/${id}/files/${fileId}/reread`),
  selfReplan: (id: number) => call<{ started: boolean }>("POST", `/api/self-courses/${id}/replan`),
  selfScope: (id: number, parts: { file_id: number; from: number; to: number; depth: Depth }[]) =>
    call<SelfCourse & { problems: string[] }>("PUT", `/api/self-courses/${id}/scope`, { parts }),
  selfPlan: (id: number, text: string) => call<SelfCourse["plan"]>("POST", `/api/self-courses/${id}/plan`, { text }),
  selfCollect: (id: number, topic: string, details = "") => call<{ started: boolean }>("POST", `/api/self-courses/${id}/collect`, { topic, details }),
  lessonsToday: () => call<TodayLesson[]>("GET", "/api/lessons/today"),
  unitBrief: (id: number) => call<{ id: number; brief: string; writing: boolean; reading?: number }>("GET", `/api/units/${id}/brief`),
  unitDone: (id: number, done: boolean) => call<{ id: number; done: boolean }>("POST", `/api/units/${id}/done`, { done }),
  say: (text: string, courseId: number | null = null) => call<SayResult>("POST", "/api/say", { text, course_id: courseId }),
  skipPoint: (pointId: number, reason: SkipReason) => call<{ point: number; questions: number }>("POST", `/api/points/${pointId}/skip`, { reason }),
  restorePoint: (pointId: number) => call<{ restored: boolean }>("DELETE", `/api/points/${pointId}/skip`),
  skips: (courseId: number | null, q = "") =>
    call<SkippedPoint[]>("GET", `/api/skips?${new URLSearchParams({ ...(courseId ? { course: String(courseId) } : {}), q }).toString()}`),
  params: () => call<{ params: Param[]; changes: ParamChange[]; languages: string[] }>("GET", "/api/params"),
  setParam: (key: string, value: unknown) => call<{ key: string; value: unknown }>("PUT", `/api/params/${encodeURIComponent(key)}`, { value }),
  undoParam: (changeId: number) => call<{ undone: boolean }>("POST", `/api/params/changes/${changeId}/undo`),
  proposeUnits: (courseId: number) => call<Units>("POST", `/api/courses/${courseId}/units/propose`),
  createUnit: (courseId: number, title: string) => call<Units>("POST", `/api/courses/${courseId}/units`, { title }),
  orderUnits: (courseId: number, ids: number[]) => call<Units>("POST", `/api/courses/${courseId}/units/order`, { ids }),
  renameUnit: (unitId: number, title: string) => call<Units>("PATCH", `/api/units/${unitId}`, { title }),
  setUnitParts: (unitId: number, parts: UnitPartInput[]) => call<Units>("PUT", `/api/units/${unitId}/parts`, { parts }),
  deleteUnit: (unitId: number) => call<Units>("DELETE", `/api/units/${unitId}`),
  unitKnowledge: (unitId: number) => call<{ points: (KnowledgePoint & { chapter: string })[] }>("GET", `/api/units/${unitId}/knowledge`),
  unitMistakes: (unitId: number) => call<Question[]>("GET", `/api/units/${unitId}/mistakes`),
  setFileCategory: (fileId: number, category: string) => call<{ category: string }>("PATCH", `/api/library/${fileId}`, { category }),
  startPractice: (body: { kind: Practice["kind"]; course_id?: number; unit_id?: number; chapter?: string; count?: number; time_limit_min?: number }) =>
    call<Practice>("POST", "/api/practice", body),
  practice: (id: number) => call<Practice>("GET", `/api/practice/${id}`),
  answer: (id: number, input: AnswerInput) => call<Question>("POST", `/api/practice/${id}/answer`, input),
  peek: (id: number, questionId: number) => call<Question>("POST", `/api/practice/${id}/peek`, { question_id: questionId }),
  judge: (id: number, questionId: number, knew: boolean) =>
    call<Question>("POST", `/api/practice/${id}/judge`, { question_id: questionId, knew }),
  explain: (questionId: number, asked: string, practiceId?: number) =>
    call<NonNullable<Question["explained"]>>("POST", `/api/questions/${questionId}/explain`, { asked, practice_id: practiceId ?? null }),
  checkPractice: (id: number, answers: AnswerInput[]) => call<Practice>("POST", `/api/practice/${id}/check`, { answers }),
  finishPractice: (id: number) => call<Practice>("POST", `/api/practice/${id}/finish`),
  weekly: (courseId: number) => call<WeeklyPack[]>("GET", `/api/courses/${courseId}/weekly`),
  exams: (courseId: number) => call<Exam[]>("GET", `/api/courses/${courseId}/exams`),
  addExam: (courseId: number, title: string, date: string) =>
    call<Exam[]>("POST", `/api/courses/${courseId}/exams`, { title, date }),
  deleteExam: (courseId: number, examId: number) => call<Exam[]>("DELETE", `/api/courses/${courseId}/exams/${examId}`),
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
  backends: () => call<BackendInfo[]>("GET", "/api/backends"),
  setApiKey: (kind: string, key: string) => call<{ stored: boolean }>("PUT", `/api/backends/${kind}/key`, { key }),
  models: () => call<ModelsView>("GET", "/api/backends/models"),
  modelsTest: () => call<ModelsView>("POST", "/api/backends/models/test"),
  modelsSetup: (force: boolean) => call<ModelsView>("POST", "/api/backends/models/setup", { value: force }),
  localModels: () => call<{ servers: LocalServer[] }>("GET", "/api/backends/local/models"),
  codexLogin: () => call<{ started: boolean; url: string | null }>("POST", "/api/backends/codex/login"),
  deleteApiKey: (kind: string) => call<{ stored: boolean }>("DELETE", `/api/backends/${kind}/key`),
  aiCheck: (kind: string, only: string[] = []) => call<AiCheck>("POST", `/api/backends/${kind}/check`, { only }),
  aiCheckState: (kind: string) => call<AiCheck>("GET", `/api/backends/${kind}/check`),
  testApi: (kind: string) =>
    call<{ ok: boolean; model?: string; reply?: string; error?: string; assigned?: Record<string, string> }>("POST", `/api/backends/${kind}/test`),
  pet: (focus = false, after = -1) => call<PetState>("GET", `/api/pet?focus=${focus}&after=${after}`),
  petGrowth: () => call<PetGrowth>("GET", "/api/pet/growth"),
  petRoster: () => call<PetRosterEntry[]>("GET", "/api/pet/roster"),
  petUnlocks: () => call<PetUnlocks>("GET", "/api/pet/unlocks"),
  petChoose: (pet: PetId) => call<PetUnlocks>("POST", "/api/pet/choose", { pet }),
  homeSay: (text: string) => call<SayResult & { answered?: boolean; reply_id?: number }>("POST", "/api/home/say", { text }),
  petChat: () => call<PetChatLine[]>("GET", "/api/pet/chat"),
  petChatPost: (text: string) => call<{ reply_id: number }>("POST", "/api/pet/chat", { text }),
  petInteract: (action: PetInteraction) => call<PetGrowth>("POST", `/api/pet/growth/interactions/${action}`),
  petFeed: (snack: string) => call<PetGrowth>("POST", `/api/pet/growth/feed/${snack}`),
  petBuy: (item: string) => call<PetGrowth>("POST", `/api/pet/growth/buy/${item}`),
  petWear: (item: string) => call<PetGrowth>("POST", `/api/pet/growth/wear/${item}`),
  petMotions: (ids: string[]) => call<{ fresh: string[] }>("POST", "/api/pet/growth/motions", { ids }),
  petSpirits: () => call<Spirits>("GET", "/api/pet/spirits"),
  petFollow: (spirit: number | null) => call<PetGrowth>("POST", "/api/pet/spirits/follow", { spirit }),
  petBattle: (courseId: number | null, unitId: number | null) => call<Battle>("POST", "/api/pet/battles", { course_id: courseId, unit_id: unitId }),
  petBattleView: (id: number) => call<Battle>("GET", `/api/pet/battles/${id}`),
  petBattleAnswer: (id: number, answer: string, seconds: number) => call<Battle>("POST", `/api/pet/battles/${id}/answer`, { answer, seconds }),
  petBattleLeave: (id: number) => call<{ left: number }>("POST", `/api/pet/battles/${id}/leave`),
  petLine: (focus = false) => call<PetLine | null>("GET", `/api/pet/line${focus ? "?focus=true" : ""}`),
  petQuizQuestion: (questionId: number) =>
    call<{ question_id: number; kind: "true_false" | "choice"; stem: string; options: string[] }>("GET", `/api/pet/quiz/${questionId}`),
  petQuiz: (questionId: number, answer: string) =>
    call<{ correct: boolean; answer: string; explanation: string; kind: string }>("POST", "/api/pet/quiz", {
      question_id: questionId,
      answer,
    }),
  petQuiet: () => call<{ quiet: boolean }>("POST", "/api/pet/quiet"),
  settings: () => call<Settings>("GET", "/api/settings"),
  usage: () => call<Usage>("GET", "/api/usage"),
  usageBlocked: () => call<Usage["blocked"]>("GET", "/api/usage/blocked"),
  refreshUsage: () => call<Usage>("POST", "/api/usage/refresh"),
  updateSettings: (changes: Record<string, unknown>) => call<Settings>("PATCH", "/api/settings", changes),
  canvasLogin: (secret: string) => call<{ logged_in: boolean; courses: number }>("POST", "/api/sources/canvas/login", { secret }),
  canvasSchools: (q: string) =>
    call<{ schools: School[]; tried: string[] }>("GET", `/api/sources/canvas/schools?q=${encodeURIComponent(q)}`),
  canvasLogout: () => call<{ logged_in: boolean }>("DELETE", "/api/sources/canvas/login"),
  phone: () => call<PhoneStatus>("GET", "/api/phone"),
  phoneStart: () => call<PhoneStatus>("POST", "/api/phone/start"),
  phoneStop: () => call<{ open: boolean }>("POST", "/api/phone/stop"),
  phoneFirewall: () => call<{ asked: boolean }>("POST", "/api/phone/firewall"),
  phoneExport: () => call<{ path: string }>("POST", "/api/phone/export"),
  update: () => call<UpdateInfo>("GET", "/api/update"),
  syncStatus: () => call<SyncStatus>("GET", "/api/sync/status"),
  startSync: (workspace: string) => call<SyncStatus>("POST", "/api/sync/start", { workspace }),
  sync: () => call<{ new: number; changed: number; unchanged: number }>("POST", "/api/sources/canvas/sync", {}),
  mine: (id: number) => call<MineStatus>("GET", `/api/assignments/${id}/mine`),
  mineSeed: (id: number, artifactId: number) => call<MineStatus>("POST", `/api/assignments/${id}/mine/seed/${artifactId}`),
  mineSnapshot: (id: number) => call<{ artifact_id: number; version: number }>("POST", `/api/assignments/${id}/mine/snapshot`),
};

/** Re-run `onChange` whenever the backend records an event (SSE, no polling). */
export function subscribe(onChange: () => void): () => void {
  // One EventSource for the whole page, shared by every listener. A connection per
  // component exhausted the browser's 6 connections per host on busy pages, after
  // which every other request (loading a chat, sending a message) waited forever.
  listeners.add(onChange);
  ensureSource();
  return () => {
    listeners.delete(onChange);
  };
}

// Every event type the backend records (a backend test keeps this complete): any of
// them can change what a page shows, so all of them refresh the data.
const EVENT_TYPES = [
  "coach_check_failed",
  "content_translated",
  "course_chat",
  "exam_added",
  "exam_removed",
  "external_fetch_failed",
  "external_fetched",
  "learning_plan_failed",
  "language_changed",
  "learning_planned",
  "practice_checked",
  "pet_growth_changed",
  "pet_moment",
  "pet_chat",
  "background_failed",
  "course_created",
  "course_planned",
  "course_plan_asked",
  "lesson_brief",
  "lesson_chosen",
  "question_explained",
  "scope_changed",
  "scope_started",
  "version_cleaned",
  "lesson_done",
  "lessons_planned",
  "material_collected",
  "param_changed",
  "point_skipped",
  "searcher_note",
  "ai_checked",
  "roles_assigned",
  "models_surveyed",
  "learning_chosen",
  "learning_stopped",
  "assignments_sorted",
  "learning_request_failed",
  "pet_visibility",
  "scan_reading",
  "distill_failed",
  "canvas_session_lost",
  "canvas_session_restored",
  "mistake_saved",
  "mistake_explained",
  "mistake_explanation_failed",
  "weekly_pack_failed",
  "weekly_pack_queued",
  "weekly_pack_ready",
  "main_decision_rejected",
  "main_decided",
  "solver_activity",
  "main_report_failed",
  "auto_retry",
  "assignment_added_locally",
  "assignment_changed",
  "assignment_discovered",
  "assignment_file_failed",
  "assignment_files_found",
  "candidate_set",
  "canvas_logged_in",
  "chat_continue",
  "chat_continue_skipped",
  "chat_message",
  "coach_grading_failed",
  "course_context_changed",
  "deadline_reminder",
  "executor_error",
  "fallback_policy_set",
  "learning_finished",
  "library_download_failed",
  "learning_requested",
  "learning_started",
  "library_changed",
  "library_tidy_failed",
  "library_listing_failed",
  "course_subject",
  "course_organized",
  "lab_brief_failed",
  "library_listing_problems",
  "courses_reordered",
  "term_changed",
  "update_changed",
  "term_folder_failed",
  "course_list_changed",
  "questions_retired",
  "mine_changed",
  "mine_seeded",
  "mine_snapshot",
  "practice_finished",
  "practice_started",
  "quotes_rejected",
  "referenced_file_failed",
  "referenced_file_fetched",
  "revision_failed",
  "revision_skipped_limit",
  "run_finished",
  "run_interrupted",
  "run_queued",
  "run_reread",
  "run_resumed",
  "run_revising",
  "run_started",
  "state_changed",
  "submission_refused",
  "submission_retry",
  "submission_status",
  "sync_auth_failed",
  "sync_completed",
  "sync_failed",
  "todo_added",
  "todo_resolved",
  "usage_limited",
  "usage_settings_changed",
  "translation_failed",
  "translation_ready",
  "urgent_notification",
  "wake_detected",
];
const listeners = new Set<() => void>();
let watching = false;
let burst: number | undefined;
let missed = false; // events arrived while the window was hidden

function onEvent(): void {
  // A hidden window (tray, minimised) refreshes nothing; it catches up once when shown
  // again (DESIGN §7 丝滑). A Solver run sends an event every few seconds.
  if (document.hidden) {
    missed = true;
    return;
  }
  window.clearTimeout(burst);
  // Coalesce bursts of events into one refresh for everyone.
  burst = window.setTimeout(() => listeners.forEach((fn) => fn()), 120);
}

/** A browser allows six connections to one host, and every open event stream takes one for
 * good: with a window per course, the seventh window could load nothing (2026-11-24). So one
 * window holds the stream for all of them and passes the events on; when it closes, the
 * browser hands the lock, and with it the stream, to another window. */
function ensureSource(): void {
  if (watching) return;
  watching = true;
  document.addEventListener("visibilitychange", () => {
    if (!document.hidden && missed) {
      missed = false;
      listeners.forEach((fn) => fn());
    }
  });
  const channel = "BroadcastChannel" in window ? new BroadcastChannel("linja.events") : null;
  const open = () => {
    const source = new EventSource(`/api/events?token=${encodeURIComponent(token())}&after=-1`);
    const handler = () => {
      channel?.postMessage(0);
      onEvent();
    };
    source.onmessage = handler;
    for (const name of EVENT_TYPES) source.addEventListener(name, handler);
  };
  if (!channel || !navigator.locks) {
    open();
    return;
  }
  channel.onmessage = onEvent;
  void navigator.locks.request("linja.events", () => {
    open();
    onEvent(); // whatever happened between two holders
    return new Promise<never>(() => undefined); // held until the window closes
  });
}

/** True inside the desktop shell, where linja:// links reach the shell (ARCHITECTURE §14). */
export function inShell(): boolean {
  return document.documentElement.classList.contains("in-shell");
}
