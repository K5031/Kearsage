"""Finding and fetching papers: arXiv (opening + PDFs), Hugging Face Daily Papers (New),
Semantic Scholar (Classics), local PDFs."""

import hashlib
import json
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import UTC, datetime, timedelta

from pypdf import PdfReader

from . import store

UA = {"User-Agent": "Kearsage/0.1 (local desktop app)"}
ATOM = {"a": "http://www.w3.org/2005/Atom", "arxiv": "http://arxiv.org/schemas/atom"}
ARXIV_ID = re.compile(r"(\d{4}\.\d{4,5}|[a-z\-]+(?:\.[A-Z]{2})?/\d{7})(v\d+)?", re.I)

_last_arxiv_call = 0.0
_arxiv_lock = threading.Lock()


def _get(url, timeout=30, data=None, headers=None):
    req = urllib.request.Request(url, data=data, headers={**UA, **(headers or {})})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read()


def _arxiv_api(params: dict):
    """arXiv asks for ~3s between API calls."""
    global _last_arxiv_call
    with _arxiv_lock:
        wait = 3 - (time.time() - _last_arxiv_call)
        if wait > 0:
            time.sleep(wait)
        _last_arxiv_call = time.time()
    url = "https://export.arxiv.org/api/query?" + urllib.parse.urlencode(params)
    return _parse_atom(_get(url))


def _clean(s):
    return re.sub(r"\s+", " ", s or "").strip()


def _parse_atom(xml_bytes):
    root = ET.fromstring(xml_bytes)
    out = []
    for e in root.findall("a:entry", ATOM):
        abs_url = e.findtext("a:id", "", ATOM)
        m = ARXIV_ID.search(abs_url.split("/abs/")[-1])
        if not m:
            continue
        aid = m.group(1)
        out.append(
            {
                "id": aid,
                "source": "arxiv",
                "title": _clean(e.findtext("a:title", "", ATOM)),
                "abstract": _clean(e.findtext("a:summary", "", ATOM)),
                "authors": [_clean(a.findtext("a:name", "", ATOM)) for a in e.findall("a:author", ATOM)],
                "published": e.findtext("a:published", "", ATOM)[:10],
                "categories": [c.get("term") for c in e.findall("a:category", ATOM)],
                "comment": _clean(e.findtext("arxiv:comment", "", ATOM)),
                "url": f"https://arxiv.org/abs/{aid}",
                "pdf_url": f"https://arxiv.org/pdf/{aid}",
            }
        )
    return out


def parse_arxiv_id(text: str):
    text = text.strip()
    if "arxiv.org" in text or ARXIV_ID.fullmatch(text):
        m = ARXIV_ID.search(text.split("arxiv.org/")[-1])
        return m.group(1) if m else None
    return None


def arxiv_by_id(aid: str):
    res = _arxiv_api({"id_list": aid, "max_results": 1})
    return res[0] if res else None


def arxiv_search_title(q: str):
    res = _arxiv_api({"search_query": f'ti:"{q}"', "max_results": 5, "sortBy": "relevance"})
    if not res:
        res = _arxiv_api({"search_query": f"all:{q}", "max_results": 5, "sortBy": "relevance"})
    return res


def ensure_pdf(paper: dict):
    path = store.PDFS / f"{store.safe_id(paper['id'])}.pdf"
    if not path.exists():
        if not paper.get("pdf_url", "").startswith("https://arxiv.org/"):
            raise RuntimeError("Only arXiv PDFs are downloaded")
        data = _get(paper["pdf_url"], timeout=120)
        if not data.startswith(b"%PDF"):
            raise RuntimeError("Download didn't return a PDF")
        path.write_bytes(data)
    return path


def import_local_pdf(name: str, data: bytes):
    if not data.startswith(b"%PDF"):
        raise ValueError("That file isn't a PDF")
    pid = "local-" + hashlib.sha1(data).hexdigest()[:12]
    (store.PDFS / f"{pid}.pdf").write_bytes(data)
    title, abstract = name.rsplit(".", 1)[0], ""
    try:
        r = PdfReader(store.PDFS / f"{pid}.pdf")
        meta_title = (r.metadata.title or "").strip() if r.metadata else ""
        if len(meta_title) > 8:
            title = meta_title
        first = (r.pages[0].extract_text() or "")[:3000]
        m = re.search(r"abstract[\s.:—-]*(.{100,1500}?)(?:\n\s*\n|1\.?\s+introduction)", first, re.I | re.S)
        if m:
            abstract = re.sub(r"\s+", " ", m.group(1)).strip()
    except Exception:
        pass
    return {
        "id": pid,
        "source": "local",
        "title": title,
        "abstract": abstract,
        "authors": [],
        "published": datetime.now().date().isoformat(),
        "categories": [],
        "url": None,
        "pdf_url": None,
    }


