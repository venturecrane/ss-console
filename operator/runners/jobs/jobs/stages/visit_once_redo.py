"""A redo's own rule inside ``visit_once`` (2026-12-03, the bug review of the redo).

WHY. A redo exists to state each visit once, and its reply to the firm says so.
Render checked the record afterwards, but every paid stage between visit_once
and render ran first, and a redo that could not keep its promise paid for all
of them before it held. So the stage itself stops the job the moment it cannot
state every eligible visit once: nothing after it pays, nothing is filed.

* ``short``: why a finished composition does not state every eligible visit
  once (a visit fell back, one was left not selected, or none was composed
  while some were eligible), or None.
* ``EACH_HELD``: a redo's unit is never kept each write-up at a time; a unit in
  that form holds.
* ``EXIT_REDO``: the exit both stops return.
* ``release_refusal``: SMD's ``release`` (each write-up for a held unit) leads a
  redo only to a certain hold, so it is refused for a redo's unit.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..medchron import form as FORM
from ..medchron.redo_reuse import PRIOR_DIR

EACH_HELD = "a redo states each visit once, and this unit is in the each write-up form"

#: The exit of every redo stop above: its own code, so the job's reason is
#: ``redo_no_collapse`` (``dag.py``'s visit_once ``exit_map``), never the
#: ordinary visit_once hold a firm's first-time chronology can reach.
EXIT_REDO = 4


class ReleaseRefused(ValueError):
    """``visit_once release`` named a redo's unit."""


def short(p: Any, results: dict[int, Any]) -> str | None:
    """Why the redo cannot state every eligible visit once, or None."""
    rs = list(results.values())
    fell = sum(r.status == "fell_back" for r in rs)
    composed = sum(r.status == "composed" for r in rs)
    if fell:
        return f"{fell} visit(s) fell back to their merged write-ups"
    if p.not_selected:
        return f"{len(p.not_selected)} eligible visit(s) were not composed (the budget did not reach them)"
    if p.eligible and not composed:
        return f"none of {len(p.eligible)} eligible visit(s) was composed"
    return None


def release_refusal(slug_dir: Path, unit: str) -> str | None:
    """Why ``release`` may not set `unit` to each write-up, or None."""
    if FORM.redo_marked(slug_dir, unit) or (Path(slug_dir).parent / PRIOR_DIR).is_dir():
        return (
            f"unit {unit} belongs to a redo, which exists to state each visit once; kept each write-up at a "
            "time it could only hold again. Fail the redo and start another instead"
        )
    return None


__all__ = ["EACH_HELD", "ReleaseRefused", "release_refusal", "short"]
