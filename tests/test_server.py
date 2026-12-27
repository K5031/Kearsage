"""The HTTP API, with Claude and arXiv faked."""

import _setup  # noqa: F401
from fastapi.testclient import TestClient

from app import ai, papers, server, store

api = TestClient(server.app)


def test_config_never_returns_the_key() -> None:
    api.post("/api/config", json={"api_key": "sk-secret-abcd"})
    cfg = api.get("/api/config").json()
    assert "api_key" not in cfg and cfg["has_key"] and cfg["key_hint"] == "…abcd"
    api.post("/api/config", json={"api_key": ""})  # a blank field keeps the key
    assert store.get_config()["api_key"] == "sk-secret-abcd"
    assert [lv["id"] for lv in cfg["levels"]] == ai.LEVEL_ORDER


def test_plain_titles_only_asks_for_missing_ones() -> None:
    store.save_feed({"papers": [{"id": "a", "title": "A", "plain": {"noob": "done"}}, {"id": "b", "title": "B"}]})
    asked = []

    def fake(need, level, on_progress=None):
        asked.extend(p["id"] for p in need)
        return {p["id"]: f"simple {p['id']}" for p in need}

    ai.plain_titles = fake
    res = api.post("/api/plain-titles", json={"level": "noob"}).json()
    assert asked == ["b"] and res == {"level": "noob", "titles": {"a": "done", "b": "simple b"}}
    assert store.get_feed()["papers"][1]["plain"] == {"noob": "simple b"}


def test_plain_titles_without_a_key_is_401() -> None:
    store.save_feed({"papers": [{"id": "c", "title": "C"}]})

    def no_key(*a, **k):
        raise ai.NoKey("No Anthropic API key yet.")

    ai.plain_titles = no_key
    assert api.post("/api/plain-titles", json={"level": "god"}).status_code == 401


def test_discover_keeps_earlier_scores_and_titles() -> None:
    store.save_feed(
        {
            "papers": [
                {"id": "old", "importance": 7, "relevance": 6, "why": "w", "tags": [], "plain": {"medium": "kept"}}
            ]
        }
    )
    store.save_config({"level": "medium"})
    papers.discover = lambda *a, **k: [{"id": "old", "title": "O"}, {"id": "new", "title": "N"}]
    papers.semantic_scholar = lambda ids: {}
    scored, simplified = [], []
    ai.score = lambda todo, on_progress=None: scored.extend(p["id"] for p in todo) or {"new": {"importance": 3}}
    ai.plain_titles = lambda need, level, on_progress=None: simplified.extend(p["id"] for p in need) or {"new": "n"}
    server._run_discover(7)
    assert scored == ["new"] and simplified == ["new"]
    got = {p["id"]: p for p in store.get_feed()["papers"]}
    assert got["old"]["importance"] == 7 and got["old"]["plain"] == {"medium": "kept"}
    assert got["new"]["importance"] == 3 and got["new"]["plain"] == {"medium": "n"}


def test_discover_skips_titles_when_switched_off() -> None:
    store.save_feed({"papers": []})
    store.save_config({"plain_titles": False})
    papers.discover = lambda *a, **k: [{"id": "x", "title": "X", "importance": 5}]
    papers.semantic_scholar = lambda ids: {}

    def boom(*a, **k):
        raise AssertionError("titles are switched off")

    ai.plain_titles = boom
    server._run_discover(7)
    assert not any("simplify" in line for line in server._job["log"]), server._job["log"]
    store.save_config({"plain_titles": True})


def test_cached_gist_streams_without_calling_claude() -> None:
    store.upsert_paper({"id": "g1", "title": "G"})
    store.save_gist("g1", "tuff", "## Verdict")

    def boom(*a, **k):
        raise AssertionError("should not call Claude")

    ai.gist = boom
    body = api.get("/api/gist/g1?level=tuff").text
    assert '"## Verdict"' in body and '"cached": true' in body


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("server: all passed")
