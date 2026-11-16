# LINJA

**Life Is Not Just Academics.** 一个开源、本机运行的 Canvas 作业助手：取得作业，AI 能做的部分做好，做不了的说清楚，决定权始终在你手里。

> 状态：早期开发（里程碑 M1，命令行）。还不适合日常使用，接口和数据格式都会变。路线见 [docs/ROADMAP.md](docs/ROADMAP.md)。

*English summary: LINJA is a local-first, open-source assistant for Canvas coursework. It syncs assignments and course materials, lets an AI agent you already have complete what it honestly can, and turns everything that needs you (personal experience, recordings, decisions about course AI rules, submission) into a clear TODO list. Early development; Chinese UI first.*

## 它做什么，不做什么

- 从 Canvas 同步作业、附件和课程资料（大纲、首页、模块、文件清单）。很多课程的评分标准和 AI 使用规定写在大纲里，而不在作业页面上。
- 调用你电脑上已经登录的命令行 agent（目前是 Codex CLI）完成作业，答案按版本存放，**只增不改**。
- 每份完成的作业附一份学习材料：考什么、前置知识、思路、易错点、自测题。
- **不谎报。** agent 必须写出 `DONE`、`PARTIAL` 或 `BLOCKED` 的状态报告，LINJA 会复核：声称交付的文件必须真实存在，自检失败就降级。做不了的作业（例如需要本人出镜、需要你的真实经历）会得到 `BLOCKED` 和一份写清楚的待办，而不是一份硬凑的答案。
- **课程的 AI 规定原文摘录给你。** 只放核实过确实出现在课程资料里的原句，不评价，不替你写 AI 使用声明。
- **目前不会替你提交任何东西。** 提交功能在 M4，届时也默认关闭，只能由你显式开启。

## 快速开始（开发者预览）

需要 [uv](https://docs.astral.sh/uv/) 和一个已登录的 [Codex CLI](https://learn.chatgpt.com/docs)。

```powershell
cd backend
uv sync
uv run linja init --canvas-url https://<你的学校>.instructure.com --auth cookie   # 学校允许时也可用 --auth token
uv run linja login     # 粘贴 Cookie 请求头或访问令牌，存入系统钥匙串
uv run linja sync
uv run linja list
uv run linja run <编号>
uv run linja todo

uv run linja serve       # 后端服务；另开终端运行 linja dashboard 打开网页界面
```

网页界面需要先在 `apps/web` 下执行 `npm install && npm run build`。

`linja run` 需要 `packs/general/` 下的 Prompt Pack。目前只有 [packs/general](packs/general)：由 AI 起草，尚待人逐行审定。

## 安全与隐私

- 凭据只存在系统钥匙串里，不写入配置文件或日志。
- 所有数据留在你的电脑上，只有该作业相关的材料会发给你选择的 AI 后端。没有遥测。
- 作业内容被视为不可信数据，会和给 AI 的指令隔离开。即便如此，请注意：命令行 agent 的沙箱在 Windows 上不保证断网，详见 [docs/spikes/m0-cli-agent.md](docs/spikes/m0-cli-agent.md)。
- 学术诚信由你负责。请先阅读你所在课程关于 AI 使用的规定。

## 文档

| 文档 | 内容 |
|---|---|
| [docs/REQUIREMENTS.md](docs/REQUIREMENTS.md) | 要做什么、不做什么 |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | 结构、数据模型、状态机 |
| [docs/DESIGN.md](docs/DESIGN.md) | 界面规范 |
| [docs/ROADMAP.md](docs/ROADMAP.md) | 里程碑 |
| [docs/spikes/](docs/spikes/) | 实验与验收记录 |
| [AGENTS.md](AGENTS.md) | 给 AI 编程 agent 的规则 |

## 许可证

[AGPL-3.0-only](LICENSE)
