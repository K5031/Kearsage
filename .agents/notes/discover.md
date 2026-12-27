# Discover

A feed of recent arXiv papers matching the user's interests, which Claude scores for
importance and relevance and can retitle in plain words, with filters to narrow it.

## Importance and relevance from Claude, citations beside them

Status: implemented — new papers have no citations yet, so the importance must come from reading them.

### Problem
The feed is papers from the last days or weeks. Citation counts are zero or missing for
nearly all of them, so they cannot rank what is worth a look.

### Decision
`ai.score` sends titles and abstracts in batches of 30 at low effort with a JSON schema,
and gets importance (1–10, for the field), relevance (1–10, for the user's interests), a
one-line why and tags. Semantic Scholar citation counts are fetched best-effort and shown
beside the scores, never mixed into them. Scores and plain titles of papers already in the
feed are kept on the next Search, so only new papers are paid for. When arXiv fails on
every interest the feed is left as it was; when it fails on some, their papers stay with
their scores. Search and title rewriting save the feed under one lock (`store.feed_lock`),
each re-reading it first so neither drops what the other wrote.

### Alternatives considered
- Citation counts as the ranking: empty for recent papers.
- Semantic Scholar as the paper source: rate-limits hard on the free tier; arXiv's API
  is used instead, three seconds apart.

### Consequences
Importance is a judgement from the abstract and can be wrong; the why line lets the user
check it. A Search without an API key still fills the feed, unscored.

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
