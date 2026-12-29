"""Local HTTP API + static UI for Kearsage."""

import json
import threading
import time
from pathlib import Path
from urllib.parse import urlsplit

import anthropic
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.concurrency import run_in_threadpool

from . import ai, papers, store

app = FastAPI(title="Kearsage")
STATIC = Path(__file__).parent / "static"


LOCAL_HOSTS = {"127.0.0.1", "localhost"}


@app.middleware("http")
async def local_only(request, call_next):
    """Only this app's own window may talk to the server: a web page you visit can neither
    call it (Origin) nor read from it by rebinding a domain to 127.0.0.1 (Host)."""
    host = urlsplit("//" + request.headers.get("host", "")).hostname
    origin = request.headers.get("origin")
    if host not in LOCAL_HOSTS or (origin and urlsplit(origin).hostname not in LOCAL_HOSTS):
        return PlainTextResponse("Forbidden", status_code=403)
    return await call_next(request)


@app.middleware("http")
async def no_stale_ui(request, call_next):
    """Make the window re-check UI files so app updates show up without clearing caches."""
    resp = await call_next(request)
    if request.url.path == "/" or (request.url.path.startswith("/static/") and "/lib/" not in request.url.path):
        resp.headers["Cache-Control"] = "no-cache"
    return resp


def sse(gen):
    def wrap():
        try:
            for item in gen:
                yield f"data: {json.dumps(item)}\n\n"
        except ai.NoKey as e:
            yield f"data: {json.dumps({'type': 'error', 'error': str(e), 'nokey': True})}\n\n"
        except anthropic.AuthenticationError:
            yield f"data: {json.dumps({'type': 'error', 'error': 'Your Anthropic API key was rejected. Check it in Settings.', 'nokey': True})}\n\n"
        except anthropic.APIStatusError as e:
            yield f"data: {json.dumps({'type': 'error', 'error': f'Claude API error {e.status_code}: {e.message}'})}\n\n"
        except anthropic.APIConnectionError:
            yield f"data: {json.dumps({'type': 'error', 'error': 'Could not reach the Claude API. Check your connection.'})}\n\n"
        except Exception as e:  # noqa: BLE001
            yield f"data: {json.dumps({'type': 'error', 'error': str(e)})}\n\n"

    return StreamingResponse(
        wrap(), media_type="text/event-stream", headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    )


def _paper(pid):
    p = store.library().get(pid)
    if not p:
        raise HTTPException(404, "Paper not in library")
    return p


# ---------- settings
@app.get("/api/config")
def get_config():
    cfg = store.get_config()
    key = cfg.pop("api_key")
    cfg["has_s2_key"] = bool(cfg.pop("s2_key", ""))
    source = ai.key_source()
    cfg["has_key"] = bool(source)
    cfg["key_hint"] = ("…" + key[-4:]) if key else ("from environment" if source else "")
    cfg["levels"] = [{"id": k, "label": ai.LEVELS[k]["label"]} for k in ai.LEVEL_ORDER]
    return cfg


@app.post("/api/config")
async def set_config(req: Request):
    body = await req.json()
    for k in ("api_key", "s2_key"):
        if k in body and not body[k]:
            body.pop(k)  # blank field = keep the saved key
    if "level" in body:
        body["level"] = ai.level_of(body["level"])
    store.save_config(body)
    return get_config()


# ---------- library / opening papers
@app.get("/api/library")
def get_library():
    lib = sorted(store.library().values(), key=lambda p: p.get("opened_at", 0), reverse=True)
    for p in lib:
        p["gist_levels"] = store.gist_levels(p["id"])
        p["has_pdf"] = (store.PDFS / f"{store.safe_id(p['id'])}.pdf").exists()
    return lib


@app.post("/api/open")
async def open_paper(req: Request):
    """Open by arXiv URL/ID, or by title search (returns candidates)."""
    body = await req.json()
    q = (body.get("query") or "").strip()
    if not q:
        raise HTTPException(400, "Type an arXiv link, ID or title")
    paper = body.get("paper")  # a feed card passes its metadata straight through
    if not paper:
        aid = papers.parse_arxiv_id(q)
        if aid:
            paper = papers.arxiv_by_id(aid)
            if not paper:
                raise HTTPException(404, f"arXiv has no paper {aid}")
        else:
            cands = papers.arxiv_search_title(q)
            if not cands:
                raise HTTPException(404, "No arXiv paper found for that title")
            return {"candidates": cands}
    try:
        papers.ensure_pdf(paper)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(502, f"Couldn't download the PDF: {e}") from e
    paper["opened_at"] = time.time()
    return {"paper": store.upsert_paper(paper)}


