import { Outlined } from "../components/Outline";
import { CheckUp } from "../components/CheckUp";
import { LearningRules } from "../components/LearningRules";
import { useEffect, useState } from "react";
import { api, inShell, ROLES, type BackendInfo, type LocalServer, type Settings } from "../api";
import { t } from "../i18n";
import { CanvasWindowLogin } from "../components/CanvasWindowLogin";
import { CanvasUrlField } from "../components/CanvasUrlField";
import { CodexCard } from "../components/CodexLogin";
import { FoundAI } from "../components/FoundAI";
import { PetBody } from "../components/PetBody";
import { PETS } from "../petKinds";
import { DefaultLanguage } from "../components/DefaultLanguage";
import { LangSwitch } from "../components/LangSwitch";
import { OpenFolder } from "../components/OpenFolder";
import { UpdateSection } from "../components/Update";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/** Settings: Canvas, when to start, AI limits (DESIGN.md §5). Secrets go straight to the
 * backend, which keeps them only in the OS keychain; this page never stores them. */
export function SettingsPage() {
  const { data, error, authError, reload } = useData(api.settings, []);
  if (!data) return <Feedback error={error} authError={authError} />;
  return (
    <Outlined>
      <h1>{t("settings.title")}</h1>
      <p className="muted mono small">{t("settings.workspace", { path: data.workspace })}</p>
      <TermSection s={data} reload={reload} />
      <LanguageSection s={data} reload={reload} />
      <ProfileSection s={data} reload={reload} />
      <ApiSection reload={reload} />
      <RolesSection s={data} reload={reload} />
      <LearningSection s={data} reload={reload} />
      <LearningRules />
      <PetSection s={data} reload={reload} />
      <CanvasSection s={data} reload={reload} />
      <GeneralSection s={data} reload={reload} />
      <UpdateSection auto={data.updates.auto} onAuto={() => void api.updateSettings({ "updates.auto": !data.updates.auto }).then(reload)} />
    </Outlined>
  );
}

/** The semester folder and its desktop shortcut (REQUIREMENTS §4.7.1). */
function TermSection({ s, reload }: { s: Settings; reload: () => void }) {
  const { term } = s;
  return (
    <section className="section" aria-labelledby="term">
      <h2 id="term">{t("term.title")}</h2>
      <div className="card stack stack-tight">
        {term.folder ? (
          <div className="card-row">
            <span className="stack stack-tight">
              <span>{term.term}</span>
              <span className="muted mono small">{term.folder}</span>
            </span>
            <OpenFolder kind="term" id={0} label={t("term.open")} />
          </div>
        ) : (
          <p className="muted">{t("term.none")}</p>
        )}
        {term.error && <p className="attention">{t("term.error", { detail: term.error })}</p>}
        <label className="check-row">
          <input
            type="checkbox"
            checked={term.desktop_shortcut}
            onChange={() => void api.updateSettings({ desktop_shortcut: !term.desktop_shortcut }).then(reload)}
          />
          <span className="stack stack-tight">
            <span>{t("term.shortcut")}</span>
            <span className="muted small">{t("term.shortcutHint")}</span>
          </span>
        </label>
      </div>
    </section>
  );
}

/** The default language, what is shown now (DESIGN §8), and whether earlier Chinese content
 * is translated too. */
function LanguageSection({ s, reload }: { s: Settings; reload: () => void }) {
  return (
    <section className="section" aria-labelledby="language">
      <h2 id="language">{t("settings.language")}</h2>
      <div className="card stack">
        <DefaultLanguage value={s.ui.default_language} onChanged={reload} />
        <div className="card-row">
          <span>{t("settings.showNow")}</span>
          <LangSwitch />
        </div>
        {s.translator.has_older && (
          <label className="check-row">
            <input
              type="checkbox"
              checked={s.translator.older}
              onChange={() => void api.updateSettings({ "translator.older": !s.translator.older }).then(reload)}
            />
            <span className="stack stack-tight">
              <span>{t("settings.translateOlder")}</span>
              <span className="muted small">{t("settings.translateOlderHint")}</span>
            </span>
          </label>
        )}
      </div>
    </section>
  );
}

