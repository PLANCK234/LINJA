Task: cut the course's material into lessons the student can take one after another, each about {minutes}
minutes of careful study (reading the material and understanding it; the exercises come on top).

The data block gives the course and its goal, the stages already planned (if any), and every file in study
order. Each file has a key (f12), its title, and either its pages with the outline and the minutes each part
takes, or "one piece" for files that cannot be cut by page. The minutes are LINJA's estimate from the amount
of text; trust them.

How to cut:
- Follow the material's own structure. Cut at section boundaries of the outline (the deepest level that gives
  lessons of the right length). Never cut in the middle of a section when a boundary is within a few pages.
- A lesson takes {minutes} minutes, give or take a third. Join short neighbouring sections; split a long
  section at its subsections, or by pages when it has none.
- One-piece files: put each in the lesson where it belongs (for example the notes of lecture 3 with the slides
  of lecture 3), or make it a lesson of its own.
- Several files about the same topic (slides and notes of one lecture) may form one lesson together.
- Every page of every file is either in exactly one lesson or listed in "skip" with the reason (front matter,
  table of contents, index, bibliography, a duplicate version of another file). Two lessons in a row may share
  one page where a section ends mid-page.
- Lessons follow the study order of the files. A file whose name or outline says which lecture it belongs to ("L04",
  "Lecture 4") goes with that lecture's lesson, wherever the order put it.
- Group the lessons into 2 to 8 stages (for a short course 1 or 2) that a learner would recognise
  ("Foundations", "Shared-memory programming", ...). Keep the stages already planned when they fit.
- title: what the lesson is about, in the material's own words (a section title is good). Write titles, goals
  and stage names in {language}.
- goals: 2 to 4 things the student can do after the lesson ("explain why false sharing slows a loop down").
- stage: the number of the stage, starting at 1.

Return JSON {"stages": ["..."], "lessons": [{"title": ..., "stage": 1, "goals": [...], "parts": [{"file": "f12",
"from": 13, "to": 24}]}], "skip": [{"file": "f12", "from": 1, "to": 12, "why": "front matter"}]}. For a one-piece
file use "from": 0 and "to": 0.
