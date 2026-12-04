"""``paper_profiles``: OPTIONAL in ``drafting-firm.yaml``, the firm's style
profile per kind of paper, learned from its finished papers
(``paper/learn.py``). A set sent out is keyed by its set type, a response by
``responses_to_<served set type>``. Read by the paper writer of a set's
revision (``revise/propounded_paper.py``) and by a first draft of a set or a
response (``paper/conform.py``, from ``finish._render_unit``)::

    paper_profiles:
      special_interrogatories: {path: profiles/special_interrogatories.json}
      responses_to_requests_for_admission: {path: profiles/responses_rfa.json}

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
from .set_types import SET_TYPES

KEY = "paper_profiles"
#: Every paper type a profile may be pinned for: the sets sent out, the
#: responses to every served set type, and the firm's letters (a
#: ``paper/letter_profile.py`` profile, which nothing reads yet).
TYPES = (*set_items.WORDS, *(f"responses_to_{t}" for t in SET_TYPES), "letter")


def validate(body: Any) -> list[str]:
    if not isinstance(body, dict):
        return [f"{KEY}: expected a map of set type to {{path}}"]
    out: list[str] = []
    for kind, entry in body.items():
        where = f"{KEY}.{kind}"
        if kind not in TYPES:
            out.append(f"{where}: unknown paper type (expected one of {list(TYPES)})")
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


def path_for(root: Path, data: dict[str, Any], paper_type: str) -> Path | None:
    """The pinned profile file for ``paper_type``; None when the firm names none."""
    entry = (data.get(KEY) or {}).get(paper_type)
    return root / entry["path"] if entry else None


__all__ = ["KEY", "TYPES", "for_sets", "path_for", "referenced_paths", "validate"]
