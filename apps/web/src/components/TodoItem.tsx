import { RichInline } from "./Rich";
import type { Todo } from "../api";
import { localTime, t } from "../i18n";

/** One thing the student must do or decide, as a row in a grouped list (in the manner
 * of a reminders app): a round check button, the text, and a quiet meta line.
 * Blocking items get an amber ring, reminders a grey one: shape and colour together
 * (DESIGN.md §2). Course-rule excerpts are shown verbatim, attributed, without
 * commentary (DESIGN.md §5). */
export function TodoItem({
  todo,
  onDone,
  showAssignment = true,
}: {
  todo: Todo;
  onDone: (id: number) => void;
  showAssignment?: boolean;
}) {
  const where = todo.assignment_title ? `${todo.course_code ?? ""} ${todo.assignment_title}` : t("todo.global");
  const blocking = todo.level === "blocking";
  return (
    <li className="row row-todo" data-flip={todo.id}>
      <button
        className={`check ${blocking ? "check-blocking" : "check-info"}`}
        type="button"
        aria-label={t("todo.markDone")}
        title={t("todo.markDone")}
        onClick={() => onDone(todo.id)}
      />
      <div className="row-main">
        <span>
          <RichInline text={todo.body} />
        </span>
        {todo.excerpt && (
          <blockquote className="quote">
            {todo.excerpt}
            {todo.source_ref && <cite className="quote-source">{todo.source_ref}</cite>}
          </blockquote>
        )}
        {showAssignment && (
          <span className="row-meta">
            {blocking && <span className="attention">{t("todo.blockingLabel")} · </span>}
            {where}
            {todo.due_at ? ` · ${localTime(todo.due_at)}` : ""}
          </span>
        )}
      </div>
    </li>
  );
}
