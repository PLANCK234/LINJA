# LINJA

**Life Is Not Just Academics.** An open-source study assistant for **Canvas** students that runs on your own computer. Connect your school's Canvas once, and a small team of AI agents keeps up with your courses for you: it brings in every assignment and all the course material, drafts the work an AI can honestly do, sorts what is due and what only you can do, and turns the slides into lessons and exam practice. No Canvas? Make courses of your own from any books or notes.

What an AI can do, LINJA lets it do; what it cannot do, LINJA says plainly; and every decision stays with you.

[中文说明](#中文说明)

## Download

| System | Installer |
|---|---|
| Windows 10 / 11 | [LINJA-windows-x64-setup.exe](https://github.com/PLANCK234/LINJA/releases/latest/download/LINJA-windows-x64-setup.exe) |
| macOS (Apple silicon and Intel) | [LINJA-macos-universal.dmg](https://github.com/PLANCK234/LINJA/releases/latest/download/LINJA-macos-universal.dmg) |
| Linux | [LINJA-linux-x64.AppImage](https://github.com/PLANCK234/LINJA/releases/latest/download/LINJA-linux-x64.AppImage) · [.deb](https://github.com/PLANCK234/LINJA/releases/latest/download/LINJA-linux-x64.deb) |

Or the download page: **<https://planck234.github.io/LINJA/>** · all versions: [releases](https://github.com/PLANCK234/LINJA/releases).

The installers bring everything LINJA needs (no Python or Node to install), and LINJA updates itself with one click. They are not signed with a commercial certificate yet, so the system asks once: on Windows *More info → Run anyway*; on macOS *System Settings → Privacy & Security → Open Anyway*.

You also need an AI: the [Codex CLI](https://learn.chatgpt.com/docs) signed in with a ChatGPT plan, or an API key for a compatible service (DeepSeek, Doubao, Qwen, Kimi, GLM, OpenAI, Gemini, Claude and others). Keys stay in your system's keychain.

## For Canvas students

- **Sign in once.** Type a few words of your school's name (English or Chinese) to find its Canvas address, then sign in in LINJA's own window. Courses, files and assignments come down into one folder per semester, with a shortcut on your desktop.
- **Assignments, started with one click.** Main reads the assignment, its rubric and the course's rules, finds the files the teacher put anywhere in the course (a zip in Files, a module, an announcement), and hands the work to the Solver, which drafts it in its own folder. Main checks the Solver's own report and never lets unfinished work look finished. What only you can do (your data, a signature, a recording) becomes a to-do with the reason. Talk to Main in the assignment's chat to change the draft.
- **Your assignment list, sorted.** What is due, what is missing, what was already handed in, what is offline or needs no submission; deadlines written only in the description are found too. Reminders come to your desktop before things are due.
- **Course material, organised.** Every course's syllabus, slides and other files in one library, sorted by kind and cut into lessons of about forty minutes, each with a brief, its key points and questions.
- **Exam preparation.** The Coach writes questions with LINJA's built-in prompts, by subject, weighted toward what your teacher stresses (sample exams, review sheets, the syllabus): true/false, fill-in, short answer, and code that runs against hidden tests on your machine. Mistakes come back on spaced days and earlier before an exam; mock exams before exam dates. Look at an answer without typing, or ask the Coach to explain a question step by step.

## Also

- **Courses of your own**, from any books, scans or notes, or from material the Searcher collects from the open web. LINJA makes an index first, starts with the first chapter, and cuts what you choose; tell the Coach what to focus on.
- **A home page that talks**: Main, the agent that coordinates the others, is your desk pet. Five pets to choose from; they grow with real study.
- **English and Chinese** for the interface and everything generated.

## What it does not do

- It does not hand anything in for you. Submission is off unless you switch it on, and it is not connected yet: you check the draft and submit it yourself.
- No telemetry, and no control of your mouse or keyboard.
- Academic integrity is yours. Read your course's rules on AI. When a course asks for an AI-use statement, Main asks you for yours (with a sample to edit) and puts in only your words.
- Course content is treated as untrusted and kept apart from instructions.

What stays on your computer and what is sent where: [docs/PRIVACY.md](docs/PRIVACY.md).

## From source

Needs [uv](https://docs.astral.sh/uv/), Node 22+, and Rust for the desktop app.

```sh
cd apps/web && npm install && npm run build
cd ../../backend && uv sync && uv run linja serve     # in another terminal: uv run linja dashboard
cd ../apps/desktop/src-tauri && cargo run             # or the desktop app, which starts the backend itself
```

To work on the code, see [CONTRIBUTING.md](CONTRIBUTING.md); AI coding agents also read [AGENTS.md](AGENTS.md).

## 中文说明

LINJA 是一个开源、在你自己电脑上运行的学习助手，主要为用 **Canvas** 的同学设计。连上学校的 Canvas 一次，一组 AI 助手就帮你跟上每门课：取回所有作业和课程资料，AI 能做的作业先做好，把要交的、缺交的、只能你本人做的分好类，再把课件整理成课和备考练习。没有 Canvas 也可以，用任何书和笔记自己建课。AI 能做的就做好，做不了的说清楚，决定权始终在你手里。

### 下载

| 系统 | 安装包 |
|---|---|
| Windows 10 / 11 | [LINJA-windows-x64-setup.exe](https://github.com/PLANCK234/LINJA/releases/latest/download/LINJA-windows-x64-setup.exe) |
| macOS（M 系列和 Intel） | [LINJA-macos-universal.dmg](https://github.com/PLANCK234/LINJA/releases/latest/download/LINJA-macos-universal.dmg) |
| Linux | [LINJA-linux-x64.AppImage](https://github.com/PLANCK234/LINJA/releases/latest/download/LINJA-linux-x64.AppImage) · [.deb](https://github.com/PLANCK234/LINJA/releases/latest/download/LINJA-linux-x64.deb) |

也可以打开下载页 **<https://planck234.github.io/LINJA/>**。安装包自带运行环境，不用另装 Python，之后一键更新。安装包暂时没有商业签名，第一次打开时 Windows 点“更多信息 → 仍要运行”，macOS 在“系统设置 → 隐私与安全性”里点“仍要打开”。还需要一个 AI：用 ChatGPT 账号登录的 Codex CLI，或任一兼容服务的 API key（DeepSeek、豆包、通义千问、Kimi、GLM、OpenAI、Gemini、Claude 等），key 只存在系统钥匙串里。

### 给 Canvas 同学

- **登录一次**：打学校名（中文、英文、简称都行）就能找到 Canvas 地址，在 LINJA 自己的窗口里登录。课程、资料和作业按学期放进文件夹，桌面上有快捷方式。
- **作业一键开工**：Main 读作业、评分标准和课程规定，在整门课里找老师放的作业文件（Files 里的压缩包、模块、公告），交给 Solver 在它自己的文件夹里做出初稿；Main 核对 Solver 的报告，没做完的不会显示成做完。只能你本人做的（你的数据、签名、录音）写成待办并说明原因。在作业对话里跟 Main 说就能改初稿。
- **作业分好类**：要交的、缺交的、已经交了的、线下的、不用交的分开列；只写在说明里的截止时间也能找出来；快到期时桌面提醒。
- **课程资料整理好**：每门课的大纲、课件和其他资源放进一个资料库，按类别分好，拆成约 40 分钟一节的课，每节有课前要点、知识点和题目。
- **备考**：Coach 用 LINJA 内置的提示词出题，按学科、按老师强调的重点（样题、复习提纲、大纲）出判断、填空、简述和在本机跑隐藏测试的代码题；错题按间隔复习，考前提前出现；考试日期前有模拟卷。可以不打字直接看答案，也可以让 Coach 一步一步讲详细。

### 另外

- **自学课程**：用任何书、扫描件、笔记建课，或者让 Searcher 去网上收集公开资料。先建目录，先拆第一章，你选学什么就拆什么，想重点学哪块直接跟 Coach 说。
- **首页和桌宠**：首页的 Main 就是你的桌宠，可以直接对话；五只伙伴可选，跟着你认真学习成长。
- **不替你提交**（提交默认关闭，而且还没接上，初稿由你检查后自己交），**没有遥测，不控制你的电脑**。学术诚信由你负责：请先读课程关于 AI 的规定；课程要求 AI 使用声明时，Main 会请你写（附一份可改的示例），作业里只放你自己的话。哪些数据留在本机、哪些会发到哪里，见 [docs/PRIVACY.md](docs/PRIVACY.md)。

## License

[AGPL-3.0-only](LICENSE)
