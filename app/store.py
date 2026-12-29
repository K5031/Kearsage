"""Tiny JSON-file storage. Everything lives in ./data next to the app."""

import json
import os
import tempfile
import threading
from pathlib import Path

DATA = Path(os.environ.get("KEARSAGE_DATA", Path(__file__).resolve().parent.parent / "data"))
PDFS = DATA / "pdfs"
GISTS = DATA / "gists"
CHATS = DATA / "chats"
for d in (DATA, PDFS, GISTS, CHATS):
    d.mkdir(parents=True, exist_ok=True)

_lock = threading.Lock()

DEFAULT_CONFIG = {
    "api_key": "",
    "interests": ["large language models", "reinforcement learning"],
    "s2_key": "",
    "level": "medium",  # noob | apprentice | medium | tuff | god
    "plain_titles": True,
}


def _read(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, json.JSONDecodeError):
        return default


def _write(path: Path, obj, private=False):
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=path.name, suffix=".tmp")
    with os.fdopen(fd, "w") as f:
        json.dump(obj, f, indent=2)
    if private:
        os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def safe_id(pid: str) -> str:
    return "".join(c if c.isalnum() or c in "-._" else "_" for c in pid)


# ---- config
def get_config():
    cfg = dict(DEFAULT_CONFIG)
    cfg.update(_read(DATA / "config.json", {}))
    return cfg


def save_config(update: dict):
    with _lock:
        cfg = get_config()
        for k in DEFAULT_CONFIG:
            if k in update:
                cfg[k] = update[k]
        _write(DATA / "config.json", cfg, private=True)
        return cfg


# ---- library (papers you've opened)
def library():
    return _read(DATA / "library.json", {})


def upsert_paper(p: dict):
    with _lock:
        lib = library()
        old = lib.get(p["id"], {})
        old.update(p)
        lib[p["id"]] = old
        _write(DATA / "library.json", lib)
        return old


def remove_paper(pid: str):
    with _lock:
        lib = library()
        lib.pop(pid, None)
        _write(DATA / "library.json", lib)
    for f in [*GISTS.glob(f"{safe_id(pid)}.*.md"), CHATS / f"{safe_id(pid)}.json", PDFS / f"{safe_id(pid)}.pdf"]:
        f.unlink(missing_ok=True)


# ---- gist + chat
def get_gist(pid, level):
    f = GISTS / f"{safe_id(pid)}.{level}.md"
    return f.read_text() if f.exists() else None


def gist_levels(pid):
    return sorted(f.name.split(".")[-2] for f in GISTS.glob(f"{safe_id(pid)}.*.md"))


def save_gist(pid, level, text):
    (GISTS / f"{safe_id(pid)}.{level}.md").write_text(text)


def get_chat(pid):
    return _read(CHATS / f"{safe_id(pid)}.json", [])


def save_chat(pid, msgs):
    _write(CHATS / f"{safe_id(pid)}.json", msgs)


def append_chat(pid, msgs):
    with _lock:
        save_chat(pid, get_chat(pid) + msgs)


# ---- the Discover lists: "new" (feed.json) and "classics" (classics.json)
FEED_FILES = {"new": "feed.json", "classics": "classics.json"}


def get_feed(mode: str = "new"):
    return _read(DATA / FEED_FILES[mode], {"papers": [], "updated": None})


# Search and title rewriting both rewrite the feed: hold this from reading it to saving it.
feed_lock = threading.Lock()


def save_feed(feed, mode: str = "new"):
    _write(DATA / FEED_FILES[mode], feed)
