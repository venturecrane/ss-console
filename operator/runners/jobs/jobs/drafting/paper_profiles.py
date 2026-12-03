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
revision to the set's own layout alone.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from . import set_items
from .set_types import SET_TYPES

KEY = "paper_profiles"
#: Every paper type a profile may be pinned for: the sets sent out and the
#: responses to every served set type.
TYPES = (*set_items.WORDS, *(f"responses_to_{t}" for t in SET_TYPES))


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


def path_for(root: Path, data: dict[str, Any], paper_type: str) -> Path | None:
    """The pinned profile file for ``paper_type``; None when the firm names none."""
    entry = (data.get(KEY) or {}).get(paper_type)
    return root / entry["path"] if entry else None


__all__ = ["KEY", "TYPES", "path_for", "referenced_paths", "validate"]
