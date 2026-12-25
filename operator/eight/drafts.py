"""A later draft of a document is saved as a new version of it, never as a second file beside it. A Word file's name says
that it is one: its draft and date marks taken off, it is the name of a file on the matter."""

from __future__ import annotations

import json
import re
from pathlib import Path

from eight.plumbing import CASE_FILES, LISTING

#: "Revision 4", "Rev. 2", "v3", "Second Revision", "Amended".
_REVISION = re.compile(r"(?i)\b(?:(?:revision|revised|rev\.?|version|v)\s*\d+|(?:first|second|third|fourth|fifth"
                       r"|\d+(?:st|nd|rd|th))\s+revision|revised|amended|updated)\b")  # fmt: skip
_DATE = re.compile(r"\b\d{1,2}[-./]\d{1,2}[-./]\d{2,4}\b")


def _word(name: str) -> bool:
    return name.lower().endswith(".docx")


def key(name: str) -> tuple[str, bool]:
    """A Word file's name as one document, and whether it carried a draft mark."""
    stem = Path(name).stem if _word(name) else name
    plain = _DATE.sub(" ", _REVISION.sub(" ", stem))
    return " ".join(re.findall(r"[a-z0-9]+", plain.lower())), bool(_REVISION.search(stem))


def revises(home: Path, name: str) -> tuple[str, str] | None:
    """(id, name) of the newest file on the matter that ``name`` is a later draft of. What is on it: the matter's list as
    last laid out, and the files fetched."""
    same, marked = key(name)
    if not (_word(name) and same and marked):
        return None
    held = {i: (called, "") for i, _, called in (p.name.partition(" ") for p in (home / CASE_FILES).glob("* *"))}
    try:
        listed = json.loads((home / LISTING).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        listed = []  # never listed for this request: what was fetched is all that is known
    for f in listed:
        called, ext = str(f.get("name") or ""), str(f.get("ext") or "").lstrip(".").lower()
        called = called if _word(called) or not ext else f"{called}.{ext}"
        if _word(called):
            held[str(f["id"])] = (held.get(str(f["id"]), (called,))[0], str(f.get("updated") or ""))
    drafts = [(at, called, i) for i, (called, at) in held.items() if _word(called) and key(called)[0] == same]
    return (max(drafts)[2], max(drafts)[1]) if drafts else None
