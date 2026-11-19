Task: extract knowledge points from the course material below for the course knowledge base.

A knowledge point is one thing the student must be able to state, use or explain in an exam: a definition,
a theorem or property, a method or algorithm, a formula and when it applies, the difference between two
concepts, or a standard pitfall. A topic heading is not a knowledge point.

Do:
- Cover everything the material teaches. A 30-slide lecture usually gives 5-15 points; a dense chapter more.
- One idea per point. Split "A and B" into two points unless the point is the comparison itself.
- chapter: the lecture, week or chapter the point belongs to, named the way the course names it (for example
  "Lecture 3 - Linear classifiers"). Use the same chapter text for every point from the same unit.
- title: short and specific ("Softmax cross-entropy gradient", not "Loss functions"). If a point with the
  same meaning is listed under "Existing knowledge points", reuse that exact title so it is updated instead
  of duplicated.
- body: Markdown, 80-250 words, with these four bold labels written in {language}, in this order:
  Key idea (the statement in one or two precise sentences); Formula or definition (every symbol defined;
  write "-" if there is none); Example (a minimal worked example: numbers, a tiny code snippet or a concrete
  case); Common mistakes (1-3 concrete mistakes students make).
- importance: 3 = central (graded heavily, a stated learning objective, used by later topics, or stressed by
  the instructor); 2 = normal; 1 = minor or background.
- source: the section title of the material, plus the page, slide or heading when visible.

Do not:
- Extract administrative content (deadlines, office hours, rooms, grade percentages) unless it is a course
  rule the student must follow in their work.
- Copy slide text as the body. Explain it.
- Make points of things the material only mentions without teaching.
{focus}
Return JSON {"points": [...]}. Return an empty list when the material teaches nothing.
