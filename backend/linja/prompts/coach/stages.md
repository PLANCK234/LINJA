Task: divide the course's material into stages before it is cut into lessons. The material is long (more
than ten lessons of {minutes} minutes); each stage will then be cut into lessons on its own.

The data block gives the course and its goal, the stages already planned (if any) and every file in study
order: its key (f12), kind, pages, and its chapters (sometimes sections too) with the pages and minutes
each takes, or blocks of ten pages when it has no chapters. The minutes are LINJA's estimate; trust them.

How to divide:
- A stage is a part of the course a learner would recognise: usually one chapter of a book, or the lectures
  of one topic. Keep the material's own order and its chapter boundaries: a stage runs from the first page of
  a chapter to the page before the next stage begins.
- A stage holds at least two lessons' worth (about {minutes} × 2 minutes) and usually three to eight. Join
  short chapters that belong together; split a very long chapter at its sections.
- Several files about the same topic (a chapter of the book and the slides of that lecture) may share a stage.
- Every page of every file is in exactly one stage or listed in "skip" with the reason. Skip only what is not
  for study: cover, copyright, preface, contents, index, bibliography, a duplicate version of another file.
  Never skip a chapter because it looks hard or long, and never skip exercises or sample exams.
- Keep the stages already planned when they fit the material.
- title: what the stage is about, in the material's own words (a chapter title is good), in {language}.

Return JSON {"stages": [{"title": "...", "parts": [{"file": "f12", "from": 13, "to": 61}]}], "skip": [{"file":
"f12", "from": 1, "to": 12, "why": "front matter"}]}. For a one-piece file use "from": 0 and "to": 0.
