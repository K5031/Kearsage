# Kearsage

Get the gist of a research paper fast, so you can decide whether it's worth reading properly.

- **The gist**: open a paper (arXiv link, ID, title, or your own PDF) and Claude reads the whole PDF, figures included. You get a verdict card (worth reading? read it if / skip it if / what you'll need / where to start), the big idea, a diagram of how it works, a chart of the results (numbers taken from the paper, with the table or figure they came from), the equations, catches, and a reading plan.
- **Five levels**: Noob, Apprentice, Medium, Tuff, God. Switching level rewrites the explanation and diagrams. Each level is saved, so switching back is instant (a dot marks the levels already written).
- **Ask about it**: chat with Claude about the paper. Answers say where in the paper they come from.
- **Discover**: pulls recent arXiv papers matching your interests. Claude scores each one for importance and relevance and writes one line on why it matters. Citation counts come from Semantic Scholar when it responds. Filter by importance, relevance, date, category, topic and code availability, and sort by any of them.

## Run

Launch **Kearsage** from your app menu, or run:

```bash
./run.sh
```

It opens in its own native window (GTK WebKit via pywebview). Closing the window quits it. The first launch sets up a private Python environment in `.venv`, which takes a few seconds. If you move the folder, run `./install-desktop.sh` to update the menu entry. `./run.sh --browser` uses a Chromium app window instead.

Add your Anthropic API key under ⚙ Settings, or set `ANTHROPIC_API_KEY`. Everything is stored locally in `data/`.

Model: `claude-opus-5-5`. Rough cost per explanation: a 15-page paper is about 20–30k input tokens. Asking follow-up questions reuses the cached PDF, so it costs much less.

## Docs

How to use it: [docs/](docs/README.md). How it is built and why: [.agents/notes/](.agents/notes/README.md) and [AGENTS.md](AGENTS.md).
