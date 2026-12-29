"""The HTTP API, with Claude and the paper sources faked."""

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
    api.post("/api/config", json={"s2_key": "s2-secret"})
    cfg = api.get("/api/config").json()
    assert "s2_key" not in cfg and cfg["has_s2_key"]
    api.post("/api/config", json={"s2_key": ""})  # blank keeps it too
    assert store.get_config()["s2_key"] == "s2-secret"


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


NEW = {"mode": "new", "days": 7}
CLASSICS = {"mode": "classics", "topic": "rl", "year_from": 2015, "year_to": 2020}


def test_new_search_keeps_earlier_relevance_and_titles() -> None:
    store.save_config({"level": "medium", "plain_titles": True, "interests": ["llms"]})
    old = {"id": "old", "relevance": 6, "why": "w", "tags": [], "judged_for": ["llms"], "plain": {"medium": "kept"}}
    store.save_feed({"papers": [old]})
    papers.hf_daily = lambda days, on_progress=None: [
        {"id": "old", "title": "O", "upvotes": 9},
        {"id": "new", "title": "N", "upvotes": 4},
    ]
    scored, simplified = [], []
    ai.score = lambda todo, on_progress=None: scored.extend(p["id"] for p in todo) or {"new": {"relevance": 3}}
    ai.plain_titles = lambda need, level, on_progress=None: simplified.extend(p["id"] for p in need) or {"new": "n"}
    server._run_discover(NEW)
    assert scored == ["new"] and simplified == ["new"]
    got = {p["id"]: p for p in store.get_feed()["papers"]}
    assert got["old"]["relevance"] == 6 and got["old"]["plain"] == {"medium": "kept"} and got["old"]["upvotes"] == 9
    assert got["new"]["relevance"] == 3 and got["new"]["plain"] == {"medium": "n"}


def test_relevance_is_judged_again_when_interests_change() -> None:
    store.save_config({"interests": ["robots"], "plain_titles": False})
    store.save_feed({"papers": [{"id": "r", "relevance": 9, "why": "w", "tags": [], "judged_for": ["llms"]}]})
    papers.hf_daily = lambda days, on_progress=None: [{"id": "r", "title": "R", "upvotes": 1}]
    scored = []
    ai.score = lambda todo, on_progress=None: scored.extend(p["id"] for p in todo) or {"r": {"relevance": 2}}
    server._run_discover(NEW)
    got = store.get_feed()["papers"][0]
    assert scored == ["r"] and got["relevance"] == 2 and got["judged_for"] == ["robots"]
    store.save_config({"interests": ["large language models"], "plain_titles": True})


def test_no_interests_means_no_paid_scoring() -> None:
    store.save_config({"interests": [], "plain_titles": False})
    store.save_feed({"papers": []})
    papers.hf_daily = lambda days, on_progress=None: [{"id": "q", "title": "Q", "upvotes": 1}]

    def boom(*a, **k):
        raise AssertionError("nothing to judge relevance against")

    ai.score = boom
    server._run_discover(NEW)
    assert store.get_feed()["papers"][0]["id"] == "q" and any("interests" in x for x in server._job["log"])
    store.save_config({"interests": ["large language models"], "plain_titles": True})


def test_bad_numbers_are_a_400() -> None:
    assert api.post("/api/discover", json={"mode": "new", "days": "lots"}).status_code == 400
    assert api.post("/api/discover", json={**CLASSICS, "year_from": "soon"}).status_code == 400


def test_new_search_without_a_key_still_lists_papers() -> None:
    store.save_feed({"papers": []})
    papers.hf_daily = lambda days, on_progress=None: [{"id": "z", "title": "Z", "upvotes": 80}]

    def no_key(*a, **k):
        raise ai.NoKey("No key")

    ai.score = ai.plain_titles = no_key
    server._run_discover(NEW)
    assert store.get_feed()["papers"][0]["upvotes"] == 80 and server._job["error"] is None


