"""Everything that talks to Claude: the gist, Q&A about a paper, and scoring the discovery feed."""

import base64
import json
import os
from concurrent.futures import ThreadPoolExecutor

import anthropic

from . import papers, store

MODEL = "claude-opus-5-5"
# Server-side refusal fallback: if a safety classifier declines, the API re-runs the
# request on a fallback model inside the same call; on models without one it is a no-op.
FALLBACK = {"betas": ["server-side-fallback-2026-07-01"], "fallbacks": "default"}
# Base64 adds a third, and the whole request must stay under 32 MB.
MAX_PDF_BYTES = 22 * 1024 * 1024


class NoKey(Exception):
    pass


def key_source() -> str:
    """'settings', 'environment' or '' when there is no key to use."""
    if store.get_config().get("api_key"):
        return "settings"
    if os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN"):
        return "environment"
    return ""


def client():
    source = key_source()
    if not source:
        raise NoKey("No Anthropic API key yet. Add one in Settings.")
    if source == "settings":
        return anthropic.Anthropic(api_key=store.get_config()["api_key"])
    return anthropic.Anthropic()


LEVEL_ORDER = ["noob", "apprentice", "medium", "tuff", "god"]
LEVELS = {
    "noob": {
        "label": "Noob",
        "reader": "a complete beginner. Explain like they're five: short sentences, everyday words, vivid analogies. ABSOLUTELY NO maths, no symbols, no LaTeX, no jargon (if a term is unavoidable, replace it with a plain description).",
        "diagram": "Very simple: 4-6 nodes, everyday words only (e.g. 'Sentence goes in', 'Each word looks at the others').",
        "equations": "Do NOT include an equations section. Instead write `## The maths, skipped` with 2-3 sentences describing in pure words what the maths is for, with zero symbols.",
        "chart": "If you include a chart, keep it to 2-4 bars with plain labels.",
    },
    "apprentice": {
        "label": "Apprentice",
        "reader": "someone who knows the basics of the field (e.g. what a neural network or a dataset is) but uses simple terms only. Define any technical word the first time in a few words. No LaTeX.",
        "diagram": "Simple: 5-8 nodes, plain labels; you may name main components (e.g. 'Encoder') with a short plain hint.",
        "equations": "Write `## The equations, in plain words`: for the 1-2 most important equations, describe in words only (no symbols, no LaTeX) what goes in, what comes out, and the intuition.",
        "chart": "One simple chart with clear plain labels.",
    },
    "medium": {
        "label": "Medium",
        "reader": "someone comfortable with the field: standard terminology is fine, skip textbook basics.",
        "diagram": "Moderate detail: 6-12 nodes, real component names, key data flow.",
        "equations": "Write `## The equations, decoded`: for the 1-3 key equations, show it in LaTeX between $$ $$, then explain it in words, saying what each symbol means and what the equation is trying to do.",
        "chart": "One chart of the headline comparison.",
    },
    "tuff": {
        "label": "Tuff",
        "reader": "a technically strong reader. Include most of the technical detail: architecture specifics, training setup, hyperparameters that matter, ablations. Concise, precise.",
        "diagram": "Detailed: real component names, sub-blocks, and where useful tensor shapes or dimensions on edges. You may use subgraphs.",
        "equations": "Write `## The equations`: include all equations central to the method in LaTeX ($$ $$ for display, $ $ inline), each with a compact explanation and how it connects to the others; note derivation steps the paper skips.",
        "chart": "One or two charts (headline results and an ablation if available).",
    },
    "god": {
        "label": "God",
        "reader": "a domain expert. Full technical depth, nothing simplified, no analogies unless they add precision. Focus on what's new relative to prior work (name the prior work), exact formulations, complexity, assumptions, experimental rigour and where the claims are fragile.",
        "diagram": "Full technical: complete architecture/algorithm with subgraphs, shapes/dimensions, and the exact order of operations.",
        "equations": "Write `## The formulation`: the full mathematical formulation in LaTeX (objective, key operators, complexity), precise notation, how it differs formally from prior formulations, and any gaps or hand-waving in the derivations.",
        "chart": "Charts for headline results and ablations where the paper provides numbers.",
    },
}


def level_of(name):
    return name if name in LEVELS else "medium"


# One system prompt for the gist at every level and for chat, so they all share the cached
# PDF: the cache key is the prefix (system, then the paper block), and anything that varies
# comes after the paper, in the user turn.
SYSTEM = """You are Kearsage. You help a reader decide whether a research paper is worth reading properly. You are NOT a replacement for the paper: point the reader to the exact sections, figures and tables worth their time. The user's message after the paper says what to write and for whom."""

