# Discover

Two lists of papers to decide on: **New**, the new papers people are reading, and
**Classics**, the most cited papers on a topic. Both can be retitled in plain words and
filtered.

## Importance guessed by Claude over the newest arXiv matches

Status: rejected — replaced by [two lists](#two-lists-new-papers-people-are-reading-and-the-classics-of-a-topic); the pool was mostly papers nobody reads.

### Problem
The first version took the 25 newest arXiv papers per interest and had Claude score each
for importance and relevance from its abstract, because new papers have no citations.

### Alternatives considered
- Keeping it with a larger pool: arXiv takes anything and a broad interest matches
  hundreds of papers a week, so a bigger pool is more of the same noise and more tokens
  to score. An importance guess from an abstract cannot fix a pool that is mostly papers
  nobody will read, which is what the user saw.

## Two lists: new papers people are reading, and the classics of a topic

Status: implemented — the user does not want unknown preprints, and also wants a way to find famous papers.

### Problem
The newest arXiv matches per interest are mostly papers nobody will read (see
[the rejected decision](#importance-guessed-by-claude-over-the-newest-arxiv-matches)).
Separately, someone new to a topic wants its famous papers, which a recency feed never
shows.

### Decision
Discover has two lists, saved apart (`feed.json`, `classics.json`, `store.FEED_FILES`):
- **New** (`papers.hf_daily`): Hugging Face Daily Papers for each day of the window,
  where people pick and upvote the notable new arXiv papers. The 150 most upvoted in the
  window are kept (the API is asked for up to 100 a day). Importance is the upvote count,
  free. With a key, `ai.score` asks Claude for relevance to the interests only, with a
  why line and tags, in parallel batches of 30, once per paper and set of interests
  (`judged_for`); with no interests it is skipped. A failed batch is dropped and the
  others are kept. Best match sorts by relevance times the log of upvotes,
  so relevance leads and attention breaks ties.
- **Classics** (`papers.classics`): Semantic Scholar's bulk search for a topic and
  optional years, the 100 most cited, with influential citations beside them. No Claude
  scoring. A paper without an arXiv ID is listed with a Semantic Scholar link but cannot
  be opened. A 429 is retried three times with backoff; an optional Semantic Scholar key
  (`s2_key`) raises the rate limit.

A search that fails keeps the list it would replace. arXiv's API remains for opening a
paper by link, ID or title. Scores and plain titles of papers already in a list are kept
on the next search of it. Search and title rewriting save a list under one lock
(`store.feed_lock`), each re-reading it first so neither drops what the other wrote.

### Alternatives considered
- Citation counts for new papers: 46 of 48 papers in the user's arXiv feed had none.
- Keeping arXiv with a larger pool, or Claude guessing importance: see the rejected
  decision above.
- Claude judging every paper of the window: about 50 a day, so 700 in 14 days.

### Consequences
New is free to fill and rank; relevance costs tokens once per paper. Hugging Face
features mostly ML and LLM work, so other fields get a thin New list, and a relevant
paper with few upvotes can fall outside the 150. Semantic Scholar's free tier is often
busy, so a Classics search can take a few retries or fail until a key is added. Famous
papers from before arXiv cannot be opened.

## Plain-word titles per level

Status: implemented — the user could not tell what papers were about from their titles.

### Problem
Titles hide what a paper does behind project names, acronyms and jargon, so the feed
could not be scanned.

### Decision
`ai.plain_titles` rewrites titles from title and abstract, in batches of 40 at low
effort, with a style per explanation level (`TITLE_STYLE`). They are stored in the feed
as `plain.<level>`, made once per level: on Search at the current level, and through
`POST /api/plain-titles` when the user picks a level. Launching the app never writes them. The real title stays under the plain one.
The **Rewrite titles in plain words** switch is the `plain_titles` setting, so the server
skips them too when it is off.

### Alternatives considered
- Rewriting only the title of an opened paper: the problem is scanning the feed.
- A plain title independent of level: the user asked for it to follow the difficulty knob.

### Consequences
About 10 cents to retitle a 50-paper feed at one level. Titles in the library are not
rewritten: a paper keeps the plain titles it had in the feed when it was opened.