def pdf_text(path):
    r = PdfReader(path)
    return "\n\n".join(f"[page {i + 1}]\n{p.extract_text() or ''}" for i, p in enumerate(r.pages))


def _arxiv_links(aid: str) -> dict:
    return {"url": f"https://arxiv.org/abs/{aid}", "pdf_url": f"https://arxiv.org/pdf/{aid}"}


def hf_daily(days: int, limit: int = 150, on_progress=None) -> list[dict]:
    """The most upvoted of the papers people put on Hugging Face Daily Papers in the last days."""
    today = datetime.now(UTC).date()
    found: dict[str, dict] = {}
    answered = 0
    for n in range(days):
        day = (today - timedelta(days=n)).isoformat()
        if on_progress:
            on_progress(f"Reading Hugging Face Daily Papers for {day}")
        try:
            items = json.loads(_get(f"https://huggingface.co/api/daily_papers?date={day}", timeout=20))
        except Exception as e:  # noqa: BLE001 - one missing day shouldn't lose the rest
            if on_progress:
                on_progress(f"Hugging Face error for {day}: {e}")
            continue
        answered += 1
        for item in items:
            p = item.get("paper") or {}
            if not p.get("id") or p["id"] in found:
                continue
            found[p["id"]] = {
                "id": p["id"],
                "source": "huggingface",
                "title": _clean(p.get("title")),
                "abstract": _clean(p.get("summary")),
                "authors": [a.get("name", "") for a in p.get("authors", [])],
                "published": (p.get("publishedAt") or day)[:10],
                "upvotes": p.get("upvotes") or 0,
                "github": p.get("githubRepo") or "",
                "has_code": bool(p.get("githubRepo")),
                **_arxiv_links(p["id"]),
            }
    if days and not answered:
        raise RuntimeError("Hugging Face didn't answer, so your list was kept as it was. Try again in a minute.")
    return sorted(found.values(), key=lambda p: p["upvotes"], reverse=True)[:limit]


S2_FIELDS = "title,abstract,year,citationCount,influentialCitationCount,externalIds,authors,venue"


def classics(topic: str, year_from=None, year_to=None, limit: int = 100, api_key: str = "", on_progress=None):
    """The most cited papers on a topic, from Semantic Scholar's bulk search."""
    params = {"query": topic, "sort": "citationCount:desc", "fields": S2_FIELDS}
    if year_from or year_to:
        params["year"] = f"{year_from or ''}-{year_to or ''}"
    url = "https://api.semanticscholar.org/graph/v1/paper/search/bulk?" + urllib.parse.urlencode(params)
    headers = {"x-api-key": api_key} if api_key else {}
    for attempt in range(4):
        if on_progress:
            on_progress(f"Asking Semantic Scholar for the most cited papers on “{topic}”")
        try:
            rows = json.loads(_get(url, headers=headers, timeout=30)).get("data") or []
            break
        except urllib.error.HTTPError as e:
            if e.code != 429 or attempt == 3:
                if e.code == 429:
                    raise RuntimeError(
                        "Semantic Scholar is busy. Try again in a minute, or add a free Semantic Scholar key in Settings."
                    ) from e
                raise
            if on_progress:
                on_progress("Semantic Scholar is busy; trying again…")
            time.sleep(2 * 2**attempt)
    out = []
    for r in rows[:limit]:
        aid = (r.get("externalIds") or {}).get("ArXiv")
        paper = {
            "id": aid or f"s2:{r['paperId']}",
            "source": "semanticscholar",
            "title": _clean(r.get("title")),
            "abstract": _clean(r.get("abstract")),
            "authors": [a.get("name", "") for a in r.get("authors") or []],
            "published": str(r.get("year") or ""),
            "citations": r.get("citationCount") or 0,
            "influential": r.get("influentialCitationCount") or 0,
            "venue": r.get("venue") or "",
            "openable": bool(aid),
        }
        if aid:
            paper.update(_arxiv_links(aid))
        else:
            paper.update(url=f"https://www.semanticscholar.org/paper/{r['paperId']}", pdf_url=None)
        out.append(paper)
    return out
