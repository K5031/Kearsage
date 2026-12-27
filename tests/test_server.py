"""The HTTP API, with Claude and arXiv faked."""

import _setup  # noqa: F401
from fastapi.testclient import TestClient

from app import ai, papers, server, store

api = TestClient(server.app, base_url="http://127.0.0.1:8765")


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
    papers.discover = lambda *a, **k: ([{"id": "old", "title": "O"}, {"id": "new", "title": "N"}], [])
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
    papers.discover = lambda *a, **k: ([{"id": "x", "title": "X", "importance": 5}], [])
    papers.semantic_scholar = lambda ids: {}

    def boom(*a, **k):
        raise AssertionError("titles are switched off")

    ai.plain_titles = boom
    server._run_discover(7)
    assert not any("simplify" in line for line in server._job["log"]), server._job["log"]
    store.save_config({"plain_titles": True})


def test_search_that_arxiv_fails_keeps_the_feed() -> None:
    kept = [{"id": "k", "title": "K", "importance": 8, "matched": ["llms"]}]
    store.save_feed({"papers": kept})
    papers.discover = lambda *a, **k: ([], ["llms"])
    server._run_discover(7)
    assert store.get_feed()["papers"] == kept and "arXiv" in server._job["error"]


def test_papers_of_a_failed_topic_stay_with_their_scores() -> None:
    store.save_feed(
        {
            "papers": [
                {"id": "a", "title": "A", "importance": 8, "matched": ["rl"]},
                {"id": "b", "title": "B", "importance": 2, "matched": ["llms"]},
            ]
        }
    )
    papers.discover = lambda *a, **k: ([{"id": "c", "title": "C", "importance": 5, "matched": ["llms"]}], ["rl"])
    papers.semantic_scholar = lambda ids: {}
    ai.plain_titles = lambda need, level, on_progress=None: {}
    server._run_discover(7)
    got = {p["id"]: p for p in store.get_feed()["papers"]}
    assert set(got) == {"a", "c"} and got["a"]["importance"] == 8


def test_titles_written_during_a_search_are_not_lost() -> None:
    store.save_feed({"papers": [{"id": "s", "title": "S", "importance": 1}]})
    store.save_config({"level": "medium"})
    papers.discover = lambda *a, **k: ([{"id": "s", "title": "S"}], [])
    papers.semantic_scholar = lambda ids: {}

    def meanwhile(need, level, on_progress=None):  # the title endpoint saves while Search runs
        store.save_feed({"papers": [{"id": "s", "title": "S", "importance": 1, "plain": {"god": "g"}}]})
        return {"s": "m"}

    ai.plain_titles = meanwhile
    server._run_discover(7)
    assert store.get_feed()["papers"][0]["plain"] == {"god": "g", "medium": "m"}


def test_search_is_marked_running_before_it_starts() -> None:
    server._job.update(running=False)
    server.threading.Thread = lambda **kw: type("T", (), {"start": lambda self: None})()
    assert api.post("/api/discover", json={"days": 7}).json() == {"started": True}
    assert api.post("/api/discover", json={"days": 7}).json() == {"started": False}
    server._job.update(running=False)


def test_other_sites_cannot_use_the_api() -> None:
    assert api.get("/api/config", headers={"origin": "https://evil.example"}).status_code == 403
    assert api.get("/api/config", headers={"host": "evil.example:8765"}).status_code == 403
    assert api.get("/api/config", headers={"origin": "http://127.0.0.1:8765"}).status_code == 200


def test_key_from_the_environment_counts() -> None:
    import os

    store.save_config({"api_key": ""})
    os.environ.pop("ANTHROPIC_API_KEY", None)
    os.environ["ANTHROPIC_AUTH_TOKEN"] = "tok"
    cfg = api.get("/api/config").json()
    assert cfg["has_key"] and cfg["key_hint"] == "from environment"
    del os.environ["ANTHROPIC_AUTH_TOKEN"]
    assert not api.get("/api/config").json()["has_key"]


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
