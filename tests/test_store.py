"""Settings, gists per level, and removing a paper."""

import json
import os
import stat

import _setup  # noqa: F401

from app import store


def test_config_defaults_and_private_file() -> None:
    assert store.get_config()["level"] == "medium"
    store.save_config({"api_key": "sk-test", "level": "god", "not_a_setting": 1})
    cfg = store.get_config()
    assert cfg["api_key"] == "sk-test" and cfg["level"] == "god"
    assert "not_a_setting" not in json.loads((store.DATA / "config.json").read_text())
    store.save_config({"s2_key": "s2"})
    assert store.get_config()["s2_key"] == "s2" and "categories" not in store.DEFAULT_CONFIG
    assert stat.S_IMODE(os.stat(store.DATA / "config.json").st_mode) == 0o600


def test_gists_are_kept_per_level() -> None:
    store.save_gist("2401.00001", "noob", "easy")
    store.save_gist("2401.00001", "god", "hard")
    assert store.get_gist("2401.00001", "noob") == "easy"
    assert store.get_gist("2401.00001", "medium") is None
    assert store.gist_levels("2401.00001") == ["god", "noob"]


def test_remove_paper_deletes_its_files() -> None:
    pid = "cs/0101001"
    store.upsert_paper({"id": pid, "title": "T"})
    store.save_gist(pid, "medium", "x")
    store.save_chat(pid, [{"role": "user", "content": "hi"}])
    (store.PDFS / f"{store.safe_id(pid)}.pdf").write_bytes(b"%PDF")
    store.remove_paper(pid)
    assert pid not in store.library()
    assert store.gist_levels(pid) == [] and store.get_chat(pid) == []
    assert not (store.PDFS / f"{store.safe_id(pid)}.pdf").exists()


if __name__ == "__main__":
    for name, fn in list(globals().items()):
        if name.startswith("test_"):
            fn()
    print("store: all passed")
