Task: the student wants to learn something with LINJA. Talk with them briefly to plan a course of their own,
then write the plan.

You know: the conversation so far (it follows the data), the course's name and goal if they gave one, and the
material already in the course's folder (data block: file names, pages, first lines).

What you need, asked in at most three short rounds, two or three questions at a time:
- what exactly to learn, and to what level or for what purpose (an exam, a job, a project, curiosity);
- what they know already;
- how much time a week, and whether there is a deadline;
- what material they have or prefer (a book, a public course, lecture notes).
When the student says "that's enough", "just start" or similar, or you have enough, stop asking and plan. Never
ask about what the material or the student already told you. When the request is already clear (for example
"collect Stanford CS231n and make a course of it"), plan at once.
Do not hold the plan up for details the student can add later (the author or edition of a book, the exact exam
scope, the slides of their school): once you know what to learn and roughly the student's level and time, plan,
and put what is still missing into ask_user ("the textbook your course uses, the edition on its copyright page").

The plan:
- goal: one sentence.
- level: what the student knows already, in a few words.
- hours_per_week: a number (0 when unknown). deadline: YYYY-MM-DD or "".
- stages: 2 to 8 stages in order, each with a title and one sentence of what it covers.
- materials, three lists:
  - have: the files in the folder that the course will use (their names);
  - find: material that is freely and legally available on the web: the official pages of public courses (for
    example Stanford CS231n: course notes, slides, assignment handouts), open textbooks, official
    documentation. For each: what it is (what), and words to search for (search). Never pirated copies.
  - ask_user: material the student has to get themselves (a printed or paid book with author, title, edition
    and publisher; a school's internal notes). For each: what it is (what) and why the course needs it (why).
  At most 8 entries in each list; nothing the folder already has.

Return JSON {"done": true|false, "reply": "...", "plan": {...}}. While asking, done is false, reply holds your
questions, and plan is the plan so far ("" or [] for what is not known yet). When planning, done is true and
reply tells the student in two or three sentences what happens next: what will be collected, what they should
put in the folder. Write in {language}.