@app.post("/api/upload")
async def upload(req: Request, name: str = "paper.pdf"):
    data = await req.body()
    try:
        p = papers.import_local_pdf(name, data)
    except ValueError as e:
        raise HTTPException(400, str(e)) from e
    p["opened_at"] = time.time()
    return {"paper": store.upsert_paper(p)}


@app.post("/api/save")
async def save_for_later(req: Request):
    paper = (await req.json())["paper"]
    paper = {k: v for k, v in paper.items() if k != "in_library"}
    paper["saved"] = True
    paper.setdefault("opened_at", time.time())
    return {"paper": store.upsert_paper(paper)}


@app.delete("/api/library/{pid}")
def delete_paper(pid: str):
    store.remove_paper(pid)
    return {"ok": True}


@app.get("/api/pdf/{pid}")
def pdf(pid: str):
    _paper(pid)
    path = store.PDFS / f"{store.safe_id(pid)}.pdf"
    if not path.exists():
        raise HTTPException(404)
    return FileResponse(path, media_type="application/pdf")


# ---------- gist
@app.get("/api/gist/{pid}")
def gist(pid: str, level: str = "medium", regen: int = 0):
    paper = _paper(pid)
    level = ai.level_of(level)
    cached = None if regen else store.get_gist(pid, level)

    def gen():
        if cached:
            yield {"type": "text", "text": cached}
            yield {"type": "done", "cached": True}
            return
        yield {"type": "status", "status": "Reading the paper…"}
        buf = []
        for kind, val in ai.gist(paper, level):
            if kind == "text":
                buf.append(val)
                yield {"type": "text", "text": val}
            else:
                yield {"type": "status", "status": val}
        store.save_gist(pid, level, "".join(buf))
        yield {"type": "done"}

    return sse(gen())


# ---------- chat
@app.get("/api/chat/{pid}")
def chat_history(pid: str):
    return store.get_chat(pid)


@app.delete("/api/chat/{pid}")
def chat_clear(pid: str):
    store.save_chat(pid, [])
    return {"ok": True}


@app.post("/api/chat/{pid}")
async def chat(pid: str, req: Request):
    paper = _paper(pid)
    body = await req.json()
    q = (body.get("message") or "").strip()
    if not q:
        raise HTTPException(400, "Empty question")
    level = ai.level_of(body.get("level", "medium"))
    history = store.get_chat(pid)

    def gen():
        buf = []
        for kind, val in ai.chat(paper, history, q, level):
            if kind == "text":
                buf.append(val)
                yield {"type": "text", "text": val}
            else:
                yield {"type": "status", "status": val}
        store.append_chat(pid, [{"role": "user", "content": q}, {"role": "assistant", "content": "".join(buf)}])
        yield {"type": "done"}

    return sse(gen())


# ---------- discovery
_job = {"running": False, "log": [], "error": None}


