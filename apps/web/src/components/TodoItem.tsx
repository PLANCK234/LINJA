import type { Todo } from "../api";
import { localTime, t } from "../i18n";

/** One thing the student must do or decide. Course-rule excerpts are shown verbatim,
 * attributed, and without commentary (DESIGN.md §5). */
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
  return (
    <li className="card">
      <div className="card-row">
        <div className="stack stack-tight">
          {showAssignment && (
            <span className="muted small">
              {where}
              {todo.due_at ? ` · ${localTime(todo.due_at)}` : ""}
            </span>
          )}
          <span className={todo.level === "blocking" ? "attention" : undefined}>{todo.body}</span>
        </div>
        <button className="button" type="button" onClick={() => onDone(todo.id)}>
          {t("todo.markDone")}
        </button>
      </div>
      {todo.excerpt && (
        <blockquote className="quote">
          {todo.excerpt}
          {todo.source_ref && <cite className="quote-source">{todo.source_ref}</cite>}
        </blockquote>
      )}
    </li>
  );
}