GIST_TASK = """Give me the gist of this paper at the {label} level.

Write for {reader}

The reader's stated interests: {interests}

Be honest. If the paper is incremental, say so. If results are weak or narrow, say so. Never invent numbers: every number in a chart must come from the paper, and you must say which table/figure it came from.

Output GitHub-flavoured Markdown with EXACTLY these sections, in this order (use the headings shown):

## Verdict
A fenced code block with language `verdict` containing JSON with these keys:
{{"score": <1-10, how worth reading in full for THIS reader given their interests>,
  "one_line": "<the paper in one plain sentence>",
  "read_if": ["<2-3 short bullets>"],
  "skip_if": ["<1-3 short bullets>"],
  "prerequisites": ["<concepts you need to follow the full paper>"],
  "read_time_min": <realistic minutes to read properly>,
  "start_with": ["<e.g. '§3.2 (the core method)', 'Figure 2', 'Table 1'>"],
  "novelty": "<incremental | solid | significant | landmark>"}}

## The big idea
2-4 short paragraphs. Start with the problem and why it matters, then the key insight (with a concrete analogy unless the reader is an expert). No equations here.

## How it works
One diagram as a fenced code block with language `mermaid` (use flowchart TD, or LR only for 5 or fewer nodes; wrap every node label in double quotes; no HTML tags; no parentheses outside quotes). Diagram detail for this reader: {diagram} Then a short numbered walkthrough of the diagram.

## What they found
The headline results in plain words. If the paper reports comparable numbers, include ONE chart as a fenced code block with language `chart` containing a Chart.js v4 config as strict JSON (no functions, no comments): {{"type":"bar"|"line"|"radar", "data":{{...}}, "options":{{"plugins":{{"title":{{"display":true,"text":"..."}}}}}}}}, followed by a line "*Source: Table N / Figure N.*". Then say how big the improvement really is in practical terms. {chart}

MATHS SECTION (its heading depends on the reader's level): {equations}

## Catches & open questions
Bullet list: limitations, what's missing, what to be skeptical of.

## If you read it, read it like this
A short reading path: which sections to read, which to skim, which to skip, and what to look for in each."""

CHAT_TASK = """For this conversation: answer my questions about the paper clearly and briefly, for {reader}

Ground answers in the paper and cite where in it the answer comes from (section, figure, table, page). If the paper doesn't say, say so plainly, then (clearly labelled) give your general knowledge. Use Markdown. Use $...$ / $$...$$ for math, and when a picture helps you may include a ```mermaid diagram or a ```chart block (Chart.js v4 JSON config, numbers only from the paper)."""


def _paper_block(paper):
    """The paper as a cacheable content block: the PDF itself if possible (Claude sees figures), else text."""
    path = store.PDFS / f"{store.safe_id(paper['id'])}.pdf"
    if path.stat().st_size <= MAX_PDF_BYTES:
        block = {
            "type": "document",
            "source": {
                "type": "base64",
                "media_type": "application/pdf",
                "data": base64.standard_b64encode(path.read_bytes()).decode(),
            },
            "title": paper.get("title") or "paper",
        }
    else:
        block = {
            "type": "document",
            "source": {"type": "text", "media_type": "text/plain", "data": papers.pdf_text(path)},
            "title": paper.get("title") or "paper",
        }
    block["cache_control"] = {"type": "ephemeral", "ttl": "1h"}
    return block


def _stream(messages, effort, max_tokens=32000):
    """Yield ('status', str) and ('text', str) chunks. Raises on API errors."""
    c = client()
    with c.beta.messages.stream(
        model=MODEL,
        max_tokens=max_tokens,
        system=SYSTEM,
        messages=messages,
        output_config={"effort": effort},
        **FALLBACK,
    ) as s:
        for ev in s:
            if ev.type == "content_block_start" and ev.content_block.type == "thinking":
                yield ("status", "Thinking…")
            elif ev.type == "content_block_delta" and ev.delta.type == "text_delta":
                yield ("text", ev.delta.text)
        final = s.get_final_message()
    if final.stop_reason == "refusal":
        raise RuntimeError("Claude declined to answer this one.")
    if final.stop_reason == "max_tokens":
        yield ("text", "\n\n*(Output was cut off at the length limit.)*")


def gist(paper, level):
    cfg = store.get_config()
    L = LEVELS[level_of(level)]
    task = GIST_TASK.format(
        label=L["label"],
        reader=L["reader"],
        diagram=L["diagram"],
        chart=L["chart"],
        equations=L["equations"],
        interests=", ".join(cfg["interests"]) or "not specified",
    )
    msgs = [{"role": "user", "content": [_paper_block(paper), {"type": "text", "text": task}]}]
    yield from _stream(msgs, effort="high")


def chat(paper, history, question, level):
    """history: earlier turns [{role, content}], oldest first. The paper rides on the first
    user turn so the cached prefix stays identical across questions."""
    task = CHAT_TASK.format(reader=LEVELS[level_of(level)]["reader"])
    msgs = [{"role": m["role"], "content": m["content"]} for m in history]
    msgs.append({"role": "user", "content": question})
    first = [_paper_block(paper), {"type": "text", "text": task}, {"type": "text", "text": msgs[0]["content"]}]
    msgs[0] = {"role": "user", "content": first}
    yield from _stream(msgs, effort="medium", max_tokens=16000)


