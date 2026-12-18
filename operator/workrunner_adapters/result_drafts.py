"""A later draft filed as a new file: refused by result_check.resolve, so a revision is a new version of the newest
draft and the matter's folder keeps one copy of each document, its earlier drafts in the file's own history."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from workrunner_adapters.row_tools import CASE_FILES


def word(name: str) -> bool:
    return name.lower().endswith(".docx")


#: A name's mark that it is a later draft of another file: "Revision 4", "Rev. 2", "v3", "Second Revision".
_REVISION_MARK = re.compile(r"(?i)\b(?:(?:revision|revised|rev\.?|version|v)\s*\d+|(?:first|second|third|fourth|fifth"
                            r"|\d+(?:st|nd|rd|th))\s+revision|revised|amended|updated)\b")  # fmt: skip
_DATE_MARK = re.compile(r"\b\d{1,2}[-./]\d{1,2}[-./]\d{2,4}\b")


def draft_key(name: str) -> tuple[str, bool]:
    """A Word file's name as one document: lower-case words with its draft and date marks taken off, and whether it
    carried a draft mark."""
    stem = Path(name).stem if word(name) else name
    marked = bool(_REVISION_MARK.search(stem))
    plain = _DATE_MARK.sub(" ", _REVISION_MARK.sub(" ", stem))
    return " ".join(re.findall(r"[a-z0-9]+", plain.lower())), marked


def matter_word_files(home: Path, live: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Every Word file on the matter the workspace knows of, {file_id, name}: the live copies, and the matter's
    listing as ``row_tools list`` saved it."""
    out = {str(x["file_id"]): {"file_id": str(x["file_id"]), "name": str(x["name"]), "updated": ""} for x in live}
    try:
        listed = json.loads((home / CASE_FILES / "listing.json").read_text("utf-8"))
    except (OSError, ValueError):
        listed = []
    for e in listed if isinstance(listed, list) else []:
        if not isinstance(e, dict) or not e.get("id"):
            continue
        name, ext = str(e.get("name") or ""), str(e.get("ext") or "").lstrip(".").lower()
        name = name if word(name) else (f"{name}.{ext}" if ext else name)
        if word(name):
            out.setdefault(str(e["id"]), {"file_id": str(e["id"]), "name": name, "updated": ""})
            out[str(e["id"])]["updated"] = str(e.get("updated") or "")
    return [x for x in out.values() if word(x["name"])]


def filed_as_new(name: str, home: Path, live: list[dict[str, Any]]) -> dict[str, Any] | None:
    """A new Word file that is a later draft of one already on the matter (its name marked as a revision of that
    file's, or the very name of one): refused, naming the file it revises, so the matter keeps one copy of each
    document and the firm's file history holds the earlier drafts (Captain's client, 2026-12-18: each revision works
    off the last draft and only the newest is kept)."""
    if not word(name):
        return None
    key, marked = draft_key(name)
    same = [x for x in matter_word_files(home, live) if draft_key(x["name"])[0] == key]
    if not key or not same or not (marked or any(x["name"].lower() == name.lower() for x in same)):
        return None
    base = max(same, key=lambda x: (x["updated"], x["name"]))  # the newest draft is the one this revises
    return {"code": "revision_filed_as_new", "file": name, "reference": base["name"],
            "say": f'This is a later draft of "{base["name"]}" on the matter. File it as a new version of that file: '
                   f'"form": "revision" with "file_id": "{base["file_id"]}" (row_tools fetch it first), named as that '
                   "file is, so the folder keeps one copy and its history the earlier drafts."}  # fmt: skip
