"""arXiv IDs and feed parsing, the New and Classics lists. No network."""

import json
from datetime import UTC, datetime

import _setup  # noqa: F401

from app import papers

TODAY = datetime.now(UTC).date().isoformat()

ATOM_FEED = f"""<?xml version="1.0"?>
<feed xmlns="http://www.w3.org/2005/Atom" xmlns:arxiv="http://arxiv.org/schemas/atom">
  <entry>
    <id>http://arxiv.org/abs/2401.12345v2</id>
    <title>A   Title
      Over Lines</title>
    <summary> Code at github.com/x/y. </summary>
    <author><name>Ada Lovelace</name></author>
    <published>{TODAY}T00:00:00Z</published>
    <category term="cs.LG"/>
    <arxiv:comment>10 pages</arxiv:comment>
  </entry>
</feed>""".encode()


def test_parse_arxiv_id() -> None:
    assert papers.parse_arxiv_id("2401.12345") == "2401.12345"
    assert papers.parse_arxiv_id("2401.12345v3") == "2401.12345"
    assert papers.parse_arxiv_id("https://arxiv.org/abs/2401.12345v1") == "2401.12345"
    assert papers.parse_arxiv_id("https://arxiv.org/pdf/2401.12345") == "2401.12345"
    assert papers.parse_arxiv_id("hep-th/9901001") == "hep-th/9901001"
    assert papers.parse_arxiv_id("attention is all you need") is None


def test_parse_atom() -> None:
    [p] = papers._parse_atom(ATOM_FEED)
    assert p["id"] == "2401.12345"
    assert p["title"] == "A Title Over Lines"
    assert p["authors"] == ["Ada Lovelace"]
    assert p["pdf_url"] == "https://arxiv.org/pdf/2401.12345"


def hf_item(aid: str, upvotes: int, repo: str | None = None) -> dict:
    paper = {
        "id": aid,
        "title": f"T {aid}",
        "summary": " An  abstract. ",
        "authors": [{"name": "Ada"}],
        "publishedAt": f"{TODAY}T00:00:00.000Z",
        "upvotes": upvotes,
        "githubRepo": repo,
    }
    return {"paper": paper}


def test_new_papers_are_the_most_upvoted_of_the_window() -> None:
    days = {}

    def get(url, **kw):
        day = url.split("date=")[1].split("&")[0]
        assert "limit=100" in url
        days[day] = True
        first = len(days) == 1
        items = (
            [hf_item("2612.1", 5), hf_item("2612.2", 50, "https://github.com/x/y")]
            if first
            else [hf_item("2612.2", 50), hf_item("2612.3", 20)]
        )
        return json.dumps(items).encode()

    papers._get = get
    found = papers.hf_daily(2, limit=2)
    assert len(days) == 2 and TODAY in days
    assert [p["id"] for p in found] == ["2612.2", "2612.3"]
    top = found[0]
    assert top["upvotes"] == 50 and top["has_code"] and top["abstract"] == "An abstract."
    assert top["authors"] == ["Ada"] and top["pdf_url"] == "https://arxiv.org/pdf/2612.2"


def test_new_papers_survive_a_failed_day_but_not_all_failing() -> None:
    def some_fail(url, **kw):
        if TODAY in url:
            raise OSError("down")
        return json.dumps([hf_item("2612.9", 3)]).encode()

    papers._get = some_fail
    assert [p["id"] for p in papers.hf_daily(2)] == ["2612.9"]

    def all_fail(url, **kw):
        raise OSError("down")

    papers._get = all_fail
    try:
        papers.hf_daily(2)
    except RuntimeError:
        return
    raise AssertionError("a search where every day failed must raise")


S2_REPLY = {
    "data": [
        {
            "paperId": "p1",
            "externalIds": {"ArXiv": "1706.03762"},
            "title": "Attention Is All You Need",
            "abstract": "Transformers.",
            "year": 2017,
            "citationCount": 100000,
            "influentialCitationCount": 9000,
            "authors": [{"name": "Vaswani"}],
            "venue": "NeurIPS",
        },
        {
            "paperId": "p2",
            "externalIds": {},
            "title": "Old Classic",
            "abstract": None,
            "year": 1986,
            "citationCount": 50000,
            "influentialCitationCount": 2000,
            "authors": [],
            "venue": "",
        },
    ]
}


def test_classics_are_the_most_cited_and_mark_what_cannot_be_opened() -> None:
    seen = []

    def get(url, headers=None, **kw):
        seen.append((url, headers or {}))
        return json.dumps(S2_REPLY).encode()

    papers._get = get
    found = papers.classics("transformers", 2015, 2020, api_key="s2-key")
    url, headers = seen[0]
    assert "query=transformers" in url and "year=2015-2020" in url and "citationCount%3Adesc" in url
    assert headers.get("x-api-key") == "s2-key"
    first, second = found
    assert first["id"] == "1706.03762" and first["openable"] and first["citations"] == 100000
    assert first["influential"] == 9000 and first["published"] == "2017"
    assert second["id"] == "s2:p2" and not second["openable"] and second["abstract"] == ""
    assert second["url"] == "https://www.semanticscholar.org/paper/p2"
    papers._get = lambda url, headers=None, **kw: seen.append((url, headers or {})) or json.dumps(S2_REPLY).encode()
    papers.classics("rl")
    assert "year=" not in seen[-1][0] and "x-api-key" not in seen[-1][1]


def test_classics_explain_other_errors_plainly() -> None:
    import urllib.error

    def bad(url, **kw):
        raise urllib.error.HTTPError(url, 400, "Bad Request", {}, None)

    papers._get = bad
    try:
        papers.classics("rl", 2020, 2010)
    except RuntimeError as e:
        assert "Semantic Scholar" in str(e) and "HTTP" not in str(e)
        return
    raise AssertionError("should raise a plain error")


def test_classics_retry_when_semantic_scholar_is_busy() -> None:
    import urllib.error

    tries, waits = [], []
    papers.time.sleep = waits.append

    def busy_twice(url, **kw):
        tries.append(url)
        if len(tries) <= 2:
            raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)
        return json.dumps(S2_REPLY).encode()

    papers._get = busy_twice
    assert len(papers.classics("rl")) == 2 and len(waits) == 2

    def always_busy(url, **kw):
        raise urllib.error.HTTPError(url, 429, "Too Many Requests", {}, None)

    papers._get = always_busy
    try:
        papers.classics("rl")
    except RuntimeError as e:
        assert "busy" in str(e)
        return
    raise AssertionError("should give up with a clear error")


def test_only_arxiv_pdfs_are_downloaded() -> None:
    for url in ("file:///etc/passwd", "http://169.254.169.254/", ""):
        try:
            papers.ensure_pdf({"id": "x1", "pdf_url": url})
        except RuntimeError:
            continue
        raise AssertionError(f"downloaded {url}")


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("papers: all passed")