SCORE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["papers"],
    "properties": {
        "papers": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "relevance", "why", "tags"],
                "properties": {
                    "id": {"type": "string"},
                    "relevance": {"type": "integer"},
                    "why": {"type": "string"},
                    "tags": {"type": "array", "items": {"type": "string"}},
                },
            },
        }
    },
}

SCORE_PROMPT = """These new papers are already ones people are paying attention to. Judge each for a reader interested in: {interests}.

For each paper give:
- relevance (1-10): how closely it matches the reader's interests. 10 = squarely on one of them, 5 = related field, 1 = unrelated.
- why: ONE plain-English sentence (max 25 words) on what's new and why this reader might care. No hype.
- tags: 1-3 short topic tags.

Return every paper by its id.

Papers:
{papers}"""


def _batches(items: list, size: int) -> list[list]:
    return [items[i : i + size] for i in range(0, len(items), size)]


def _parallel(fn, batches: list[list]) -> dict:
    """Run fn on each batch at the same time (they are independent) and merge the results.
    A failed batch is skipped so the others, already paid for, are kept; if all fail, its error is raised."""
    out: dict = {}
    errors = []
    with ThreadPoolExecutor(max_workers=4) as pool:
        for future in [pool.submit(fn, b) for b in batches]:
            try:
                out.update(future.result())
            except Exception as e:  # noqa: BLE001
                errors.append(e)
    if errors and len(errors) == len(batches):
        raise errors[0]
    return out


def _json_reply(resp, key: str) -> list[dict]:
    if resp.stop_reason == "refusal":
        return []
    try:
        return json.loads("".join(b.text for b in resp.content if b.type == "text"))[key]
    except (json.JSONDecodeError, KeyError):
        return []


def score(feed_papers, on_progress=None):
    """Relevance to the user's interests, a why line and tags: {paper_id: {...}}."""
    cfg = store.get_config()
    c = client()
    if on_progress:
        on_progress(f"Judging relevance of {len(feed_papers)} papers")

    def one(chunk):
        listing = "\n\n".join(f"id: {p['id']}\ntitle: {p['title']}\nabstract: {p['abstract'][:1800]}" for p in chunk)
        resp = c.beta.messages.create(
            **FALLBACK,
            model=MODEL,
            max_tokens=16000,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": SCORE_SCHEMA}},
            messages=[
                {"role": "user", "content": SCORE_PROMPT.format(interests=", ".join(cfg["interests"]), papers=listing)}
            ],
        )
        return {
            r["id"]: {"relevance": max(1, min(10, r["relevance"])), "why": r["why"], "tags": r["tags"]}
            for r in _json_reply(resp, "papers")
        }

    return _parallel(one, _batches(feed_papers, 30))


TITLE_STYLE = {
    "noob": "Rewrite for a complete beginner: at most 12 everyday words, no jargon, no acronyms, no product/model names. Say what the work does or finds, like a newspaper headline for kids.",
    "apprentice": "Rewrite in simple terms for someone who knows the basics: at most 14 words; one well-known field term (e.g. 'neural network', 'robot') is fine; spell out any acronym.",
    "medium": "Rewrite as a clear plain-English headline for someone comfortable with the field: at most 16 words; standard terms are fine; expand uncommon acronyms; replace catchy project names with what the thing is.",
    "tuff": "Rewrite as a concise technical headline: at most 18 words; keep precise terminology; drop marketing and project names; state the method and the main result.",
    "god": "Rewrite as a precise expert one-liner of the actual contribution: at most 20 words; full technical vocabulary; replace cute names with the mechanism; say what is new versus prior work.",
}

TITLE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["titles"],
    "properties": {
        "titles": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "plain"],
                "properties": {"id": {"type": "string"}, "plain": {"type": "string"}},
            },
        }
    },
}

TITLE_PROMPT = """Paper titles are often unreadable: jargon, acronyms and catchy project names hide what the paper is about. For each paper below, write a replacement title that tells the reader what the paper is actually about.

{style}

Be accurate to the abstract; never overclaim or add hype. Do not end with a full stop. Return every paper by its id.

Papers:
{papers}"""


def plain_titles(papers_, level, on_progress=None):
    """Return {paper_id: simplified title} at the given level."""
    level = level_of(level)
    c = client()
    if on_progress:
        on_progress(f"Simplifying {len(papers_)} titles")

    def one(chunk):
        listing = "\n\n".join(f"id: {p['id']}\ntitle: {p['title']}\nabstract: {p['abstract'][:700]}" for p in chunk)
        resp = c.beta.messages.create(
            **FALLBACK,
            model=MODEL,
            max_tokens=8000,
            output_config={"effort": "low", "format": {"type": "json_schema", "schema": TITLE_SCHEMA}},
            messages=[{"role": "user", "content": TITLE_PROMPT.format(style=TITLE_STYLE[level], papers=listing)}],
        )
        return {r["id"]: r["plain"].strip().rstrip(".") for r in _json_reply(resp, "titles") if r["plain"].strip()}

    return _parallel(one, _batches(papers_, 40))
