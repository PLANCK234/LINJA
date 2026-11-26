import { api, ROLES, type AgentState, type Agents, type Flow, type Role } from "../api";
import { t } from "../i18n";
import { useData } from "../useData";
import { AgentFace } from "./AgentFace";

/* The workbench (DESIGN "工作台"): five agents joined by lines. The working one bobs
 * and types; a hand-over sends a dot along the line; idle ones doze with floating Zs.
 * Every state is also written out in words, never only animated. */

const X: Record<Role, number> = { main: 100, solver: 300, coach: 500, translator: 700, searcher: 900 };
const Y = 70;

function path(from: Role, to: Role): string {
  const span = Math.abs(X[from] - X[to]);
  if (span > 200) {
    // Not neighbours: the long way round, arching over the ones between. Longer reaches arch a
    // little higher so two arcs do not lie on each other; both stay inside the card (owner,
    // 2026-11-26: the dotted line went past the top edge).
    const lift = span > 600 ? -22 : -4;
    const dir = X[to] > X[from] ? 1 : -1;
    return `M ${X[from]} ${Y - 30} C ${X[from] + dir * 150} ${lift}, ${X[to] - dir * 150} ${lift}, ${X[to]} ${Y - 30}`;
  }
  return `M ${X[from] + 55} ${Y} L ${X[to] - 55} ${Y}`;
}

type Mood = "working" | "idle" | "sleeping" | "stuck";
type View = { role: Role; mood: Mood; task: string; href?: string };

export function Stage({ agents, edges, compact = false }: { agents: View[]; edges: Agents["edges"]; compact?: boolean }) {
  return (
    <div className={`stage${compact ? " stage-compact" : ""}`} role="group" aria-label={t("stage.label")}>
      <svg className="stage-lines" viewBox="0 0 1000 140" preserveAspectRatio="none" aria-hidden="true">
        {edges.map((e) => {
          const id = `edge-${e.from}-${e.to}`;
          const [a, b] = e.back ? [e.to, e.from] : [e.from, e.to];
          return (
            <g key={id} className={e.active ? "edge is-active" : "edge"}>
              <path id={id} d={path(a, b)} />
              {e.active && (
                <circle r="7" className="edge-packet">
                  <animateMotion dur="1.6s" repeatCount="indefinite">
                    <mpath href={`#${id}`} />
                  </animateMotion>
                </circle>
              )}
            </g>
          );
        })}
      </svg>
      <div className="stage-agents">
        {agents.map((a) => {
          const body = (
            <>
              <div className="stage-face">
                {a.mood === "working" && (
                  <span className={`bubble bubble-${a.role}`} aria-hidden="true">
                    <i />
                    <i />
                    <i />
                  </span>
                )}
                {a.mood === "sleeping" && (
                  <span className="zzz" aria-hidden="true">
                    <i>z</i>
                    <i>z</i>
                    <i>Z</i>
                  </span>
                )}
                {a.mood === "stuck" && (
                  <span className="stuck-mark" aria-hidden="true">
                    !
                  </span>
                )}
                <AgentFace role={a.role} mood={a.mood} size={compact ? 56 : 76} />
              </div>
              <strong className="stage-name">{t(`role.${a.role}`)}</strong>
              <span className="stage-task">{a.task}</span>
            </>
          );
          return a.href ? (
            <a key={a.role} className={`stage-agent is-${a.mood}`} href={a.href}>
              {body}
            </a>
          ) : (
            <div key={a.role} className={`stage-agent is-${a.mood}`}>
              {body}
            </div>
          );
        })}
      </div>
    </div>
  );
}

/** Everything LINJA's agents are doing right now (Today page). */
export function GlobalStage() {
  const { data } = useData(api.agents, []);
  if (!data) return null;
  const view = (a: AgentState): View => ({
    role: a.role,
    mood: a.state,
    task: a.task,
    href: a.assignment_id ? `#/assignments/${a.assignment_id}` : a.course_id ? `#/courses/${a.course_id}` : undefined,
  });
  return <Stage agents={data.agents.map(view)} edges={data.edges} />;
}

/** One assignment's relay, from its latest run (assignment page). */
export function AssignmentStage({ id }: { id: number }) {
  const { data } = useData(() => api.flow(id), [id]);
  if (!data) return null;
  return <Stage compact agents={fromFlow(data)} edges={flowEdges(data)} />;
}

function fromFlow(flow: Flow): View[] {
  const byRole = new Map<Role, View>();
  for (const s of flow.steps) {
    const mood: Mood =
      s.status === "active" ? "working" : s.status === "done" ? "idle" : s.status === "failed" || s.status === "blocked" ? "stuck" : "sleeping";
    const words = s.status === "pending" ? t("stage.notYet") : t(`stage.step.${s.status}`, { step: t(`flow.step.${s.step}`) });
    const prev = byRole.get(s.role);
    // Main appears once: its later step wins only if it has started.
    if (!prev || s.status !== "pending") byRole.set(s.role, { role: s.role, mood, task: words });
  }
  return ROLES.map((r) => byRole.get(r) ?? { role: r, mood: "sleeping", task: t("stage.notYet") });
}

function flowEdges(flow: Flow): Agents["edges"] {
  const active = flow.steps.find((s) => s.status === "active");
  const edges: Agents["edges"] = [
    { from: "main", to: "solver", active: false, back: false },
    { from: "solver", to: "coach", active: false, back: false },
    { from: "coach", to: "translator", active: false, back: false },
    { from: "main", to: "coach", active: false, back: false },
  ];
  if (!active) return edges;
  const solve = flow.steps.find((s) => s.step === "solve");
  const on = (from: Role, to: Role, back = false) => {
    const e = edges.find((x) => x.from === from && x.to === to);
    if (e) Object.assign(e, { active: true, back });
  };
  if (active.step === "solve") {
    on("main", "solver", (solve?.rounds ?? 0) > 1); // Main sent it back
  } else if (active.step === "distill") on("solver", "coach");
  return edges;
}
