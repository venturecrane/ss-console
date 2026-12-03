"""``paper_profiles``: OPTIONAL in ``drafting-firm.yaml``, the firm's style
profile per kind of propounded set, learned from its finished papers
(``paper/learn.py``) and read by the paper writer of a set's revision
(``revise/propounded_paper.py``)::

    paper_profiles:
      special_interrogatories: {path: profiles/special_interrogatories.json}

Each path is pinned in ``inputs`` like every other file the config names
(``firm.referenced_paths``), so a profile nobody reviewed is never read.
Absent, or a kind it does not name, means no profile: the writer holds the
revision to the set's own layout alone. A revision whose every edited
kind of set has a profile pinned is written by the paper writer (``for_sets``);
any other revision gets the seat's ``paper_revise`` switch, as before.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import set_items

KEY = "paper_profiles"


def validate(body: Any) -> list[str]:
    if not isinstance(body, dict):
        return [f"{KEY}: expected a map of set type to {{path}}"]
    out: list[str] = []
    for kind, entry in body.items():
        where = f"{KEY}.{kind}"
        if kind not in set_items.WORDS:
            out.append(f"{where}: unknown set type (expected one of {list(set_items.WORDS)})")
        elif not isinstance(entry, dict) or set(entry) != {"path"}:
            out.append(f"{where}: expected exactly {{path}}")
        elif not isinstance(entry["path"], str) or not entry["path"].strip():
            out.append(f"{where}.path: expected a path in inputs")
    return out


def referenced_paths(data: dict[str, Any]) -> list[tuple[str, str]]:
    return [(f"{KEY}.{k}", e["path"]) for k, e in (data.get(KEY) or {}).items()]


def for_sets(data: dict[str, Any], kinds: list[str]) -> bool:
    """Whether a revision of filed sets of these ``kinds`` (the broker's
    hints) is written by the paper writer for its profiles: only when every
    set's kind has a profile pinned. A kind with none, or a set whose kind
    is not yet known, keeps the whole revision on the seat's switch, as
    before (``revise/propounded_run._paper``): no set is written to a
    profile the firm did not pin."""
    pinned = data.get(KEY) or {}
    return bool(kinds) and all(k in pinned and k in set_items.WORDS for k in kinds)


def path_for(root: Path, data: dict[str, Any], set_type: str) -> Path | None:
    """The pinned profile file for ``set_type``; None when the firm names none."""
    entry = (data.get(KEY) or {}).get(set_type)
    return root / entry["path"] if entry else None


__all__ = ["KEY", "for_sets", "path_for", "referenced_paths", "validate"]
