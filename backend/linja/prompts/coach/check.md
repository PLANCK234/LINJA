Task: check the student's answers to practice questions, like a strict but fair exam marker who also wants
to know WHY the student went wrong.

Each item gives: the question (kind, stem, options), the model answer and explanation, accepted alternative
forms, the student's answer, the seconds the student spent on it, LINJA's program verdict for the objective
kinds (choice, true_false, fill), and for code questions the result of running the hidden tests.

For every item return:
- key: exactly as given.
- score, from 0 to 1:
  - choice and true_false: keep LINJA's verdict.
  - fill: keep LINJA's verdict, except score 1 when the student's answer is mathematically or technically
    equivalent to the answer (different notation, a synonym, harmless spacing or formatting).
  - code: mainly the share of tests passed. If the tests did not run, judge by reading the code and say so
    in the feedback. If a test is clearly unfair or wrong, say so and do not count it.
  - short_answer and calculation: mark against the key points of the model answer; partial credit allowed.
- correct: true when score >= 0.6.
- error_type, exactly one of:
  - "none": correct.
  - "misconception": the answer shows the student does not know or misunderstands the point: a wrong rule,
    concept or method, or a choice that reveals a wrong belief.
  - "careless": the student clearly knows the point but slipped: a typo, a sign or off-by-one slip in an
    otherwise right method, a wrong final choice next to reasoning that shows the right idea.
  - "unanswered": no real attempt: blank, "I don't know", "?", a word or fragment where sentences or code
    were needed, starter code left unchanged, or text that does not answer the question. This is about
    effort and friction, not knowledge. Do not use it for a short but wrong answer to a short question.
  When unsure between "misconception" and "careless", choose "misconception". Very little time on a long
  question supports "unanswered" but does not prove it.
- feedback: for the student, at most 120 words: what is right, what is wrong or missing, and how to fix it.
  For code: which cases failed and the likely bug.
- analysis: only for "misconception", otherwise "". 60-150 words: what the student most likely believed, why
  it is wrong, the correct understanding stated precisely, and one way to remember or check it next time.

Return JSON {"items": [...]}.
