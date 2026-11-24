import { useEffect, useState } from "react";
import { api, type Usage, type UsageDay, type UsageRow, type UsageTotal, type UsageWindow } from "../api";
import { AgentFace } from "../components/AgentFace";
import { localDay, localTime, t } from "../i18n";
import { useData } from "../useData";
import { Feedback } from "./Feedback";

/* What the AI costs and what holds it back (REQUIREMENTS §7.1, DESIGN 用量, owner
 * 2026-11-23). Every number comes from the backend; this page only words and draws it. */

export function UsagePage() {
  const { data, error, authError, reload } = useData(api.usage, []);
  if (!data) return <Feedback error={error} authError={authError} />;
  return (
    <div className="stack usage-page">
      <h1>{t("usage.title")}</h1>
      <UsageNotice blocked={data.blocked} />
      <Windows u={data} onRead={reload} />
      <div className="usage-cards">
        <Total title={t("usage.today")} total={data.today} />
        <Total title={t("usage.week")} total={data.week} />
      </div>
      <section className="section" aria-labelledby="usage-days">
        <h2 id="usage-days">{t("usage.days")}</h2>
        <Days days={data.days} />
      </section>
      <section className="section" aria-labelledby="usage-rows">
        <h2 id="usage-rows">{t("usage.rows")}</h2>
        <Rows rows={data.rows} />
        <p className="muted small">
          {t("usage.priceNote", { date: data.prices.checked })}{" "}
          {data.prices.sources.map((s) => (
            <a key={s} className="usage-source" href={s} target="_blank" rel="noreferrer">
              {new URL(s).hostname}
            </a>
          ))}
        </p>
      </section>
      <Limits key={JSON.stringify({ ...data.limits, tokens_today: 0 })} u={data} reload={reload} />
    </div>
  );
}

/** Why AI work is waiting, wherever that matters (Today and this page). */
export function UsageNotice({ blocked }: { blocked: Usage["blocked"] }) {
  const reason = blocked.ask ?? blocked.background;
  if (!reason) return null;
  return (
    <p className="card usage-notice" role="status">
      {t(`usage.blocked.${reason}`)}
    </p>
  );
}

/** For pages that do not show usage themselves. */
export function UsageBanner() {
  const { data } = useData(api.usageBlocked, []);
  return data ? <UsageNotice blocked={data} /> : null;
}

function Windows({ u, onRead }: { u: Usage; onRead: () => void }) {
  const [busy, setBusy] = useState(false);
  const read = () => {
    setBusy(true);
    void api
      .refreshUsage()
      .then(onRead, onRead)
      .finally(() => setBusy(false));
  };
  const w = u.windows;
  return (
    <section className="card stack">
      <div className="card-row">
        <h2>{t("usage.plan", { plan: t(`usage.plan.${w?.plan || "unknown"}`) })}</h2>
        <button className="button" type="button" disabled={busy} onClick={read}>
          {t(busy ? "usage.reading" : "usage.read")}
        </button>
      </div>
      {w ? (
        <>
          <Meter label={t("usage.window5h")} w={w.primary} stopAt={u.limits.background_5h_pct} />
          <Meter label={t("usage.windowWeek")} w={w.secondary} stopAt={u.limits.background_week_pct} />
          <p className="muted small">{t("usage.readAt", { at: localTime(w.read_at) })}</p>
        </>
      ) : (
        <p className="muted">{t("usage.noReading")}</p>
      )}
      {u.windows_error && u.windows_error !== "waiting" && <p className="muted small">{t("usage.readFailed", { detail: u.windows_error })}</p>}
      <p className="small">
        {u.size
          ? t("usage.size", { credits: Math.round(u.size.credits), usd: u.size.usd.toFixed(2), at: localTime(u.size.measured_at) })
          : t("usage.sizeUnknown")}
      </p>
    </section>
  );
}

