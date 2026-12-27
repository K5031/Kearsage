# Kearsage

A desktop app that gives the gist of a research paper fast, at the reader's level (Noob to God), so
they can decide whether to read it properly; it also finds and ranks new arXiv papers on their
interests. It is for deciding whether to read a paper, never for replacing it. Read before coding:
- `docs/README.md`: what it does, for its users.
- `.agents/notes/`: why it is built the way it is.

## Stack
Python 3.14 (the system Python; `.venv` has system site packages for PyGObject), set up by `run.sh`
from `requirements.txt`. FastAPI and uvicorn serve `app/`; pywebview with GTK shows the window; the
`anthropic` client calls `claude-opus-5-5`. The interface is plain HTML, CSS and JavaScript in
`app/static/` with vendored libraries in `app/static/lib/`. JSON files in `data/` for storage. Tests are
plain scripts with asserts; ruff lints and formats.

## Rules
- Define expected behavior as a test before implementing it.
- No speculative abstractions, no features the user has not asked for, no unrequested refactoring.
- No migration or compatibility code for older data, settings or flags unless the user asks for it.
- Prefer established libraries over custom mechanisms.
- The user's `data/` holds their API key and papers: tests set `KEARSAGE_DATA` to a temp dir
  (`tests/_setup.py`), and tests never call Claude or the network.
- Every paid Claude call starts from something the user did (Search, opening the Reader, a level
  they picked, a question). Don't add calls that run on their own.

## Ambiguity
If the requirements are ambiguous, contradictory or wrong, do not silently work around them. Record it as a proposed decision in the Agent Note of its feature (what, where, proposed fix) and continue with the most reasonable reading.

## Documentation
`docs/` is the user wiki: concise, plain language, organized by what a reader wants to do. When a change alters user-facing behavior (commands, keys, settings, defaults, limits), update the affected page in the same change (the `docs` skill). Working records go in `.agents/`, never in `docs/`.

## Agent Notes
Design decisions live in `.agents/notes/` as **Agent Notes**, one per feature: the why and what was given up, which code and docs can't carry. Read `.agents/notes/README.md` before writing or changing one. Before changing architecture, adding a dependency or switching approach, read the note of the feature; if the change contradicts an implemented decision, flag it and ask.

`.agents/` holds only the notes, `skills/` (workflows, also at `.claude/skills/`) and `todo.md` (what is wanted and not started). No running logs: a choice that needs its reason kept goes in the note of its feature.

## Code style
Professional, typed, concise. Comments only where needed to understand the code.

## Committing and pushing
Follow the `commit` skill (`.agents/skills/commit/SKILL.md`): before a commit, the checks (the tests and the linter below, and the notes check; only the notes check for a Markdown-only change); before a push, a fresh subagent reviews everything not yet pushed. In your summary after a push, name findings you did not fix and why.

## Commands
- Tests: `set -o pipefail; for t in store papers ai server; do .venv/bin/python tests/test_$t.py || exit 1; done`
- Lint: `uvx ruff check app main.py tests && uvx ruff format --check app main.py tests`
- JavaScript syntax: `for f in app/static/*.js; do node --check "$f" || exit 1; done`
- Notes and links: `python3 scripts/check_notes.py`
- Run the app: `./run.sh` (`--browser` for a Chromium window, `--no-window --port N` for the server only)
