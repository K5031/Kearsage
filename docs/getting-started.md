# Getting started

## Open Kearsage

Open **Kearsage** from your app menu, or run `./run.sh` in the project folder. It opens in
its own window, and closing the window quits it. The first launch sets up its Python
environment in `.venv`, which takes a few seconds.

If you move the folder, run `./install-desktop.sh` to fix the menu entry. `./run.sh
--browser` opens it in a Chromium app window instead.

You need the system's WebKitGTK and PyGObject (`python-gobject` and `webkit2gtk-4.1` on
Arch).

## Settings

Click **⚙** at the top right.

- **Anthropic API key**: needed for explanations, questions, scoring and plain titles.
  You can also set `ANTHROPIC_API_KEY` instead. Leave the field blank to keep a saved key.
- **Your interests**: one per line. Discover searches for these and judges relevance by
  them.
- **arXiv categories**: comma-separated, such as `cs.LG, cs.CV`. Leave empty for all.
- **Default explanation level**: Noob, Apprentice, Medium, Tuff or God.

Everything (settings, papers, explanations, chats) stays on your computer in `data/`.
