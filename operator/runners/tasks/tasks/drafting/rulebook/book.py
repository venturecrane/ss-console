"""The optional ``phrase_book`` section of ``drafting-firm.yaml``, checked when
the firm's settings load::

    phrase_book: {path: <a JSON file pinned in inputs>, stages: [revise | first_draft, ...]}"""

from __future__ import annotations

from typing import Any

MODES: tuple[str, ...] = ("first_draft", "revise")

KEY = "phrase_book"
KEYS = ("path", "stages")


def validate(body: object) -> list[str]:
    """The section's closed shape: ``{path, stages: [one or more of MODES, no repeats]}``."""
    if not isinstance(body, dict) or set(body) != set(KEYS):
        return [f"{KEY}: expected exactly {{path, stages: [one or more of {list(MODES)}]}}"]
    out = []
    if not isinstance(body["path"], str) or not body["path"].strip():
        out.append(f"{KEY}.path: expected a path in inputs")
    stages = body["stages"]
    if not isinstance(stages, list) or not stages or not all(isinstance(s, str) for s in stages):
        return [*out, f"{KEY}.stages: expected a list of one or more of {list(MODES)}"]
    out += [f"{KEY}.stages: {s!r} is not one of {list(MODES)}" for s in stages if s not in MODES]
    if len(set(stages)) != len(stages):
        out.append(f"{KEY}.stages: a stage is named twice")
    return out


def referenced_paths(data: dict[str, Any]) -> list[tuple[str, str]]:
    """(where, path) of the book's file, for the inputs pin check."""
    body = data.get(KEY)
    return [(f"{KEY}.path", body["path"])] if isinstance(body, dict) and isinstance(body.get("path"), str) else []
