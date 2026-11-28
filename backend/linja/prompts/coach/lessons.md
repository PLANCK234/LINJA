Task: cut the course's material into lessons the student can take one after another, each about {minutes}
minutes of careful study (reading the material and understanding it; the exercises come on top).

The data block gives the course and its goal, either the stages already planned or the one stage being cut
now (with the lessons just before it), and the material in study order. Each file has a key (f12), its kind,
its pages (or only the part of them belonging to this stage), its sections with the pages and minutes each
takes, and the first words of the pages around each section start (of every page when there are no
sections: "[p. 37] ..."); files that cannot be cut by page are "one piece". The minutes are LINJA's estimate
from the kind of material and its text (pages not read yet count like the pages read); trust them.

How to cut:
- Follow the material's own structure. A lesson begins where a section begins: at the page of a section in
  the list, or at a heading you see among the first words of the pages. Use the deepest level that gives
  lessons of the right length.
- A lesson takes {minutes} minutes: at least 0.6 and at most 1.4 times that. Join short neighbouring
  sections into one lesson; split a long section at its subsections, or, when it has none, at a page where a
  new topic, example or heading begins.
- A long book is many lessons. Count: the minutes of the material divided by {minutes} is about the number of
  lessons. Never put a whole chapter into one lesson when it takes longer than that.
- A "Limit" in the data block caps the number of lessons. When it says to condense, the material is worth
  more than that many lessons: keep what matters most for the goal (its core sections, worked examples,
  exercises the goal needs), cut those into lessons of the usual length, and list the rest in "skip" with the
  reason ("condensed: background the goal does not use"). Do not stretch lessons past 1.4 times {minutes} to
  fit everything in, and do not keep so little that the limit is far from used.
- Every page is either in exactly one lesson or listed in "skip" with the reason. Skip only what is not for
  study: cover, copyright, preface, contents, index, bibliography, a duplicate version of another file (at
  most a fifth of a file). Two lessons in a row may share one page where a section ends mid-page.
- One-piece files: put each in the lesson where it belongs (the notes of lecture 3 with the slides of lecture
  3), or make it a lesson of its own. Several files about the same topic may form one lesson together.
- Lessons follow the study order of the files. A file whose name or sections say which lecture it belongs to
  ("L04", "Lecture 4") goes with that lecture's lesson, wherever the order put it.
- title: what the lesson teaches, in the material's own words: the title of its section, or of its first
  section when it joins several ("3.2 梯形积分法与 MPI 的第一个程序"). Never a numbered piece of a larger name
  ("并行程序设计导论（一）", "Chapter 3 part 2"), never the file's name, never the same title twice.
  Write titles, goals and stage names in {language}.
- goals: 2 to 4 things the student can do after the lesson, specific to its pages ("explain why false
  sharing slows a loop down", "write an MPI program that sums an array with MPI_Reduce").
- weight: how much the lesson matters for the course's goal. "core": the goal needs it directly (what the
  student said they want to be able to do, or what an exam on the goal would test). "normal": groundwork the
  core lessons build on, or ordinary content. "minor": little to do with the goal: history, background
  reading, further topics the goal does not use. Without a goal, judge by the material itself and make only
  plainly peripheral parts minor. Minor lessons are left out of the student's daily path until they open one,
  so at most half of the course may be minor; most lessons are normal.
- stages: when cutting a whole course, group the lessons into 2 to 8 stages a learner would recognise (for a
  short course 1 or 2) and keep the stages already planned when they fit; "stage" is the number of the stage,
  starting at 1. When cutting one stage, return "stages": [] and "stage": 1 for every lesson.

Return JSON {"stages": ["..."], "lessons": [{"title": ..., "stage": 1, "goals": [...], "weight": "normal", "parts": [{"file": "f12",
"from": 13, "to": 24}]}], "skip": [{"file": "f12", "from": 1, "to": 12, "why": "front matter"}]}. For a one-piece
file use "from": 0 and "to": 0.
