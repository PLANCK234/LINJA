import { useEffect, useState } from "react";
import { api } from "../api";
import { Rich } from "../components/Rich";
import { questionShown } from "../question";
import { t } from "../i18n";
import { useData } from "../useData";

/* The pet's quiz question in a window of its own (DESIGN §6, owner 2026-11-23: the bubble,
 * even opened up, is too small to read a long question). Same question, same grading as
 * the bubble: POST /api/pet/quiz. Keys: 1-4 for choices, t / f for true or false. */

type Answered = { correct: boolean; answer: string; explanation: string; kind: string };

export function PetQuizPage({ id }: { id: number }) {
  const { data, error } = useData(() => api.petQuizQuestion(id), [id]);
  const [answered, setAnswered] = useState<Answered | null>(null);
  const [chosen, setChosen] = useState<string | null>(null);
  const [note, setNote] = useState<string | null>(null);

  const answer = (choice: string) => {
    if (answered || chosen) return;
    setChosen(choice);
    api
      .petQuiz(id, choice)
      .then(setAnswered)
      .catch((e: unknown) => {
        setChosen(null);
        setNote(t("error.generic", { detail: e instanceof Error ? e.message : String(e) }));
      });
  };

  useEffect(() => {
    if (!data || answered) return undefined;
    const onKey = (e: KeyboardEvent) => {
      if (data.kind === "true_false") {
        if (e.key === "t") answer("true");
        if (e.key === "f") answer("false");
      } else {
        const option = data.options[Number(e.key) - 1];
        if (option !== undefined) answer(option);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  });

  if (error) return <p className="quiz-window muted">{error}</p>;
  if (!data) return null;
  const shown = questionShown(data);
  const label = (o: string) => (data.kind === "true_false" ? t(`practice.tf.${o}`) : (shown.shownOptions[data.options.indexOf(o)] ?? o));
  return (
    <main className="quiz-window">
      <p className="muted small">{t("pet.quiz.title")}</p>
      <Rich className="quiz-window-stem" text={shown.stem} />
      <div className={data.kind === "true_false" ? "quiz-window-tf" : "quiz-window-options"} role="group">
        {data.options.map((o, i) => {
          const state = !answered ? "" : o === answered.answer ? " is-right" : o === chosen ? " is-wrong" : " is-dim";
          return (
            <button key={o} className={`quiz-option${state}`} type="button" disabled={Boolean(chosen)} onClick={() => answer(o)}>
              <span className="quiz-key mono">{data.kind === "true_false" ? (o === "true" ? "t" : "f") : i + 1}</span>
              <Rich className="inline" text={label(o)} />
            </button>
          );
        })}
      </div>
      {answered && (
        <div className="quiz-window-result" role="status">
          <p className={answered.correct ? "pet-right" : "pet-wrong"}>
            {answered.correct ? t("pet.quiz.right") : t("pet.quiz.wrong", { answer: label(answered.answer) })}
          </p>
          {answered.explanation && <Rich text={answered.explanation} />}
          <div className="card-row">
            <button className="button button-primary" type="button" onClick={() => window.close()}>
              {t("pet.quiz.close")}
            </button>
          </div>
        </div>
      )}
      {note && <p role="status">{note}</p>}
    </main>
  );
}
