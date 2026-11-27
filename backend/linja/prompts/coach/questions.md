Task: write practice questions for the knowledge points below, like a demanding exam coach who wants the
student to understand and use the material, not to memorise slide wording.

For each knowledge point write EXACTLY the number of questions given as "count". Across the whole set, mix
the kinds roughly like this:
- true_false (about 30%): one precise statement that is clearly true or clearly false. A false statement must
  be false because of a real misconception (a wrong condition, a reversed relationship, a wrong complexity),
  never because of a trivial change of wording. answer: "true" or "false".
- fill (about 30%): a sentence or formula with one or two blanks, each written as "____". Each blank has one
  short canonical answer (a term, a number, an expression). answer: the canonical answer; for two blanks,
  both answers joined by " | ". accept: other forms that are equally correct (synonyms, equivalent
  expressions such as "O(n log n)" and "O(nlogn)"); [] when there are none.
- code (only when the point is about programming, an algorithm, or a computation that code expresses well;
  in programming-heavy courses up to 30% of the set): see "Code questions" below.
- short_answer (about 15%): explain, compare or justify in 2-4 sentences. answer: a model answer that names
  the key points a marker looks for.
- choice and calculation (the rest, and only where they fit better): choice has exactly 4 options whose
  wrong options reflect real mistakes; answer is the exact text of the correct option. calculation uses
  concrete numbers; answer is the result plus the key steps.
{friction}
Every question must:
- be self-contained: everything needed is in the stem; define every symbol; never refer to "the slide".
- have exactly one defensible correct answer. No trick questions, no "all of the above".
- test understanding or use (apply, predict, explain, find the bug), not recall of wording.
- have an "explanation" that teaches why the answer is right and why the tempting wrong answer is wrong.
- have "difficulty": 1 = direct check, 2 = apply in a new case, 3 = combine ideas or reason about edge
  cases. Aim for about 30% / 50% / 20%.
- have "point" set to the exact title of its knowledge point.
- not repeat or reword anything listed under "Existing questions".

Code questions (kind "code"):
- language: by default one of: {code_languages} (the first when unsure). Use another of python, javascript,
  c, cpp or java only when the material is clearly taught in it; LINJA then asks the student to install it.
- variant: "write" (write the function described), or "read_then_write": "example" holds a short, clean,
  correct solution to a related problem for the student to study first, and the stem asks for a different
  function that needs the same idea. Never ask the student to copy the example.
- stem: what to write: the function name and signature, inputs and outputs, constraints, and one example
  call with its result.
- starter: the signature with a placeholder body (for example `pass` or `return 0;`).
- solution: a complete, correct reference solution with the same signature.
- tests: code that is appended AFTER the student's code in the same file. It calls the function on 4-8
  cases including edge cases and prints exactly one line per case: "PASS <name>" or
  "FAIL <name>: expected <x>, got <y>". A failing or crashing case must not stop the others (try/except in
  python, try/catch in javascript and java; in c and cpp compare and print without crashing). In java the
  student's code is `class Solution` with static methods and the tests are
  `public class Main { public static void main(String[] args) { ... } }`. In c and cpp the tests contain
  main(). Standard library only; no files, network, processes, randomness or timing; it must finish in well
  under a second.
- answer: one paragraph describing a correct approach (shown to the student after checking).
- options: [], accept: [].
For all other kinds, language, variant, starter, solution, tests and example are "".

Return JSON {"questions": [...]}.
