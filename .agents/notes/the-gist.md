# The gist

Opening a paper gives an explanation written by Claude at one of five levels (Noob,
Apprentice, Medium, Tuff, God), opening with a verdict on whether it is worth reading in
full, and a chat to ask about the paper. It is for deciding whether to read the paper,
not for replacing it.

## Claude reads the whole PDF

Status: implemented — figures and tables carry the results a reader decides on.

### Problem
The decision to read a paper rests on its results, which sit in tables and figures. An
explanation from the abstract or extracted text alone misses them and invents nothing
checkable.

### Decision
`app/ai.py` sends the PDF as a base64 `document` block with a one-hour cache. The cache
key is the prefix up to that block, so the gist at every level and the chat send one
system prompt (`SYSTEM`) and put the paper first; what differs (the level's instructions,
the chat's) comes after it in the user turn. Over 22 MB, which base64 would push past the
32 MB request limit, it falls back to the text pypdf extracts. The model is
`claude-opus-5-5`: high effort for the gist, medium for chat. Every number in a chart must
name the table or figure it came from.

### Alternatives considered
- Extracted text only: cheaper, but loses figures and tables; kept only as the fallback
  for PDFs too large to send.
- A system prompt per level: what the first version did; each level then wrote its own
  cache entry at the one-hour write price and none read another's.
- Abstract only: what the Discover feed uses to triage, too thin to judge a paper on.

### Consequences
A 15-page paper costs about 20–30k input tokens for its first explanation; other levels
and questions within the hour read the PDF from cache. Whether the chat, at medium
effort, hits the cache the gist wrote at high effort is up to the API; later questions
hit the chat's own. The page limit the API sets on PDFs is not checked: a very long PDF
fails with the API's error.

## One explanation per level, kept

Status: implemented — the user asked that changing level rewrites the explanation and diagrams.

### Problem
The same paper needs a different explanation, diagram and amount of maths for a beginner
and for an expert, and regenerating on every switch costs money and time.

### Decision
Each level has its own reader, diagram, chart and equations instructions (`LEVELS` in
`app/ai.py`). An explanation is written once per paper and level and stored as
`data/gists/<id>.<level>.md`; switching back is instant. **Rewrite** writes the current
level again. Changing level while not on the Reader only marks it; the explanation is
written when the Reader is opened.

### Alternatives considered
- One explanation with expandable detail: the user asked for the explanation and the
  diagrams themselves to change per level.

### Consequences
Each level a paper is read at is a separate paid call.

## A verdict first, as a fenced JSON block

Status: implemented — the app exists to answer "should I read this?" first.

### Problem
The answer to whether to read the paper must be at the top and read at a glance, not
inside prose.

### Decision
The explanation starts with a ```` ```verdict ```` block of JSON (score, one line, read if,
skip if, prerequisites, reading time, where to start, novelty), which `render.js` draws
as a card. Diagrams are Mermaid and charts are Chart.js JSON in fenced blocks, drawn the
same way, so the whole explanation streams as one Markdown text.

### Alternatives considered
- Structured output for the whole explanation: no streaming text while it is written,
  and diagrams and prose would need a second format.

### Consequences
A malformed block shows as code instead of a card; the rest still renders.