def test_new_search_skips_titles_when_switched_off() -> None:
    store.save_feed({"papers": []})
    store.save_config({"plain_titles": False})
    papers.hf_daily = lambda days, on_progress=None: [{"id": "x", "title": "X", "relevance": 5}]
    ai.score = lambda todo, on_progress=None: {}

    def boom(*a, **k):
        raise AssertionError("titles are switched off")

    ai.plain_titles = boom
    server._run_discover(NEW)
    assert not any("simplify" in line for line in server._job["log"]), server._job["log"]
    store.save_config({"plain_titles": True})


def test_a_failed_search_keeps_the_list() -> None:
    kept, classic = [{"id": "k", "title": "K", "upvotes": 8}], [{"id": "c", "title": "C", "citations": 5}]
    store.save_feed({"papers": kept})
    store.save_feed({"papers": classic}, "classics")

    def down(*a, **k):
        raise RuntimeError("Hugging Face didn't answer")

    papers.hf_daily = papers.classics = down
    server._run_discover(NEW)
    assert store.get_feed()["papers"] == kept and "answer" in server._job["error"]
    server._run_discover(CLASSICS)
    assert store.get_feed("classics")["papers"] == classic


def test_classics_never_ask_claude_for_scores_and_are_kept_apart() -> None:
    store.save_feed({"papers": [{"id": "n1", "title": "N"}]})
    store.save_config({"level": "noob", "plain_titles": True, "s2_key": "k2"})
    asked = {}

    def classics(topic, year_from=None, year_to=None, api_key="", on_progress=None):
        asked.update(topic=topic, years=(year_from, year_to), key=api_key)
        return [{"id": "1706.03762", "title": "Attention", "citations": 100000, "openable": True}]

    papers.classics = classics

    def boom(*a, **k):
        raise AssertionError("classics are ranked by citations, not Claude")

    ai.score = boom
    ai.plain_titles = lambda need, level, on_progress=None: {"1706.03762": "plain"}
    server._run_discover(CLASSICS)
    assert asked == {"topic": "rl", "years": (2015, 2020), "key": "k2"}
    got = api.get("/api/feed?mode=classics").json()
    assert got["papers"][0]["plain"] == {"noob": "plain"} and got["query"]["topic"] == "rl"
    assert [p["id"] for p in api.get("/api/feed").json()["papers"]] == ["n1"]


def test_plain_titles_for_classics_go_to_the_classics_list() -> None:
    store.save_feed({"papers": [{"id": "c9", "title": "C"}]}, "classics")
    ai.plain_titles = lambda need, level, on_progress=None: {p["id"]: "simple" for p in need}
    res = api.post("/api/plain-titles", json={"level": "god", "mode": "classics"}).json()
    assert res["titles"] == {"c9": "simple"}
    assert store.get_feed("classics")["papers"][0]["plain"] == {"god": "simple"}


def test_titles_written_during_a_search_are_not_lost() -> None:
    store.save_feed({"papers": [{"id": "s", "title": "S", "relevance": 1}]})
    store.save_config({"level": "medium"})
    papers.hf_daily = lambda days, on_progress=None: [{"id": "s", "title": "S"}]
    ai.score = lambda todo, on_progress=None: {}

    def meanwhile(need, level, on_progress=None):  # the title endpoint saves while Search runs
        store.save_feed({"papers": [{"id": "s", "title": "S", "relevance": 1, "plain": {"god": "g"}}]})
        return {"s": "m"}

    ai.plain_titles = meanwhile
    server._run_discover(NEW)
    assert store.get_feed()["papers"][0]["plain"] == {"god": "g", "medium": "m"}


def test_search_is_marked_running_before_it_starts() -> None:
    server._job.update(running=False)
    real = server.threading.Thread
    server.threading.Thread = lambda **kw: type("T", (), {"start": lambda self: None})()
    assert api.post("/api/discover", json=NEW).json() == {"started": True}
    assert api.post("/api/discover", json=CLASSICS).json() == {"started": False}
    server.threading.Thread = real
    server._job.update(running=False)


def test_classics_need_a_topic() -> None:
    assert api.post("/api/discover", json={"mode": "classics", "topic": " "}).status_code == 400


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
