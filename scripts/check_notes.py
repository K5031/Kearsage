"""Agent Notes keep the format .agents/notes/README.md gives them: one note per feature,
each decision with its status and the sections that status needs; relative links in the
Markdown resolve, anchors included; every note path named in code exists. Python's
standard library only, so it runs in a project of any language. Exits 1 on a problem."""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
NOTES = ROOT / ".agents" / "notes"
SECTIONS = {
    "proposed": ("Problem", "Proposal", "Alternatives considered", "Acceptance criteria",
                 "Risks"),
    "implemented": ("Problem", "Decision", "Alternatives considered", "Consequences"),
    "rejected": ("Problem", "Alternatives considered"),
}
NOT_IN_IMPLEMENTED = {"Proposal", "Acceptance criteria", "Risks", "Plan",
                      "Implementation plan"}
LINK = re.compile(r"\[[^\]]*\]\(([^)\s]+)\)")
NOTE_PATH = re.compile(r"\.agents/notes/([\w/-]+\.md)(?:#([\w-]+))?")
FENCE = re.compile(r"```.*?```", re.DOTALL)


def files() -> list[Path]:
    """The files git knows, tracked or not ignored; every file outside .git without git."""
    try:
        out = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard"],
                             cwd=ROOT, capture_output=True, text=True, check=True).stdout
        return [ROOT / line for line in out.splitlines() if (ROOT / line).is_file()]
    except (OSError, subprocess.CalledProcessError):
        return [p for p in ROOT.rglob("*") if p.is_file() and ".git" not in p.parts]


def decisions(text: str) -> list[tuple[str, list[str]]]:
    found: list[tuple[str, list[str]]] = []
    for line in FENCE.sub("", text).splitlines():
        if line.startswith("## "):
            found.append((line[3:].strip(), []))
        elif found:
            found[-1][1].append(line)
    return found


def anchors(document: Path) -> set[str]:
    """The anchors GitHub gives the document's headings: lower case, punctuation out,
    spaces as hyphens, a repeated one numbered."""
    found: set[str] = set()
    for line in FENCE.sub("", document.read_text()).splitlines():
        if heading := re.match(r"#{1,6} +(.+?) *#*$", line):
            slug = re.sub(r"[^\w\- ]", "", heading.group(1).lower()).replace(" ", "-")
            name, n = slug, 0
            while name in found:
                n += 1
                name = f"{slug}-{n}"
            found.add(name)
    return found


def check_notes() -> list[str]:
    problems = []
    for note in sorted(NOTES.glob("*.md")):
        if note.name == "README.md":
            continue
        where = note.relative_to(ROOT)
        if not re.fullmatch(r"[a-z0-9-]+\.md", note.name):
            problems.append(f"{where}: name is not lower-case-with-hyphens.md")
        text = note.read_text()
        if not re.match(r"# [^#\s]", text):
            problems.append(f"{where}: no '# Title' first")
        if not decisions(text):
            problems.append(f"{where}: no '## ' decision")
        for title, lines in decisions(text):
            first = next((line for line in lines if line.strip()), "")
            status = re.fullmatch(r"Status: (\w+) — (.+)", first)
            if not status or status.group(1) not in SECTIONS:
                problems.append(f"{where}#{title}: no 'Status: <status> — <reason>' first")
                continue
            kind = status.group(1)
            found = [line[4:].strip() for line in lines if line.startswith("### ")]
            if [h for h in found if h in SECTIONS[kind]] != list(SECTIONS[kind]):
                problems.append(f"{where}#{title}: a {kind} decision needs, in order: "
                                + ", ".join(SECTIONS[kind]))
            if kind == "implemented" and set(found) & NOT_IN_IMPLEMENTED:
                problems.append(f"{where}#{title}: an implemented decision has no "
                                + ", ".join(sorted(set(found) & NOT_IN_IMPLEMENTED)))
    return problems


def check_links(all_files: list[Path]) -> list[str]:
    problems = []
    for document in sorted(p for p in all_files if p.suffix == ".md"):
        text = re.sub(r"`[^`\n]*`", "", FENCE.sub("", document.read_text()))
        for target in LINK.findall(text):
            path, _, anchor = target.partition("#")
            if re.match(r"[a-z]+:", path):
                continue
            linked = document.parent / path if path else document
            if not linked.exists() or (anchor and linked.suffix == ".md"
                                       and anchor not in anchors(linked)):
                problems.append(f"{document.relative_to(ROOT)}: broken link {target}")
    return problems


def check_note_paths(all_files: list[Path]) -> list[str]:
    problems = []
    for file in sorted(p for p in all_files if p.suffix != ".md"):
        try:
            text = file.read_text()
        except (UnicodeDecodeError, OSError):
            continue
        for match in NOTE_PATH.finditer(text):
            note = NOTES / match.group(1)
            if not note.exists() or (match.group(2) and match.group(2) not in anchors(note)):
                problems.append(f"{file.relative_to(ROOT)}: no note {match.group(0)}")
    return problems


def main() -> int:
    all_files = files()
    problems = check_notes() + check_links(all_files) + check_note_paths(all_files)
    print("\n".join(problems) or "Notes and links: all good")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
