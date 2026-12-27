"""The calls to Claude, against a fake client: batching, parsing, the fallback retry."""

import json
from types import SimpleNamespace

import _setup  # noqa: F401
import anthropic
import httpx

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


def test_score_clamps_to_one_to_ten() -> None:
    row = {"id": "p0", "relevance": 0, "importance": 99, "why": "w", "tags": ["t"]}
    ai.client = lambda: FakeClient(lambda kw: ("end_turn", {"papers": [row]}))
    assert ai.score(feed(1))["p0"] == {"relevance": 1, "importance": 10, "why": "w", "tags": ["t"]}


def test_call_retries_without_fallback_when_rejected() -> None:
    seen = []

    def fn(**kw):
        seen.append(kw)
        if "fallbacks" in kw:
            response = httpx.Response(400, request=httpx.Request("POST", "https://api.anthropic.com"))
            raise anthropic.BadRequestError("fallbacks is not supported", response=response, body=None)
        return "ok"

    assert ai._call(fn, model="m") == "ok"
    assert "fallbacks" in seen[0] and seen[1] == {"model": "m"}


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("ai: all passed")