def _run_discover(params: dict):
    """A Search of one list: "new" (Hugging Face, Claude judges relevance) or "classics"
    (Semantic Scholar, ranked by citations, no Claude scoring). A failed search keeps the list."""
    mode = params["mode"]
    log = _job["log"].append
    try:
        cfg = store.get_config()
        if mode == "new":
            found = papers.hf_daily(params["days"], on_progress=log)
        else:
            found = papers.classics(
                params["topic"], params.get("year_from"), params.get("year_to"), api_key=cfg["s2_key"], on_progress=log
            )
        log(f"Found {len(found)} papers")
        _carry_over(found, {p["id"]: p for p in store.get_feed(mode)["papers"]})
        interests = cfg["interests"]
        todo = [p for p in found if p.get("judged_for") != interests] if mode == "new" else []
        if todo and not interests:
            log("No interests in Settings, so relevance wasn't judged.")
        elif todo:
            try:
                scores = ai.score(todo, on_progress=log)
                for p in todo:
                    if p["id"] in scores:
                        p.update(scores[p["id"]], judged_for=interests)
            except (ai.NoKey, anthropic.AuthenticationError):
                log("No valid API key: ranked by upvotes only. Add a key in Settings to judge relevance.")
            except Exception as e:  # noqa: BLE001 - never lose the list over scoring
                log(f"Judging relevance failed: {e}")
        level = ai.level_of(cfg.get("level"))
        need = [p for p in found if level not in p.get("plain", {})]
        if need and cfg.get("plain_titles", True):
            try:
                got = ai.plain_titles(need, level, on_progress=log)
                for p in need:
                    if p["id"] in got:
                        p.setdefault("plain", {})[level] = got[p["id"]]
            except ai.NoKey:
                pass
            except Exception as e:  # noqa: BLE001
                log(f"Couldn't simplify titles: {e}")
        with store.feed_lock:
            # titles written while this search ran are kept too
            _carry_over(found, {p["id"]: p for p in store.get_feed(mode)["papers"]})
            query = {k: v for k, v in params.items() if k != "mode"}
            store.save_feed({"papers": found, "updated": time.time(), "query": query}, mode)
        log("Done")
    except Exception as e:  # noqa: BLE001
        _job["error"] = str(e)
        log(f"Error: {e}")
    finally:
        _job["running"] = False


def _carry_over(found, old):
    """Keep earlier AI scores and plain titles, so only genuinely new papers are paid for."""
    for p in found:
        before = old.get(p["id"])
        if not before:
            continue
        p["plain"] = {**before.get("plain", {}), **p.get("plain", {})}
        if "relevance" in before and "relevance" not in p:
            for k in ("relevance", "why", "tags", "judged_for"):
                p[k] = before.get(k)


def _mode(value) -> str:
    if value not in store.FEED_FILES:
        raise HTTPException(400, "Unknown list")
    return value


def _number(value, what: str):
    try:
        return int(value) if str(value if value is not None else "").strip() else None
    except ValueError as e:
        raise HTTPException(400, f"{what} must be a number") from e


@app.post("/api/discover")
async def discover(req: Request):
    body = await req.json()
    mode = _mode(body.get("mode", "new"))
    if mode == "new":
        params = {"mode": mode, "days": max(1, min(30, _number(body.get("days", 7), "Days") or 7))}
    else:
        topic = (body.get("topic") or "").strip()
        if not topic:
            raise HTTPException(400, "Type a topic to find its classics")
        params = {
            "mode": mode,
            "topic": topic,
            "year_from": _number(body.get("year_from"), "From year"),
            "year_to": _number(body.get("year_to"), "To year"),
        }
    if _job["running"]:
        return {"started": False}
    _job.update(running=True, log=[], error=None)
    threading.Thread(target=_run_discover, args=(params,), daemon=True).start()
    return {"started": True}


@app.get("/api/discover/status")
def discover_status():
    return _job


@app.post("/api/plain-titles")
async def plain_titles(req: Request):
    """Simplify feed titles at a level (only the ones not done yet). Returns {id: title}."""
    body = await req.json()
    level, mode = ai.level_of(body.get("level")), _mode(body.get("mode", "new"))

    def work():
        need = [p for p in store.get_feed(mode)["papers"] if level not in p.get("plain", {})]
        got = ai.plain_titles(need, level) if need else {}
        with store.feed_lock:  # a Search may have saved a new feed meanwhile
            feed = store.get_feed(mode)
            for p in feed["papers"]:
                if p["id"] in got:
                    p.setdefault("plain", {})[level] = got[p["id"]]
            if got:
                store.save_feed(feed, mode)
        return {p["id"]: p["plain"][level] for p in feed["papers"] if level in p.get("plain", {})}

    try:
        return {"level": level, "titles": await run_in_threadpool(work)}
    except ai.NoKey as e:
        raise HTTPException(401, str(e)) from e
    except anthropic.AuthenticationError as e:
        raise HTTPException(401, "Your Anthropic API key was rejected. Check it in Settings.") from e
    except anthropic.APIError as e:
        raise HTTPException(502, f"Claude API error: {e}") from e


@app.get("/api/feed")
def feed(mode: str = "new"):
    f = store.get_feed(_mode(mode))
    lib = store.library()
    for p in f["papers"]:
        p["in_library"] = p["id"] in lib
    return f


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")


app.mount("/static", StaticFiles(directory=STATIC), name="static")
