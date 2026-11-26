# LINJA

**Life Is Not Just Academics.** An open-source study assistant that runs on your own computer. Tell it what you want to learn, or drop your books and slides into a folder: LINJA turns them into lessons of about forty minutes, each with a short brief, the key points and practice questions, and builds your own knowledge base as you go. If you study with Canvas, it can also bring in your courses and help with assignments.

What an AI can do, LINJA lets it do; what it cannot do, LINJA says plainly; and every decision stays with you.

[中文说明](#中文说明)

> Status: early (0.1). Everything below works and is tested against fakes and recordings; testing with real courses is still going on, and data formats may change (your database is copied before every upgrade).

## Download

Installers for Windows, macOS and Linux are on the [latest release](../../releases/latest). They bring everything LINJA needs, so there is no Python or Node to install. LINJA looks for new versions by itself and updates with one click.

The installers are not signed with a commercial certificate yet, so the system asks once: on Windows *More info → Run anyway*; on macOS *System Settings → Privacy & Security → Open Anyway*.

You also need an AI: the [Codex CLI](https://learn.chatgpt.com/docs), logged in, or an API key for a compatible service (DeepSeek, Doubao, Qwen, Kimi, GLM, OpenAI, Gemini, Claude and others). Keys are kept in your system's keychain. Settings has a **full check** that tries the AI you picked on LINJA's own tasks before you rely on it.

## What it does

- **Courses of your own.** Start one from a folder of material or by telling the Coach what you want to learn. LINJA reads whole books page by page and slides one by one, and the Coach plans with you and cuts the material into lessons. A **Searcher** can collect free, public material (course pages, notes, open textbooks) into the course folder. Your own files are never changed.
- **Practice that adapts.** Questions are written a few lessons ahead: true/false, fill-in, short answer, and code questions that run against hidden tests on your machine (Python and C++ by default). Mistakes go to a notebook with spaced review. You can skip what you already know.
- **Canvas, if you use it.** Find your school by typing a few words of its name, sign in once in LINJA's own window, and your courses, files and assignments come down into a folder per semester. For assignments, the AI does what it honestly can in its own working folder; what needs you becomes a to-do with the reason, not a made-up answer.
- **A home page that talks.** Main, the agent that coordinates the others, is your desk pet. Ask it for a course, a plan or a summary of what is waiting.
- **Five desk pets** to choose from, which grow with real study: they dance, remind you of deadlines and ask a quiz question now and then. You choose one at first; others unlock as you level up.
- **English and Chinese** for the interface and everything generated.

## What it does not do

- It does not hand anything in for you. Submission is off unless you switch it on, and it is not connected yet.
- No telemetry, no control of your mouse or keyboard, and no AI-use statements written for you. Read your course's rules on AI; academic integrity is yours.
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

LINJA 是一个开源、在你自己电脑上运行的学习助手。想学什么就告诉它，或者把书和课件放进文件夹：它把资料整理成一节一节约 40 分钟的课，每节有课前要点、知识点和练习题，慢慢形成你自己的知识库。用 Canvas 的同学还可以连上学校，同步课程、资料和作业。AI 能做的就做好，做不了的说清楚，决定权始终在你手里。

- **下载**：到 [最新版本](../../releases/latest) 下载 Windows、macOS 或 Linux 安装包，不需要另装 Python。之后自动检查新版本，一键更新。安装包暂时没有商业签名，第一次打开时系统会问一次：Windows 点“更多信息 → 仍要运行”，macOS 在“系统设置 → 隐私与安全性”里点“仍要打开”。
- **需要一个 AI**：已登录的 Codex CLI，或者任一兼容服务的 API key（DeepSeek、豆包、通义千问、Kimi、GLM、OpenAI、Gemini、Claude 等）。key 只存在系统钥匙串里。设置里的“完整检查”会先用 LINJA 自己的任务试一下你选的 AI。
- **自学课程**：从资料文件夹建课，或者跟 Coach 说想学什么。整本书逐页、课件逐页读，Coach 和你一起定计划、拆成小节；Searcher 可以去网上收集免费公开的资料。你的原文件不会被改动。
- **练习**：题目提前准备几节，有判断、填空、简述和在本机跑隐藏测试的代码题；错题进错题本按间隔复习；已经会的知识点可以跳过。
- **Canvas（可选）**：打学校名的几个字就能找到地址，在 LINJA 自己的窗口里登录一次，课程、资料和作业按学期放进文件夹。作业里 AI 能做的部分会做好，需要你本人做的写成待办。
- **首页和桌宠**：首页的 Main 就是你的桌宠，可以直接对话；五只桌宠，一开始选一只，认真学习升级后解锁其他的。
- **不替你提交，没有遥测，不控制你的电脑，不代写 AI 使用声明。** 请先读你所在课程关于 AI 的规定。哪些数据留在本机、哪些会发到哪里，见 [docs/PRIVACY.md](docs/PRIVACY.md)。

## License

[AGPL-3.0-only](LICENSE)
