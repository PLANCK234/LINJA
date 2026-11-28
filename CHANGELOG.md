# Changelog

Each version has one section. It becomes the release's text on GitHub, and LINJA shows it
together with the update, so write it for the people who use LINJA.

## 0.2.1

- Courses of your own start with an index of your material: chapters, pages, rough time and what each covers. LINJA cuts only the first chapter so you can start at once, then asks what you want to learn. Tick chapters (in detail, normal or main line only) or just tell the Coach, for example "focus on chapter 3, 25-minute lessons". Only what you choose is read, cut into lessons and questioned.
- Lessons are cut the way a teacher would: by the book's own chapters and sections, about 40 minutes each, at most 20 per course unless you say otherwise; key and optional lessons are marked.
- Scanned books: every page is now pictured and read, even ones that failed before; long books are read contents first, then in the order you study them, using less of your AI allowance.
- Assignments: LINJA finds files the teacher put elsewhere in the course (a zip in Files, a module). When a course wants an AI-use statement, Main asks you for yours (with a sample to edit) and does not package the work until you give it. "Start over" and "Carry on" now start from what you write in the chat.
- Every version and every row of Files opens its own folder; links to Canvas and other sites open in your browser.
- Tool caches (virtual environments, package caches) no longer end up in the AI's versions; old ones are cleaned once.
- Practice: "Show the answer" opens a question's answer without typing; then say "I knew it" or "Not yet". "Coach, explain it in detail" gives a step-by-step explanation, kept with the question.
- In a course window, the questions of a unit open beside the material (or wide in the middle), and the unit list folds away.
- Finding your school's Canvas address is instant and works in Chinese, short names included (港科大, 北大).
- Settings and the first-run guide have a small outline at the side to jump through.
- 自学课程先有资料目录：每章讲什么、在第几页、大约学多久。LINJA 先只把第一章拆成课让你马上开始，然后问你想学什么。可以在目录里勾选章节（重点细讲、正常、只讲要点），也可以直接跟 Coach 说，比如“重点学第 3 章，每节 25 分钟”。只有你选的部分才会被识别、拆课和出题。
- 拆课像老师备课：按书本身的章节，每节约 40 分钟，每门课默认最多 20 节，标出重点课和选学课。
- 扫描书：每一页都整页识别，以前读不出的页也能读；长书先读目录，再按学习顺序读，更省 AI 额度。
- 作业：能在课程其他地方找到老师放的作业文件（Files 里的压缩包、模块）。课程要求 AI 使用声明时，Main 会请你提供（附一份可修改的示例），给出之前不打包。“从头重做”“在原来的基础上继续”改为从你在对话里写的要求开始。
- 每个版本、文件页的每一行都能打开所在文件夹；Canvas 等外部网页用系统浏览器打开。
- 工具缓存（虚拟环境、包缓存）不再混进 AI 的版本，旧的会自动清理一次。
- 练习：“看答案”不用打字就能展开答案，再选“我会了”或“还不会”；“让 Coach 讲详细”给出一步一步的讲解，跟着题目保存。
- 课程窗口里，单元的题目在课件旁边展开（也可以放到中间宽屏做），学习单元一栏可以收起。
- 搜学校的 Canvas 地址瞬间出结果，中文名和简称（港科大、北大）都能搜。
- 设置页和开头的向导侧边有本页目录，点一下就跳过去。

## 0.1.1

- Fix startup after upgrading an existing database that already contains companion unlock choices. Existing choices and progress are preserved.
- 修复已有伙伴解锁记录的旧数据库升级后无法启动的问题，保留原有选择与养成进度。

## 0.1.0

- First release: Canvas sync, course library, four AI roles, learning units and practice, weekly packs, the desk pets, English and Chinese.
- Every semester gets its own folder and a shortcut on the desktop.
- 首个版本：同步 Canvas、课程资料库、四个 AI 角色、学习单元与练习、每周学习包、桌宠、中英双语；每学期自动建文件夹并在桌面放快捷方式。
