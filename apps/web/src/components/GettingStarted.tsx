import { api } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";

/** What is still to be set up, on Today, for someone who has just installed LINJA (DESIGN 新用户).
 * Gone once it is done. */
export function GettingStarted() {
  const settings = useData(api.settings, []);
  const backends = useData(api.backends, []);
  const sync = useData(api.syncStatus, []);
  const courses = useData(api.courses, []);
  if (!settings.data || !backends.data || !sync.data || !courses.data) return null;
  // Canvas is optional (REQUIREMENTS §4.15, 2026-11-26): a course of one's own is enough.
  const canvas = settings.data.canvas.logged_in;
  const steps = [
    { id: "ai", done: backends.data.some((b) => b.installed && b.logged_in) },
    { id: "course", done: courses.data.length > 0 },
    ...(canvas ? [{ id: "first", done: !sync.data.first }] : [{ id: "school", done: false, optional: true }]),
  ] as { id: string; done: boolean; optional?: boolean }[];
  if (steps.every((x) => x.done || x.optional)) return null;
  const next = steps.find((x) => !x.done && !x.optional) ?? steps[0]!;
  return (
    <section className="section" aria-labelledby="getting-started">
      <h2 id="getting-started">{t("start.title")}</h2>
      <ol className="group getting-started">
        {steps.map((x) => (
          <li className="row" key={x.id}>
            <span className={`start-mark${x.done ? " is-done" : ""}`} aria-hidden="true">
              {x.done ? "✓" : ""}
            </span>
            <div className="row-main">
              <span>{t(`start.${x.id}`)}</span>
              <span className="row-meta">{t(x.done ? "start.done" : x.optional ? "start.school.optional" : `start.${x.id}.hint`)}</span>
            </div>
            {x === next && x.id !== "first" && (
              <a className="button button-primary" href={x.id === "course" ? "#/courses" : "#/settings"}>
                {t(`start.${x.id}.go`)}
              </a>
            )}
            {x.optional && (
              <a className="button" href="#/settings">
                {t(`start.${x.id}.go`)}
              </a>
            )}
          </li>
        ))}
      </ol>
      <p className="muted small">{t("start.later")}</p>
    </section>
  );
}
