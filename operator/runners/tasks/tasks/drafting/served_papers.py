"""What a paper in the matter file shows about itself, by code: whether the
Operator wrote it, and whether its folder is the Operator's own."""

from __future__ import annotations

import re


#: A file NAMED as SMD's or the Operator's: "DRAFT ..." first, "for attorney review"
#: (``ours_written``: never wider than this, 2026-11-24 review).
_DRAFT_START = re.compile(r"(?i)^\s*DRAFT\b|for\s+attorney\s+review")


#: A folder the Operator delivers into (``finish._names``: "<title> <date> (Operator <job id tail>)").
_OPERATOR_FOLDER = re.compile(r"\(Operator [0-9A-Za-z]{6}\)")


def ours_written(name: str, folder: str) -> bool:
    """A file SMD wrote: named as a draft ("DRAFT ... Exhibit B"), or in a
    folder the Operator delivered into. Never a served paper or a scan of one."""
    return bool(_DRAFT_START.search(name or "")) or operator_folder(folder)


def operator_folder(folder: str) -> bool:
    """A folder the Operator delivered into: our own filing record."""
    return bool(_OPERATOR_FOLDER.search(folder or ""))