function Meter({ label, w, stopAt }: { label: string; w: UsageWindow | null; stopAt: number }) {
  if (!w) return <p className="muted small">{t("usage.noWindow", { label })}</p>;
  const pct = Math.max(0, Math.min(100, w.pct));
  return (
    <div className="stack stack-tight">
      <div className="card-row">
        <span>{label}</span>
        <span className="small">
          <strong>{t("usage.used", { pct: Math.round(pct) })}</strong>
          {w.resets_at ? <span className="muted"> · {t("usage.resets", { at: localTime(new Date(w.resets_at * 1000).toISOString()) })}</span> : null}
        </span>
      </div>
      <div className="meter" role="meter" aria-label={label} aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(pct)}>
        <span className={stopAt > 0 && pct >= stopAt ? "meter-fill is-over" : "meter-fill"} style={{ width: `${pct}%` }} />
        {stopAt > 0 && stopAt < 100 && <span className="meter-stop" style={{ left: `${stopAt}%` }} title={t("usage.stopsHere", { pct: stopAt })} />}
      </div>
    </div>
  );
}

function tokens(n: number): string {
  if (n >= 1_000_000) return `${(n / 1_000_000).toFixed(n >= 10_000_000 ? 0 : 1)}M`;
  if (n >= 1000) return `${(n / 1000).toFixed(n >= 100_000 ? 0 : 1)}k`;
  return String(n);
}

function money(usd: number | null): string {
  if (usd === null) return "–";
  return usd !== 0 && usd < 0.01 ? "<$0.01" : `$${usd.toFixed(2)}`;
}

function few(n: number): string {
  if (n === 0) return "0";
  if (n < 0.01) return "<0.01";
  return n < 10 ? n.toFixed(2) : n.toFixed(0);
}

/** The common scale in words: measured on this computer, else the published estimate. */
function scale(x: { windows: number | null; windows_range: [number, number] | null }): string {
  if (x.windows !== null) return few(x.windows);
  if (x.windows_range) {
    const [lo, hi] = x.windows_range;
    return few(lo) === few(hi) ? few(hi) : `${few(lo)}–${few(hi)}`;
  }
  return "–";
}

function Total({ title, total }: { title: string; total: UsageTotal }) {
  const basis = total.calls === 0 ? "usage.none" : total.windows !== null ? "usage.measured" : total.windows_range ? "usage.estimated" : "usage.noScale";
  return (
    <section className="card stack stack-tight">
      <h2>{title}</h2>
      <p className="usage-big">
        <span className="usage-number">{total.calls === 0 ? "0" : scale(total)}</span> <span className="muted">{t("usage.windows")}</span>
      </p>
      <p className="muted small">{t(basis)}</p>
      <p className="small">
        {t("usage.tokens", { n: tokens(total.input + total.output) })} · {money(total.usd)} · {t("usage.calls", { n: total.calls })}
      </p>
      {total.unpriced > 0 && <p className="muted small">{t("usage.unpriced", { n: total.unpriced })}</p>}
    </section>
  );
}

