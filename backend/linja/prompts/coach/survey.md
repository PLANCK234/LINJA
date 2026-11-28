Task: before the course's material is cut into lessons, say what each file is and how it is built.

The data block lists files. Each has a key (f12), its title and its number of pages. A file with bookmarks
shows them and its opening text; for the others you see the contents pages (if LINJA found any) and the
first words of the pages ("[p. 37] ..."): of every page, or, when contents pages were found, only of the
first pages of the file (a long scan is read from its front). "[p. N]" is the file's own page, counted from
1: not the number printed on the page.

For every file give:
- kind: textbook (a book: chapters, sections, dense running text), notes (lecture notes, handouts, a chapter
  or two), slides (a deck: short points per page), paper (a research article), exercises (problem sets, past
  exams, solutions), other.
- pace: how hard the material is to study for this course's learner, as a factor: 1.0 ordinary, up to 1.6
  for dense mathematics or proofs, down to 0.7 for light reading. LINJA keeps the result within limits.
- entries: only for files without bookmarks. The chapters and sections in order, each with its level
  (1 chapter, 2 section, 3 subsection), its title as printed, and the page of the file where it begins.
  Find the page where the heading itself stands, at the top of a page or of a section ("[p. 37] 第3章 用MPI
  进行分布式内存编程", "[p. 52] 3.2 The Trapezoidal Rule"). The contents pages tell you which titles to look
  for and their printed page numbers; the printed numbers are usually off from the file's pages by the
  length of the front matter, so find each heading among the first words of the pages rather than
  adding up numbers. When only the first pages are shown and the contents list chapters further on, give
  every entry of the contents with the page number printed there: LINJA finds how far those numbers are off
  from the file's pages and checks them against the pages it reads. A title repeated at the top of many
  pages is a running head: its section begins at the first of them. Leave out what you cannot find (LINJA
  checks every entry against the page and drops the ones that do not match). For slides, give the title slides of parts if the deck has them, else nothing.
  For a file with bookmarks, entries is [] unless you add what its chapters cover (below): then list its
  chapters (level 1) with the bookmarks' titles and pages.
- about: for each chapter (level 1), one short sentence in {language} of what it teaches, from its sections
  in the contents or its first pages ("MPI 的基本概念、点对点通信和集合通信"); "" for sections. This is the
  index the student chooses from, so say what is learned, not "this chapter introduces".

Return JSON {"files": [{"file": "f12", "kind": "textbook", "pace": 1.0, "entries": [{"level": 1, "title":
"第3章 用MPI进行分布式内存编程", "page": 37, "about": "MPI 的基本概念、点对点通信和集合通信"}]}]}, one item for every
file listed.
