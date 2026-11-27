import type { QuestionTr } from "./api";
import { lang } from "./i18n";

type Base = { stem: string; options: string[]; point?: string; answer?: string; explanation?: string; tr?: QuestionTr | null };
export type Shown<T> = T & { shownOptions: string[]; shownAnswer?: string };

/** A question as it reads in the current language. `options` and `answer` stay the
 * originals, because those are sent and graded (REQUIREMENTS §4.10.01); the text to show is
 * in `shownOptions` and `shownAnswer`. */
export function questionShown<T extends Base>(q: T): Shown<T> {
  const tr = q.tr?.lang === lang() ? q.tr : null;
  if (!tr) return { ...q, shownOptions: q.options, shownAnswer: q.answer };
  return {
    ...q,
    stem: tr.stem,
    point: tr.point ?? q.point,
    explanation: q.explanation === undefined ? undefined : (tr.explanation ?? q.explanation),
    shownOptions: tr.options.length === q.options.length ? tr.options : q.options,
    shownAnswer: q.answer === undefined ? undefined : tr.answer || q.answer,
  };
}