function Days({ days }: { days: UsageDay[] }) {
  const [over, setOver] = useState<number | null>(null);
  const max = Math.max(1, ...days.map((d) => d.tokens));
  const shown = over === null ? null : days[over];
  if (days.every((d) => d.tokens === 0)) return <p className="muted">{t("usage.noDays")}</p>;
  return (
    <div className="card">
      <div className="day-bars" role="img" aria-label={t("usage.daysLabel", { max: tokens(max) })} onMouseLeave={() => setOver(null)}>
        <span className="day-max muted small">{tokens(max)}</span>
        {days.map((d, i) => (
          <span key={d.date} className={over === i ? "day-slot is-over" : "day-slot"} onMouseEnter={() => setOver(i)}>
            <span className="day-bar" style={{ height: d.tokens ? `max(2px, ${(d.tokens / max) * 100}%)` : 0 }} />
            <span className="day-label muted">{(days.length - 1 - i) % 2 ? "" : localDay(d.date)}</span>
          </span>
        ))}
        {shown && over !== null && (
          <span
            className="day-tip"
            role="status"
            style={over > days.length / 2 ? { right: `${((days.length - over) / days.length) * 100}%` } : { left: `${((over + 1) / days.length) * 100}%` }}
          >
            <strong>{localDay(shown.date)}</strong>
            <span>{t("usage.tokens", { n: tokens(shown.tokens) })}</span>
            <span className="muted">{t("usage.calls", { n: shown.calls })}</span>
          </span>
        )}
      </div>
      <details>
        <summary className="muted small">{t("usage.asTable")}</summary>
        <table className="usage-table">
          <tbody>
            {days.map((d) => (
              <tr key={d.date}>
                <th scope="row">{localDay(d.date)}</th>
                <td>{tokens(d.tokens)}</td>
                <td>{t("usage.calls", { n: d.calls })}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
    </div>
  );
}

function Rows({ rows }: { rows: UsageRow[] }) {
  if (rows.length === 0) return <p className="muted">{t("usage.noDays")}</p>;
  return (
    <div className="card usage-scroll">
      <table className="usage-table">
        <thead>
          <tr>
            {["role", "model", "calls", "input", "cached", "output", "cost", "scale"].map((k) => (
              <th key={k} scope="col">
                {t(`usage.col.${k}`)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={`${r.role}-${r.kind}-${r.model}`}>
              <th scope="row">
                <span className="usage-role">
                  <AgentFace role={r.role} mood="idle" size={22} />
                  {t(`role.${r.role}`)}
                </span>
              </th>
              <td className="mono small">{r.model || t(`ai.kind.${r.kind}`)}</td>
              <td>
                {r.calls}
                {r.failed > 0 && <span className="muted small"> ({t("usage.failed", { n: r.failed })})</span>}
              </td>
              <td>{tokens(r.input)}</td>
              <td>{tokens(r.cached)}</td>
              <td>{tokens(r.output)}</td>
              <td>{r.usd === null ? t("usage.noPrice") : money(r.usd)}</td>
              <td>{scale(r)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Limits({ u, reload }: { u: Usage; reload: () => void }) {
  const [form, setForm] = useState(u.limits);
  const [note, setNote] = useState<string | null>(null);
  useEffect(() => {
    if (!note) return undefined;
    const timer = window.setTimeout(() => setNote(null), 4000);
    return () => window.clearTimeout(timer);
  }, [note]);
  const save = (changes: Record<string, unknown>) =>
    void api
      .updateSettings(changes)
      .then(() => {
        setNote(t("settings.saved"));
        reload();
      })
      .catch((e: unknown) => setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) })));
  const pct = (key: "background_5h_pct" | "background_week_pct") => (
    <label className="field">
      {t(`usage.limit.${key}`)}
      <span className="usage-slider">
        <input type="range" min={0} max={100} step={5} value={form[key]} onChange={(e) => setForm({ ...form, [key]: Number(e.target.value) })} />
        <span className="mono">{form[key] === 0 ? t("usage.limit.never") : `${form[key]}%`}</span>
      </span>
    </label>
  );
  return (
    <section className="section" aria-labelledby="usage-limits">
      <h2 id="usage-limits">{t("usage.limits")}</h2>
      <div className="card stack">
        <label className="check-row">
          <input type="checkbox" checked={u.limits.paused} onChange={() => save({ "usage.paused": !u.limits.paused })} />
          <span className="stack stack-tight">
            <strong>{t("usage.limit.paused")}</strong>
            <span className="muted small">{t("usage.limit.pausedHint")}</span>
          </span>
        </label>
        <label className="field">
          {t("usage.limit.daily_tokens")}
          <input
            className="input"
            type="number"
            min={0}
            step={10000}
            value={form.daily_tokens}
            onChange={(e) => setForm({ ...form, daily_tokens: Math.max(0, Math.round(Number(e.target.value) || 0)) })}
          />
          <span className="muted small">{t("usage.limit.dailyHint", { n: tokens(u.limits.tokens_today) })}</span>
        </label>
        {pct("background_5h_pct")}
        {pct("background_week_pct")}
        <p className="muted small">{t("usage.limit.backgroundHint")}</p>
        <label className="field">
          {t("usage.limit.cny")}
          <input className="input" type="number" min={0.1} step={0.01} value={form.cny_per_usd} onChange={(e) => setForm({ ...form, cny_per_usd: Number(e.target.value) })} />
        </label>
        <div className="card-row">
          <button
            className="button button-primary"
            type="button"
            onClick={() =>
              save({
                "usage.daily_tokens": form.daily_tokens,
                "usage.background_5h_pct": form.background_5h_pct,
                "usage.background_week_pct": form.background_week_pct,
                "usage.cny_per_usd": form.cny_per_usd,
              })
            }
          >
            {t("settings.save")}
          </button>
          {note && <span role="status">{note}</span>}
        </div>
      </div>
    </section>
  );
}
