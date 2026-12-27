"""Finding and fetching papers: arXiv (search + PDFs), Semantic Scholar (citations), local PDFs."""

import hashlib
import json
import re
import threading
import time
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


def semantic_scholar(ids):
    """Best-effort citation counts. Free tier rate-limits hard, so failure is fine."""
    out = {}
    for i in range(0, len(ids), 100):
        chunk = ids[i : i + 100]
        body = json.dumps({"ids": [f"ARXIV:{a}" for a in chunk]}).encode()
        for _attempt in range(2):
            try:
                res = json.loads(
                    _get(
                        "https://api.semanticscholar.org/graph/v1/paper/batch?fields=citationCount,influentialCitationCount,venue",
                        data=body,
                        headers={"Content-Type": "application/json"},
                        timeout=20,
                    )
                )
                for aid, r in zip(chunk, res, strict=True):
                    if r:
                        out[aid] = {
                            "citations": r.get("citationCount"),
                            "influential": r.get("influentialCitationCount"),
                            "venue": r.get("venue") or "",
                        }
                break
            except Exception:
                time.sleep(2)
    return out


def discover(interests, categories, days=14, per_topic=25, on_progress=None):
    """Recent arXiv papers matching any interest (optionally restricted to categories),
    and the interests arXiv failed to answer for."""
    since = (datetime.now(UTC) - timedelta(days=days)).date().isoformat()
    cat_q = " OR ".join(f"cat:{c}" for c in categories if c.strip())
    found = {}
    failed = []
    for n, topic in enumerate(interests):
        topic = topic.strip()
        if not topic:
            continue
        if on_progress:
            on_progress(f"Searching arXiv for “{topic}” ({n + 1}/{len(interests)})")
        words = topic.replace('"', "")
        q = f'(ti:"{words}" OR abs:"{words}")'
        if cat_q:
            q += f" AND ({cat_q})"
        try:
            res = _arxiv_api(
                {"search_query": q, "max_results": per_topic, "sortBy": "submittedDate", "sortOrder": "descending"}
            )
        except Exception as e:
            failed.append(topic)
            if on_progress:
                on_progress(f"arXiv error for “{topic}”: {e}")
            continue
        for p in res:
            if p["published"] >= since:
                entry = found.setdefault(p["id"], p)
                entry["matched"] = sorted(set(entry.get("matched", [])) | {topic})
    papers = list(found.values())
    for p in papers:
        p["has_code"] = bool(
            re.search(
                r"github\.com|gitlab\.com|huggingface\.co|code (is|will be) (publicly )?available", p["abstract"], re.I
            )
        )
    return papers, failed
