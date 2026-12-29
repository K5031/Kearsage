"""The calls to Claude, against a fake client: batching, parsing, the fallback retry."""

import json
from types import SimpleNamespace

import _setup  # noqa: F401

from app import ai


class FakeClient:
    """Answers messages.create from a function of the request; records every request."""

    def __init__(self, reply):
        self.reply, self.calls = reply, []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self.create))

    def create(self, **kw):
        self.calls.append(kw)
        stop, payload = self.reply(kw)
        return SimpleNamespace(stop_reason=stop, content=[SimpleNamespace(type="text", text=json.dumps(payload))])


def ids_in(request) -> list[str]:
    text = request["messages"][0]["content"]
    return [line[4:] for line in text.splitlines() if line.startswith("id: ")]


def feed(n: int) -> list[dict]:
    return [{"id": f"p{i}", "title": f"T{i}", "abstract": "a" * 2000} for i in range(n)]


def test_level_of() -> None:
    assert ai.level_of("god") == "god"
    assert ai.level_of("nonsense") == "medium" and ai.level_of(None) == "medium"


def test_plain_titles_batches_and_cleans() -> None:
    fake = FakeClient(lambda kw: ("end_turn", {"titles": [{"id": i, "plain": f" Plain {i}. "} for i in ids_in(kw)]}))
    ai.client = lambda: fake
    got = ai.plain_titles(feed(85), "noob")
    assert len(fake.calls) == 3 and len(got) == 85
    assert got["p0"] == "Plain p0"
    assert ai.TITLE_STYLE["noob"] in fake.calls[0]["messages"][0]["content"]


def test_plain_titles_skips_refusals_and_blanks() -> None:
    fake = FakeClient(lambda kw: ("refusal", {}) if "p0" in ids_in(kw) else ("end_turn", {"titles": []}))
    ai.client = lambda: fake
    assert ai.plain_titles(feed(41), "god") == {}
    fake = FakeClient(lambda kw: ("end_turn", {"titles": [{"id": "p0", "plain": "  "}]}))
    ai.client = lambda: fake
    assert ai.plain_titles(feed(1), "god") == {}


def test_score_asks_for_relevance_only_and_clamps_it() -> None:
    def reply(kw):
        return "end_turn", {"papers": [{"id": i, "relevance": 99, "why": "w", "tags": ["t"]} for i in ids_in(kw)]}

    fake = FakeClient(reply)
    ai.client = lambda: fake
    got = ai.score(feed(65))
    assert len(fake.calls) == 3 and len(got) == 65
    assert got["p0"] == {"relevance": 10, "why": "w", "tags": ["t"]}
    schema = fake.calls[0]["output_config"]["format"]["schema"]
    assert "importance" not in str(schema) and "importance" not in fake.calls[0]["messages"][0]["content"]


def test_a_failed_batch_keeps_the_batches_already_paid_for() -> None:
    def reply(kw):
        if "p0" in ids_in(kw):
            raise RuntimeError("overloaded")
        return "end_turn", {"titles": [{"id": i, "plain": "x"} for i in ids_in(kw)]}

    ai.client = lambda: FakeClient(reply)
    assert len(ai.plain_titles(feed(80), "noob")) == 40

    def all_fail(kw):
        raise RuntimeError("overloaded")

    ai.client = lambda: FakeClient(all_fail)
    try:
        ai.plain_titles(feed(80), "noob")
    except RuntimeError:
        return
    raise AssertionError("when every batch fails, the error must surface")


def test_every_call_asks_for_the_refusal_fallback() -> None:
    fake = FakeClient(lambda kw: ("end_turn", {"titles": []}))
    ai.client = lambda: fake
    ai.plain_titles(feed(1), "noob")
    assert fake.calls[0]["fallbacks"] == "default"


class StreamClient:
    """Records the requests of messages.stream and streams nothing."""

    def __init__(self):
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(stream=self.stream))

    def stream(self, **kw):
        self.calls.append(kw)

        class S:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def __iter__(self):
                return iter(())

            def get_final_message(self):
                return SimpleNamespace(stop_reason="end_turn")

        return S()


def test_gist_levels_and_chat_share_the_cached_paper() -> None:
    from app import store

    store.PDFS.joinpath("c1.pdf").write_bytes(b"%PDF-1.4 tiny")
    fake = StreamClient()
    ai.client = lambda: fake
    paper = {"id": "c1", "title": "C"}
    list(ai.gist(paper, "noob"))
    list(ai.gist(paper, "god"))
    list(ai.chat(paper, [], "What is it?", "medium"))
    prefixes = [(c["system"], c["messages"][0]["content"][0]) for c in fake.calls]
    assert prefixes[0] == prefixes[1] == prefixes[2]
    assert prefixes[0][1]["cache_control"]["ttl"] == "1h"
    assert all(c["fallbacks"] == "default" for c in fake.calls)


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ai: all passed")
