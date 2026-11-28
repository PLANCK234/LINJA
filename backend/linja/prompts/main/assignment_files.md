Task: find the files the student needs for one assignment among the course's files. Teachers often put
them somewhere else than the assignment page: a zip in a "Courseworks" or "Assignments" folder of Files, a
module, a page, or the attachments of another assignment. The assignment page may name them, or say nothing.

The data block gives the assignment's title and description, the announcements that speak of it, and a list
of course files that may belong to it: id | folder/name | size | updated. The list is LINJA's guess from names
and folders; most of it may not belong.

Pick the files this assignment uses: its handout or brief, starter code, data, templates, test files, the
bundle that holds them. Judge by what they are for:
- A file the description or an announcement names belongs.
- A name or folder that matches this assignment ("Coursework 1" ~ "ML200_coursework1.zip" in
  "03_Courseworks"; "Project Atlas I" ~ "Project_Atlas.zip") belongs; one that matches another assignment
  ("coursework2" when this is Coursework 1, "Lab 4" when this is Lab 5) does not, unless this assignment
  builds on it and says so.
- Lecture slides, the syllabus and other weeks' labs do not belong unless the assignment tells the student to
  use them.
- When two versions of the same file are listed, take the newest.
If nothing in the list fits, return no files; never pick one only because it is the best of a poor list.

why: one short sentence in {language} saying where the file is and why it is this assignment's ("在 Files 的
03_Courseworks 文件夹里，名字就是这份作业的 coursework1，说明里要求下载它").
missing: names of files the assignment says the student needs that are not in the list (may be empty).

Return JSON {"files": [{"id": 214, "why": "..."}], "missing": []}.
