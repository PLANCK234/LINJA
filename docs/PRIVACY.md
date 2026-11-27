# What stays on your computer, and what is sent where

LINJA runs on your own computer. It has no server of its own, no account, and no telemetry. This page lists every place it sends something, so you can decide what to turn on.

## Stays on your computer

- Your study material, courses, lessons, questions, answers and mistakes notebook.
- The database and settings, in LINJA's data folder (your system's user configuration folder by default; the `LINJA_HOME` environment variable moves it).
- Files you put in a course folder. LINJA reads them and never changes them; its own versions are added next to them.
- Credentials: Canvas sign-in sessions or tokens and AI API keys go into the system keychain only, never into files, logs or the database.

LINJA's own interface talks to its backend over `127.0.0.1` with a token made fresh at every start. It does not listen on your network, with one exception below.

## Sent out, and only when you use it

| What | Where it goes | What is sent |
|---|---|---|
| Anything an AI does: plans, lessons, questions, answers, translations, the home-page chat | The AI you chose in Settings: the Codex CLI (OpenAI), or the API service whose key you added | The material and words needed for that task: a lesson's pages, a question, your message, an assignment's text and files |
| Collecting material from the web (Searcher) | Your AI service's web search; then the public pages it found | What you asked to learn. Only public, free pages are fetched, and only over `https://` |
| Public course supplements | The public course pages named in a learning plan | Nothing about you; the pages are fetched like a browser would |
| Canvas, if you connect it | Your school's Canvas address | Your sign-in, to read your courses, files and assignments. Nothing is handed in |
| Finding your school's Canvas address | Instructure (the company behind Canvas), `canvas.instructure.com` | Only the words you type in the search box. Words in Chinese, Japanese or Korean go to your AI first, to get the school's English name |
| Updates | GitHub, this project's releases | A request for the latest version number. Updates are signed and checked before they are installed |
| Phone practice, when you open it | Your phone, on the same local network | The question bank, through a temporary address with a random code that answers private network addresses only and closes after 15 minutes |

## Things to know

- **AI services see what you give them.** Pick one whose terms you accept. For courses with rules about AI, read them first: academic integrity is yours.
- **Course content is treated as untrusted.** Text from assignments and material is kept apart from LINJA's instructions to the AI, and LINJA switches off the command-line agent's plug-ins, connected apps and computer control for every call. A command-line agent's sandbox does not guarantee there is no network on every system, so keep secrets out of course folders.
- **Removing LINJA's data** is deleting its data folder; credentials are removed from the keychain by signing out of Canvas and removing API keys in Settings.
