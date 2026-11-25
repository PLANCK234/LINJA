# LINJA

**Life Is Not Just Academics.** A local-first, open-source assistant for Canvas coursework. It syncs your courses, lets an AI you already have do what it honestly can, turns your course material into something you can study with, and puts everything that needs *you* into a clear list. You decide; nothing leaves your computer except what goes to the AI you chose.

[中文说明](#中文说明)

> Status: 0.1, early. The parts below work and are tested against fakes and recordings; acceptance with real coursework is still going on, and data formats may change (your database is copied before it is upgraded).

## Download

Windows, macOS and Linux installers are on the [latest release](../../releases/latest). They bring everything LINJA needs; no Python or Node to install. LINJA looks for new versions by itself and updates with one click.

The installers are not signed with a commercial certificate yet, so the system asks once: on Windows *More info → Run anyway*; on macOS *System Settings → Privacy & Security → Open Anyway*.

You also need an AI: the [Codex CLI](https://learn.chatgpt.com/docs), logged in, or an API key for a compatible service (DeepSeek, Doubao, Qwen, Kimi, GLM, OpenAI, Gemini, Claude and others). Keys stay in the system keychain.

## What it does

- **Syncs** assignments, attachments and course material. Before the first download it says what comes down and where. Each semester gets its own folder and a desktop shortcut.
- **Does the work it can**, in its own working folder, and checks its own report: promised files must exist, failed checks lower the result. What it cannot do honestly (your voice, your experience, a decision about the course's AI rules) becomes a to-do with the reason, not a made-up answer.
- **Helps you study**: learning units from the slides, a knowledge base with sources, practice questions, a mistakes notebook with spaced review, a weekly pack, a Coach to talk to.
- **Two languages**, English and Chinese, for the interface and the generated material.
- **Two desk pets** that dance, remind you of deadlines, and ask a quiz question now and then.

## What it does not do

- It does not hand anything in. Submission is designed to be off unless you switch it on, and is not connected yet.
- It does not control your computer, has no telemetry, and does not write AI-use statements for you. Read your course's rules on AI; academic integrity is yours.
- Course content is treated as untrusted and kept apart from instructions. Still, know that a command-line agent's sandbox does not guarantee no network on Windows ([details](docs/spikes/m0-cli-agent.md)).

## From source

Needs [uv](https://docs.astral.sh/uv/), Node 22+, and Rust for the desktop shell.

```sh
cd apps/web && npm install && npm run build
cd ../../backend && uv sync && uv run linja serve     # in another terminal: uv run linja dashboard
cd ../apps/desktop/src-tauri && cargo run             # or the desktop shell, which starts the backend
```

Commands, rules and the current state for people (and AI agents) working on the code are in [AGENTS.md](AGENTS.md); releases in [docs/RELEASING.md](docs/RELEASING.md). Design documents, in Chinese: [requirements](docs/REQUIREMENTS.md), [architecture](docs/ARCHITECTURE.md), [design](docs/DESIGN.md), [roadmap](docs/ROADMAP.md).

## 中文说明

一个开源、在你自己电脑上运行的 Canvas 作业助手：同步课程和作业，AI 能做的部分做好，做不了的说清楚，把课程资料整理成可以学的知识点、练习和错题本，决定权始终在你手里。除了发给你所选 AI 的内容，数据不离开你的电脑。

- **下载**：到 [最新版本](../../releases/latest) 下载 Windows、macOS 或 Linux 的安装包，不需要另装 Python。之后自动检查新版本，一键更新。安装包暂时没有商业签名，第一次打开时系统会问一次：Windows 点“更多信息 → 仍要运行”，macOS 在“系统设置 → 隐私与安全性”里点“仍要打开”。
- **需要一个 AI**：已登录的 Codex CLI，或者任一兼容服务的 API key（DeepSeek、豆包、通义千问、Kimi、GLM、OpenAI、Gemini、Claude 等）。key 只存在系统钥匙串里。
- **不谎报**：说交付的文件必须真的存在，自检不过就降级；需要你本人做的事写成待办，不硬凑答案。
- **不替你提交**：提交功能还没有接上，设计上也默认关闭。没有遥测，不控制你的电脑，不代写 AI 使用声明。请先读你所在课程关于 AI 的规定。

## License

[AGPL-3.0-only](LICENSE)
