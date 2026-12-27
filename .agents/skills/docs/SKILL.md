---
name: docs
description: Write or update the user docs in docs/. Use when a change alters what a user sees or does (commands, keys, settings, defaults, limits), or when asked to write documentation.
---

# Writing the docs

`docs/` is the user wiki. Working records (designs, reasons, plans) go in
`.agents/notes/`, never here.

- **Which page:** the one for what the reader wants to do (getting started, doing a task,
  a setting, how it works). `docs/README.md` is the index: a new page gets a line there.
- **Same change:** a change to commands, keys, settings, defaults or limits updates the
  affected page in the same commit. Search `docs/` for the old name or number first.
- **Style:** concise, plain language, second person ("you"), present tense. Name a
  control as the interface shows it, in bold. Say what happens and what it costs; leave
  out how it is built.
- **Links:** relative markdown links; `scripts/check_notes.py` checks they resolve.
