"""arXiv IDs and feed parsing, merging discovery results, citation lookups. No network."""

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
    assert p["authors"] == ["Ada Lovelace"] and p["categories"] == ["cs.LG"]
    assert p["pdf_url"] == "https://arxiv.org/pdf/2401.12345"


def test_discover_merges_topics_and_drops_old_papers() -> None:
    new = papers._parse_atom(ATOM_FEED)[0]
    old = dict(new, id="1001.00001", published="2010-01-01", abstract="nothing")
    papers._arxiv_api = lambda params: [dict(new), dict(old)]
    found, failed = papers.discover(["topic a", "topic b"], ["cs.LG"], days=7)
    assert [p["id"] for p in found] == ["2401.12345"] and failed == []
    assert found[0]["matched"] == ["topic a", "topic b"]
    assert found[0]["has_code"] is True


def test_discover_reports_topics_arxiv_failed_on() -> None:
    def flaky(params):
        if "broken" in params["search_query"]:
            raise OSError("503")
        return []

    papers._arxiv_api = flaky
    assert papers.discover(["fine", "broken"], [], days=7) == ([], ["broken"])


def test_only_arxiv_pdfs_are_downloaded() -> None:
    for url in ("file:///etc/passwd", "http://169.254.169.254/", ""):
        try:
            papers.ensure_pdf({"id": "x1", "pdf_url": url})
        except RuntimeError:
            continue
        raise AssertionError(f"downloaded {url}")


def test_semantic_scholar_skips_unknown_papers() -> None:
    reply = [{"citationCount": 5, "influentialCitationCount": 1, "venue": "NeurIPS"}, None]
    papers._get = lambda *a, **k: json.dumps(reply).encode()
    got = papers.semantic_scholar(["2401.1", "2401.2"])
    assert got == {"2401.1": {"citations": 5, "influential": 1, "venue": "NeurIPS"}}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("papers: all passed")
