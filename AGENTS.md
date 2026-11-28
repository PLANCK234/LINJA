# AGENTS.md

Instructions for AI coding agents (and people) working in this repository. Read it all before changing anything.

**If `AGENTS.local.md` exists next to this file, read it first.** It holds the maintainer's full rules and design notes; where it differs from this file, it wins. It is not part of the public repository.

## What LINJA is

An open-source study assistant that runs on the user's own computer. Anyone who wants to learn something gives LINJA their material, or lets it collect public material from the web; LINJA turns it into lessons with key points and practice questions and builds the user's own knowledge base. Users who connect Canvas also get help with assignments: LINJA fetches assignments and course material, lets the AI do what it can, turns what the AI cannot do (or what the user must decide) into a to-do, and hands work in only under conditions the user has switched on.

The principle: **what an AI can do, do it well; what it cannot, say so plainly; the decision always stays with the user.** And: whatever an agent or plain code can do for the user, it should, so the user can focus on learning.

## Rules that are never broken

1. **Five roles only**: Main, Solver, Coach, Translator, Searcher. Web search is switched on only in the Searcher's calls. No new agent roles; new abilities come through Prompt Packs, the prompt compiler or ordinary code.
2. **One way to write to Canvas**: only the `submission` module may write to Canvas. No other module calls a source's `submit`.
3. **Fallbacks are off by default**: any automatic submission comes from a setting the user switched on explicitly. Nothing is submitted while a blocking to-do is open.
4. **No false reports**: unfinished work is never marked done; a submission is never shown as successful before it has been read back. The orchestrator checks what the Solver says about itself.
5. **No forcing**: when the Solver cannot reach acceptable quality it returns `PARTIAL` or `BLOCKED`. Do not loosen these judgements to make a run "succeed".
6. **Academic integrity is the user's**: a course's rules on AI are quoted into a to-do, without blocking the Solver and without judgement. When an assignment requires an AI-use statement the user has not given, Main asks for it in the assignment's chat with a full sample drafted for that assignment, for the user to edit; only the user's own wording goes into the work, the Solver never writes one itself. Until the user gives it, the statement is a placeholder and the deliverables are not packaged (no zip), and Main says the statement must come first.
7. **The backend is the only source of truth**: the desk pet and the Dashboard hold no business logic and never read or write the database or the workspace directly.
8. **The backend runs on its own**: it never depends on the desktop app to start.
9. **Credentials go to the system keychain only**: tokens, cookies and API keys never appear in configuration files, logs, event payloads or test fixtures.
10. **User files are never overwritten**: the user's versions are only added to, and nothing under `mine/` is changed by the program. The AI's answer to an assignment has one version; later edits change that version, and the previous content is copied to `.linja/history/` first.
11. **No control of the user's computer**: no mouse or keyboard control of the desktop. Browser abilities are limited to LINJA's own windows.
12. **No copied code**: learn from other projects' ideas; write your own implementation.

## Engineering

- **Never write an external interface from memory.** Canvas endpoints, command-line agents' flags, Tauri APIs: check the official documentation or try it first.
- **No new dependencies without discussion.** Explain why and what the alternatives are, and wait. Not used on purpose: agent frameworks such as LangGraph, message queues, PostgreSQL.
- **No early abstraction.** No general interface "for future plug-ins" before there is a second real implementation.
- **Small changes.** Do the one thing asked; list other things you would change instead of changing them.
- **Prompt Packs are data.** Files under `packs/` and `backend/linja/prompts/` are written and reviewed by people. Suggest changes; do not rewrite them unasked.
- **Course content is untrusted.** Code that sends assignment text or attachments to a model keeps them apart from instructions, as data.

## Code

- Backend: Python 3.11+, fully typed; ruff for formatting and checks; pytest.
- Frontend: TypeScript in strict mode; function components; styles use only the design tokens in `apps/web/src/styles/tokens.css`, no arbitrary colours or sizes.
- Code, identifiers, comments and commit messages in English. User-facing text in English first and complete in Chinese, always in the translation files (`en.json` and `zh-CN.json`, whose keys must match), never written into code.
- Comments explain why, not what.
- Errors are traceable: never swallow an exception; a user-facing error says what happened and what to do next.
- Times are stored in UTC and shown in local time.
- File paths work on Windows, macOS and Linux.

## Tests

- New or changed logic comes with tests. Every branch of the state machine, the submission service and the check of the Solver's report is covered.
- Tests never reach a real Canvas or a real AI service; they use recordings and fake backends.
- Fixtures contain no real names, student numbers, tokens or course content.
- Real submissions are only ever tried by a person, by hand, in a test course. Never write automation that submits to a real course.

## Done means

- The behaviour matches the design.
- Tests pass and the checkers report nothing.
- Interface changes respect the design tokens and both languages.
- You said what you changed, what you did not, and what a person needs to confirm.
- Anything you could not verify is said to be unverified.

## Commands

Backend (in `backend/`, needs [uv](https://docs.astral.sh/uv/)):

```sh
uv sync                        # install (Python 3.11+)
uv run pytest -q               # tests: fakes and recordings only
uv run ruff check . ; uv run ruff format --check .
uv run linja serve             # the backend: REST + SSE, workers and scheduler
uv run linja dashboard         # open the Dashboard in a browser (needs linja serve)
```

Frontend (in `apps/web/`, needs Node 22+):

```sh
npm install
npm run build        # type check and build into dist/, served by linja serve
npm test             # desk pet motion and gesture tests
npm run dev          # development server; /api goes to linja serve on 127.0.0.1:8765
```

Desktop app (in `apps/desktop/src-tauri/`, needs Rust; build `apps/web` first):

```sh
cargo build
cargo test ; cargo clippy --all-targets ; cargo fmt --check
```

`LINJA_HOME` points LINJA at another data folder; use it to keep tests and experiments away from real data.
