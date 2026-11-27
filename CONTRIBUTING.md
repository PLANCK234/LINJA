# Contributing to LINJA

Thank you for helping. LINJA is a study assistant that runs on the user's own computer; contributions that make learning easier, keep data local and stay honest about what the AI did are the most welcome.

## Before you start

- Read [AGENTS.md](AGENTS.md). Its rules apply to people as much as to AI agents, especially: only the submission module writes to Canvas, credentials go to the system keychain only, user files are never overwritten, and nothing is reported as done before it is.
- For anything larger than a fix, open an issue first and describe the problem and your idea. The design is kept consistent by the maintainer, and a short discussion saves rework.
- No new dependencies without discussing them first.

## Setting up

You need [uv](https://docs.astral.sh/uv/), Node 22+, and Rust (with the platform's build tools) for the desktop app.

```sh
cd apps/web && npm install && npm run build
cd ../../backend && uv sync
uv run linja serve            # the backend; leave it running
uv run linja dashboard        # in another terminal: the Dashboard in your browser
```

Or run the desktop app, which starts the backend itself: `cd apps/desktop/src-tauri && cargo run`.

Set `LINJA_HOME` to a throwaway folder while you work, so your real data is never touched.

## Checks before a pull request

```sh
# backend/
uv run ruff check . ; uv run ruff format --check . ; uv run pytest -q
# apps/web/
npx tsc --noEmit -p . ; npm test ; npm run build
# apps/desktop/src-tauri/ (if you changed the desktop app)
cargo fmt --check ; cargo clippy --all-targets ; cargo test
```

All of them must pass. Tests use fakes and recordings: never a real Canvas, a real AI service, or real course content, names or tokens.

## Pull requests

- One change per pull request, with tests for new or changed logic.
- New user-facing text goes into both `apps/web/src/i18n/en.json` and `zh-CN.json` (or the backend's), with the same keys.
- Styles use the tokens in `apps/web/src/styles/tokens.css`.
- Say what you changed, what you did not, and what you could not verify.

## Prompts

The prompts in `backend/linja/prompts/` and the Prompt Packs in `packs/` are data written and reviewed by people. Improvements are welcome as suggestions in a pull request or an issue, with an example of what went wrong.

## Security

If you find a way for course content to make LINJA act against its user (prompt injection reaching tools, credentials leaking, files changed that should not be), please report it privately through GitHub's security advisories rather than in a public issue.

## Licence

By contributing you agree that your contribution is licensed under [AGPL-3.0-only](LICENSE).