function CanvasSection({ s, reload }: { s: Settings; reload: () => void }) {
  const [url, setUrl] = useState(s.canvas.base_url);
  const [auth, setAuth] = useState(s.canvas.auth);
  const [secret, setSecret] = useState("");
  const [message, setMessage] = useState<string | null>(null);

  const saveConnection = async () => {
    try {
      await api.updateSettings({ "canvas.base_url": url, "canvas.auth": auth });
      if (secret.trim()) {
        const r = await api.canvasLogin(secret);
        setMessage(t("settings.loginOk", { n: r.courses }));
      } else {
        setMessage(t("settings.saved"));
      }
    } catch (e) {
      setMessage(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
    } finally {
      setSecret(""); // never keep the secret in page state longer than needed
      reload();
    }
  };

  const sync = async () => {
    try {
      const r = await api.sync();
      setMessage(t("settings.syncDone", { new: r.new, changed: r.changed }));
    } catch (e) {
      setMessage(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
    }
  };

  return (
    <section className="section" aria-labelledby="canvas">
      <h2 id="canvas">{t("settings.canvas")}</h2>
      <div className="card">
        <p className={s.canvas.logged_in && !s.canvas.lost ? "status status-done" : "muted"}>
          {t(!s.canvas.logged_in ? "settings.loggedOut" : s.canvas.lost ? "settings.loginLost" : "settings.loggedIn")}
        </p>
        <CanvasUrlField value={url} onChange={setUrl} />
        <CanvasWindowLogin url={url} />
        {/* Pasting stays available, folded away inside the shell (REQUIREMENTS §5). */}
        <details className="paste" open={!inShell()}>
          <summary>{t("login.paste.summary")}</summary>
        <fieldset className="field">
          <legend>{t("settings.auth")}</legend>
          {(["cookie", "token"] as const).map((a) => (
            <label key={a}>
              <input type="radio" name="auth" checked={auth === a} onChange={() => setAuth(a)} /> {t(`settings.auth.${a}`)}
            </label>
          ))}
        </fieldset>
        <label className="field">
          {t("settings.secret")}
          <input className="input mono" type="password" autoComplete="off" value={secret} onChange={(e) => setSecret(e.target.value)} />
          <span className="muted small">{t("settings.secretHint")}</span>
        </label>
        </details>
        <div className="card-row">
          <button className="button button-primary" type="button" onClick={() => void saveConnection()}>
            {t("settings.login")}
          </button>
          {s.canvas.logged_in && (
            <>
              <button className="button" type="button" onClick={() => void sync()}>
                {t("settings.syncNow")}
              </button>
              <button className="button" type="button" onClick={() => void api.canvasLogout().then(reload)}>
                {t("settings.logout")}
              </button>
            </>
          )}
        </div>
        {message && <p role="status">{message}</p>}
      </div>
    </section>
  );
}

function GeneralSection({ s, reload }: { s: Settings; reload: () => void }) {
  const [form, setForm] = useState({
    trigger: s.trigger,
    sync_interval_hours: s.sync_interval_hours,
    model: s.backend.model ?? "",
    max_run_tokens: s.backend.max_run_tokens,
    max_run_minutes: s.backend.max_run_minutes,
  });
  const [saved, setSaved] = useState<string | null>(null);
  useEffect(() => {
    setSaved(null);
  }, [form]);

  const save = () =>
    void api
      .updateSettings({
        trigger: form.trigger,
        sync_interval_hours: form.sync_interval_hours,
        "backend.model": form.model,
        "backend.max_run_tokens": form.max_run_tokens,
        "backend.max_run_minutes": form.max_run_minutes,
      })
      .then(() => {
        setSaved(t("settings.saved"));
        reload();
      })
      .catch((e: unknown) => setSaved(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));

  const num = (key: keyof typeof form) => (e: React.ChangeEvent<HTMLInputElement>) =>
    setForm({ ...form, [key]: Number(e.target.value) });

  return (
    <section className="section" aria-labelledby="general">
      <h2 id="general">{t("settings.ai")}</h2>
      <div className="card">
        <fieldset className="field">
          <legend>{t("settings.trigger")}</legend>
          {(["ask", "manual"] as const).map((v) => (
            <label key={v}>
              <input type="radio" name="trigger" checked={form.trigger === v} onChange={() => setForm({ ...form, trigger: v })} />{" "}
              {t(`settings.trigger.${v}`)}
            </label>
          ))}
        </fieldset>
        <label className="field">
          {t("settings.syncInterval")}
          <input className="input" type="number" min={0} step={0.5} value={form.sync_interval_hours} onChange={num("sync_interval_hours")} />
        </label>
        <label className="field">
          {t("settings.model")}
          <input className="input mono" value={form.model} onChange={(e) => setForm({ ...form, model: e.target.value })} />
        </label>
        <label className="field">
          {t("settings.maxTokens")}
          <input className="input" type="number" min={0} value={form.max_run_tokens} onChange={num("max_run_tokens")} />
        </label>
        <label className="field">
          {t("settings.maxMinutes")}
          <input className="input" type="number" min={0} value={form.max_run_minutes} onChange={num("max_run_minutes")} />
        </label>
        <p className="muted small">{t("settings.packs", { names: s.packs.join(", ") })}</p>
        <div className="card-row">
          <button className="button button-primary" type="button" onClick={save}>
            {t("settings.save")}
          </button>
          {saved && <span role="status">{saved}</span>}
        </div>
      </div>
    </section>
  );
}

/** "AI 分工" (REQUIREMENTS §7 模型是选择题, DESIGN 设置): for each role, a service, a model and how hard
 * it thinks, all chosen from lists. The models are the ones LINJA tried on this account and that
 * answered; "Recommended setup" tries them again and lets Main pick a cheap setup that does the job. */
// A level Codex adds later is shown by its own name until it has words of ours.
const level = (x: string) => (t(`roles.effortLevel.${x}`) === `roles.effortLevel.${x}` ? x : t(`roles.effortLevel.${x}`));

function RolesSection({ s, reload }: { s: Settings; reload: () => void }) {
  const backends = useData(api.backends, []);
  const tried = useData(api.models, []);
  const [note, setNote] = useState<string | null>(null);
  const testing = tried.data?.testing ?? false;
  useEffect(() => {
    if (!testing) return undefined;
    const timer = window.setInterval(() => {
      tried.reload();
      reload();
    }, 3000);
    return () => window.clearInterval(timer);
  }, [testing, tried, reload]);
  // A role can use the CLI agent when it is installed and any API service that has a key.
  const kinds = (backends.data ?? []).filter((b) => (b.api ? b.logged_in : b.installed)).map((b) => b.name);
  const fail = (e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
  const change = (changes: Record<string, unknown>) =>
    void api
      .updateSettings(changes)
      .then(() => {
        setNote(t("settings.saved"));
        reload();
      })
      .catch(fail);
  // Every model tried: the ones that answered (with how fast), the ones only slow or unreachable during
  // the test (still selectable), and the ones the account refused (shown, not selectable).
  const working = (kind: string) => tried.data?.services[kind]?.models ?? [];
  const usableModel = (m: { ok: boolean; reason?: string }) => m.ok || m.reason === "timeout" || m.reason === "network";
  const label = (m: { id: string; ok: boolean; reason?: string; seconds?: number }) =>
    m.id + (m.ok && m.seconds ? ` · ${m.seconds}s` : "") + (!m.ok && m.reason ? ` · ${t(`roles.modelReason.${m.reason}`)}` : "");
  const recommended = () =>
    void api.modelsSetup(true).then(() => {
      setNote(t("roles.testing"));
      tried.reload();
    }, fail);
  return (
    <section className="section" aria-labelledby="roles">
      <h2 id="roles">{t("roles.title")}</h2>
      <p className="muted">{t("roles.intro")}</p>
      <div className="card-row">
        <button className="button button-primary" type="button" disabled={testing || kinds.length === 0} onClick={recommended}>
          {testing ? t("roles.testing") : t("roles.recommended")}
        </button>
        <button className="button" type="button" disabled={testing || kinds.length === 0} onClick={() => void api.modelsTest().then(() => tried.reload(), fail)}>
          {t("roles.retest")}
        </button>
        <span className="muted small">{t("roles.recommendedHint")}</span>
      </div>
      <div className="group">
        {ROLES.map((r) => {
          const choice = s.backend.roles[r];
          const kind = choice?.effective_kind ?? "codex";
          const models = working(kind);
          const current = choice?.model || "";
          const shownModels = current && !models.some((m) => m.id === current) ? [{ id: current, about: "", efforts: [], ok: true, error: "" }, ...models] : models;
          const efforts = shownModels.find((m) => m.id === (current || choice?.effective_model))?.efforts ?? [];
          return (
            <div key={r} className="row">
              <div className="role-row row-main">
                <span className="stack stack-tight">
                  <strong>
                    {t(`role.${r}`)} {choice?.auto && <span className="muted small">· {t("roles.auto")}</span>}
                  </strong>
                  <span className="muted small">{t(`roles.duty.${r}`)}</span>
                  {r === "solver" && <span className="muted small">{t("roles.solverNote")}</span>}
                </span>
                <select
                  className="input"
                  aria-label={t("roles.backend", { role: t(`role.${r}`) })}
                  value={kind}
                  disabled={kinds.length < 1}
                  onChange={(e) => change({ [`backend.roles.${r}.kind`]: e.target.value, [`backend.roles.${r}.model`]: "", [`backend.roles.${r}.effort`]: "" })}
                >
                  {[...new Set([kind, ...kinds])].map((k) => (
                    <option key={k} value={k}>
                      {t(`ai.kind.${k}`)}
                    </option>
                  ))}
                </select>
                <select
                  className="input"
                  aria-label={t("roles.model", { role: t(`role.${r}`) })}
                  value={current}
                  onChange={(e) => change({ [`backend.roles.${r}.model`]: e.target.value, [`backend.roles.${r}.effort`]: "" })}
                >
                  <option value="">{choice?.effective_model ? t("roles.defaultIs", { model: choice.effective_model }) : t("roles.defaultModel")}</option>
                  {shownModels.map((m) => (
                    <option key={m.id} value={m.id} title={m.error || m.about} disabled={!usableModel(m) && m.id !== current}>
                      {label(m)}
                    </option>
                  ))}
                </select>
                <select
                  className="input"
                  aria-label={t("roles.effort", { role: t(`role.${r}`) })}
                  value={choice?.effort ?? ""}
                  disabled={efforts.length === 0}
                  onChange={(e) => change({ [`backend.roles.${r}.effort`]: e.target.value })}
                >
                  <option value="">{t("roles.effortDefault")}</option>
                  {efforts.map((x) => (
                    <option key={x} value={x}>
                      {level(x)}
                    </option>
                  ))}
                </select>
              </div>
              {kind && !testing && models.length === 0 && tried.data && !tried.data.services[kind] && (
                <span className="muted small">{t("roles.notTried")}</span>
              )}
            </div>
          );
        })}
        {/* ARCHITECTURE §11 (owner, 2026-11-19): assignments side by side; learning always runs alongside. */}
        <div className="row">
          <div className="role-row row-main">
            <span className="stack stack-tight">
              <strong>{t("roles.parallel")}</strong>
              <span className="muted small">{t("roles.parallelHint")}</span>
            </span>
            <select
              className="input"
              aria-label={t("roles.parallel")}
              value={s.executor.parallel_runs}
              onChange={(e) => change({ "executor.parallel_runs": Number(e.target.value) })}
            >
              {[1, 2, 3, 4].map((n) => (
                <option key={n} value={n}>
                  {n}
                </option>
              ))}
            </select>
          </div>
        </div>
      </div>
      {note && (
        <p className="small" role="status">
          {note}
        </p>
      )}
    </section>
  );
}

/** "个人信息" (REQUIREMENTS §4.11): agents fill names, IDs and file names from it. */
function ProfileSection({ s, reload }: { s: Settings; reload: () => void }) {
  const [form, setForm] = useState(s.profile);
  const [note, setNote] = useState<string | null>(null);
  const fields = ["name", "student_id", "email", "notes"] as const;
  const save = () =>
    void api
      .updateSettings(Object.fromEntries(fields.map((f) => [`profile.${f}`, form[f]])))
      .then(() => {
        setNote(t("settings.saved"));
        reload();
      })
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  return (
    <section className="section" aria-labelledby="profile">
      <h2 id="profile">{t("profile.title")}</h2>
      <p className="muted">{t("profile.intro")}</p>
      <div className="card">
        {fields.map((f) => (
          <label key={f} className="field">
            {t(`profile.${f}`)}
            {f === "notes" ? (
              <textarea className="input" rows={2} value={form[f]} onChange={(e) => setForm({ ...form, [f]: e.target.value })} />
            ) : (
              <input className="input" value={form[f]} onChange={(e) => setForm({ ...form, [f]: e.target.value })} />
            )}
          </label>
        ))}
        <div className="card-row">
          <button className="button button-primary" type="button" onClick={save}>
            {t("settings.save")}
          </button>
          {note && <span role="status">{note}</span>}
        </div>
      </div>
    </section>
  );
}

/** "学习" (REQUIREMENTS §4.10, owner 2026-11-19): what the Coach may do on its own. */
function LearningSection({ s, reload }: { s: Settings; reload: () => void }) {
  const [note, setNote] = useState<string | null>(null);
  const flip = (key: "auto" | "run_code" | "external" | "collect") =>
    void api
      .updateSettings({ [`learning.${key}`]: !s.learning[key] })
      .then(() => {
        setNote(t("settings.saved"));
        reload();
      })
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  const runtimes = Object.entries(s.learning.runtimes)
    .filter(([, ok]) => ok)
    .map(([lang]) => lang);
  return (
    <section className="section" aria-labelledby="learning">
      <h2 id="learning">{t("learning.title")}</h2>
      <div className="card stack stack-tight">
        {(["auto", "run_code", "external", "collect"] as const).map((key) => (
          <label key={key} className="check-row">
            <input type="checkbox" checked={s.learning[key]} onChange={() => flip(key)} />
            <span className="stack stack-tight">
              <span>{t(`learning.${key}`)}</span>
              <span className="muted small">
                {key === "run_code"
                  ? t("learning.run_code_hint", { langs: runtimes.join(", ") || t("learning.none") })
                  : t(`learning.${key}_hint`)}
              </span>
            </span>
          </label>
        ))}
        {note && <span role="status">{note}</span>}
      </div>
    </section>
  );
}

/** "桌宠" (DESIGN §6, 五只桌宠): which of the five, in the form it has grown into; whether and how often she talks and quizzes, and her sounds. */
function PetSection({ s, reload }: { s: Settings; reload: () => void }) {
  const [note, setNote] = useState<string | null>(null);
  const roster = useData(api.petRoster, [s.pet.character]);
  const name = t(`petSettings.character.${s.pet.character ?? "berry"}`);
  const save = (changes: Record<string, unknown>) =>
    void api
      .updateSettings(changes)
      .then(() => {
        setNote(t("settings.saved"));
        reload();
      })
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  return (
    <section className="section" aria-labelledby="pet-settings">
      <h2 id="pet-settings">{t("petSettings.title")}</h2>
      <div className="card stack stack-tight">
        <div className="pet-pick" role="radiogroup" aria-label={t("petSettings.character")}>
          {PETS.map((c) => (
            <button
              key={c}
              type="button"
              role="radio"
              className="pet-pick-item"
              aria-checked={s.pet.character === c}
              disabled={roster.data?.find((r) => r.pet === c)?.unlocked === false}
              title={roster.data?.find((r) => r.pet === c)?.unlocked === false ? t("companion.pets.lockedHint") : undefined}
              onClick={() => save({ "pet.character": c })}
            >
              <span className="pet-pick-figure" aria-hidden="true">
                <PetBody pet={c} form={roster.data?.find((r) => r.pet === c)?.form ?? 1} motion={s.pet.character === c ? "wave" : null} />
              </span>
              <span className="stack stack-tight">
                <strong>{t(`petSettings.character.${c}`)}</strong>
                <span className="muted small">{t(`petSettings.character.${c}Hint`)}</span>
              </span>
            </button>
          ))}
        </div>
        <span className="muted small">{t("petSettings.formsHint")}</span>
        <div className="segmented" role="radiogroup" aria-label={t("petSettings.talk", { name })}>
          {(["off", "sometimes", "often"] as const).map((v) => (
            <button key={v} type="button" role="radio" aria-checked={s.pet.talk === v} onClick={() => save({ "pet.talk": v })}>
              {t(`petSettings.talk.${v}`)}
            </button>
          ))}
        </div>
        <span className="muted small">{t("petSettings.talkHint")}</span>
        <label className="check-row">
          <input type="checkbox" checked={s.pet.quiz} onChange={() => save({ "pet.quiz": !s.pet.quiz })} />
          <span className="stack stack-tight">
            <span>{t("petSettings.quiz", { name })}</span>
            <span className="muted small">{t("petSettings.quizHint")}</span>
          </span>
        </label>
        <label className="check-row">
          <input type="checkbox" checked={s.pet.sound} onChange={() => save({ "pet.sound": !s.pet.sound })} />
          <span className="stack stack-tight">
            <span>{t("petSettings.sound")}</span>
            <span className="muted small">{t("petSettings.soundHint")}</span>
          </span>
        </label>
        {s.pet.sound && (
          <div className="segmented" role="radiogroup" aria-label={t("petSettings.volume")}>
            {([20, 40, 60, 80, 100] as const).map((v) => (
              <button key={v} type="button" role="radio" aria-checked={s.pet.volume === v} onClick={() => save({ "pet.volume": v })}>
                {v}
              </button>
            ))}
          </div>
        )}
        {note && <span role="status">{note}</span>}
      </div>
    </section>
  );
}

/** "AI 服务" (REQUIREMENTS §7): DeepSeek, Doubao, Qwen, Kimi, GLM, OpenAI, Gemini,
 * Claude or any OpenAI-compatible address. Keys go to the keychain and are never shown again. */
function ApiSection({ reload }: { reload: () => void }) {
  const backends = useData(api.backends, []);
  const list = (backends.data ?? []).filter((b) => b.api);
  const programs = (backends.data ?? []).filter((b) => !b.api && b.installed && b.logged_in);
  // Not signed in, or not found (with what to install, and a word when only the desktop app is there).
  const toSignIn = (backends.data ?? []).filter((b) => !b.api && !b.logged_in);
  return (
    <section className="section" aria-labelledby="ai-services">
      <h2 id="ai-services">{t("ai.title")}</h2>
      <p className="muted">{t("ai.intro")}</p>
      <FoundAI />
      {toSignIn.map((b) => (
        <CodexCard key={b.name} b={b} onReady={backends.reload} />
      ))}
      {programs.map((b) => (
        <div key={b.name} className="card stack stack-tight">
          <strong>{b.name}</strong>
          <CheckUp kind={b.name} />
        </div>
      ))}
      <div className="group">
        {list.map((b) => (
          <ApiRow key={b.name} b={b} reload={() => {
            backends.reload();
            reload();
          }} />
        ))}
      </div>
      <p className="muted small">{t("ai.toolsNote")}</p>
    </section>
  );
}

/** Models already on this computer (Ollama, LM Studio) or the student's own server: picked, not typed. */
function LocalModels({ pick }: { pick: (server: string, model: string) => void }) {
  const [found, setFound] = useState<LocalServer[] | null>(null);
  const [looking, setLooking] = useState(false);
  const look = () => {
    setLooking(true);
    api
      .localModels()
      .then((r) => setFound(r.servers))
      .catch(() => setFound([]))
      .finally(() => setLooking(false));
  };
  return (
    <div className="stack stack-tight">
      <div className="card-row">
        <button className="button" type="button" disabled={looking} onClick={look}>
          {t(looking ? "ai.local.looking" : "ai.local.find")}
        </button>
      </div>
      {found && found.length === 0 && <p className="muted small">{t("ai.local.none")}</p>}
      {found?.map((s) => (
        <div key={s.url} className="stack stack-tight">
          <span className="small">
            {s.name} <span className="muted mono">{s.url}</span>
          </span>
          {s.models.length === 0 ? (
            <span className="muted small">{t("ai.local.noModels")}</span>
          ) : (
            <ul className="school-list">
              {s.models.map((m) => (
                <li key={m}>
                  <button type="button" className="school-pick" onClick={() => pick(s.url, m)}>
                    <span className="mono">{m}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      ))}
    </div>
  );
}

export function ApiRow({ b, reload }: { b: BackendInfo; reload: () => void }) {
  const [open, setOpen] = useState(false);
  const [key, setKey] = useState("");
  const [url, setUrl] = useState(b.base_url ?? "");
  const [model, setModel] = useState(b.model ?? "");
  const [note, setNote] = useState<string | null>(null);
  const fail = (e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
  // Pasting the key is the whole step (REQUIREMENTS §7.0): saved and tested at once.
  const saveKey = async (pasted: string) => {
    const k = pasted.trim();
    if (!k) return;
    try {
      await api.setApiKey(b.name, k);
      setKey("");
      reload();
      test();
    } catch (e) {
      fail(e);
    }
  };
  const pasteKey = () => {
    if (!navigator.clipboard?.readText) {
      setNote(t("ai.pasteByHand"));
      return;
    }
    navigator.clipboard.readText().then(
      (text) => (text.trim() ? void saveKey(text) : setNote(t("ai.clipboardEmpty"))),
      () => setNote(t("ai.pasteByHand")),
    );
  };
  const save = async () => {
    try {
      await api.updateSettings({ [`backend.api.${b.name}.base_url`]: url, [`backend.api.${b.name}.model`]: model });
      const newKey = key.trim();
      if (newKey) await api.setApiKey(b.name, newKey);
      setKey("");
      reload();
      // A new key is tried at once: the student should not have to ask whether it works.
      if (newKey) test();
      else setNote(t("settings.saved"));
    } catch (e) {
      fail(e);
    }
  };
  const test = () => {
    setNote(t("ai.testing"));
    api
      .testApi(b.name)
      .then((r) => {
        const roles = Object.keys(r.assigned ?? {});
        const given = roles.length ? " " + t("ai.assigned", { roles: roles.map((x) => t(`role.${x}`)).join(t("list.sep")) }) : "";
        setNote(r.ok ? t("ai.testOk", { model: r.model ?? "", reply: r.reply ?? "" }) + given : t("ai.testFail", { error: r.error ?? "" }));
      })
      .catch(fail);
  };
  return (
    <div className="row api-row" data-outline={t(`ai.kind.${b.name}`)}>
      <div className="row-main">
        <button type="button" className="api-head" aria-expanded={open} onClick={() => setOpen(!open)}>
          <span className={`api-logo api-${b.name}`} aria-hidden="true">
            {t(`ai.kind.${b.name}`).slice(0, 1)}
          </span>
          <strong>{t(`ai.kind.${b.name}`)}</strong>
          <span className={b.logged_in ? "status status-done" : "muted small"}>
            {b.logged_in ? t("ai.ready") : t(b.key_optional ? "ai.noModel" : "ai.noKey")}
          </span>
          {(b.model || b.recommended) && <span className="muted small mono">{b.model || b.recommended}</span>}
        </button>
        <span className="muted small api-how">{t(`ai.how.${b.name}`)}</span>
        {open && (
          <div className="stack stack-tight api-form">
            {b.name === "local" && (
              <LocalModels
                pick={(server, name) => {
                  setUrl(server);
                  setModel(name);
                  void api
                    .updateSettings({ "backend.api.local.base_url": server, "backend.api.local.model": name })
                    .then(() => (reload(), test()))
                    .catch(fail);
                }}
              />
            )}
            {b.key_page && !b.logged_in && (
              <ol className="key-steps small">
                <li>
                  <a className="button" href={b.key_page} target="_blank" rel="noreferrer">
                    {t("ai.openKeyPage", { name: t(`ai.kind.${b.name}`) })}
                  </a>{" "}
                  {t("ai.step.signIn")}
                </li>
                <li>{t("ai.step.create")}</li>
                <li>
                  <button className="button button-primary" type="button" onClick={pasteKey}>
                    {t("ai.pasteKey")}
                  </button>{" "}
                  {t("ai.step.paste")}
                </li>
              </ol>
            )}
            <label className="field">
              {t(b.key_optional ? "ai.keyOptional" : "ai.key")}
              <input
                className="input mono"
                type="password"
                autoComplete="off"
                value={key}
                placeholder={b.logged_in && !b.key_optional ? t("ai.keySaved") : t("ai.keyPlaceholder")}
                onChange={(e) => setKey(e.target.value)}
                onPaste={(e) => {
                  const text = e.clipboardData.getData("text");
                  if (text.trim() && !b.key_optional) {
                    e.preventDefault();
                    void saveKey(text);
                  }
                }}
              />
            </label>
            {/* The address is filled in and the model has a recommendation: most never open this. */}
            <details className="paste" open={!b.recommended && b.name !== "local"}>
              <summary>{t("ai.advanced")}</summary>
              <label className="field">
                {t("ai.url")}
                <input className="input mono" type="url" value={url} onChange={(e) => setUrl(e.target.value)} />
              </label>
              <label className="field">
                {t("ai.model")}
                <input
                  className="input mono"
                  value={model}
                  placeholder={b.recommended ? t("ai.modelRecommended", { model: b.recommended }) : (b.model_hint ?? "")}
                  onChange={(e) => setModel(e.target.value)}
                />
              </label>
            </details>
            <div className="card-row">
              <button className="button button-primary" type="button" onClick={() => void save()}>
                {t("settings.save")}
              </button>
              <button className="button" type="button" disabled={!b.logged_in && !b.key_optional} onClick={test}>
                {t("ai.test")}
              </button>
              {b.logged_in && (
                <button className="button" type="button" onClick={() => void api.deleteApiKey(b.name).then(reload).catch(fail)}>
                  {t("ai.removeKey")}
                </button>
              )}
            </div>
            {note && <p role="status">{note}</p>}
            {b.logged_in && <CheckUp kind={b.name} />}
          </div>
        )}
      </div>
    </div>
  );
}
