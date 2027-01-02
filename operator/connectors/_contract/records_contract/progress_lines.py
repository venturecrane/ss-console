"""A seat command's progress lines: the one vocabulary the seat prints them in and the workspace logs them by.

A long seat read prints ``progress <phase> <field>=<number> ...`` on stderr (the negotiation plan read,
runners/tasks/tasks/negotiation/plan_budget.py), and the workspace logs those lines and nothing else of a
command's stderr (document_deliverables/seat/calls/seat_errors.py ``progress_lines``). Both take the words from here: a
line whose phase or any field is not listed below is dropped, so no other word of any command's stderr
(a name, a title, a word of a document) can reach the workspace's log. WHY a closed list (review of #4645):
a filter of "any lowercase word" passed ``progress smith jones=1``.

Stdlib only: the seat's tasks venv and the workspace's walled worker both load it.
"""

from __future__ import annotations

import re

#: The phases a progress line may name.
PHASES = frozenset({"start", "listing", "listed", "docs", "spent", "done"})
#: The fields a progress line may carry, each a number.
FIELDS = frozenset(
    {
        "budget_s",
        "kept_before",
        "kept",
        "rl_sleeps",
        "rl_s",
        "s",
        "n",
        "of",
        "skipped",
        "named",
        "planned",
        "k",
        "at",
        "matters",
    }
)
PREFIX = "progress"
#: The most lines kept from one command: its last ones.
TAIL = 16
_NUMBER = re.compile(r"\A[0-9]{1,10}(\.[0-9])?\Z")


def _number(v: float) -> str:
    return str(int(v)) if float(v).is_integer() else f"{float(v):.1f}"


def line(phase: str, **fields: float) -> str:
    """One progress line. Raises ``ValueError`` on a phase or field not listed (a printer's bug, never data)."""
    if phase not in PHASES:
        raise ValueError(f"not a progress phase: {phase!r}")
    bad = sorted(set(fields) - FIELDS)
    if bad:
        raise ValueError(f"not progress fields: {bad}")
    words = " ".join(f"{k}={_number(v)}" for k, v in fields.items())
    return f"{PREFIX} {phase} {words}".rstrip()


def valid(text: str) -> bool:
    """Whether ``text`` is exactly a progress line of the listed words."""
    words = text.split(" ")
    if len(words) < 2 or words[0] != PREFIX or words[1] not in PHASES:
        return False
    for w in words[2:]:
        name, eq, value = w.partition("=")
        if not eq or name not in FIELDS or not _NUMBER.match(value):
            return False
    return True


def kept(stderr: bytes | str | None) -> list[str]:
    """The last ``TAIL`` lines of ``stderr`` that are exactly progress lines (``valid``)."""
    if not stderr:
        return []
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr)
    return [ln.strip() for ln in text.splitlines() if valid(ln.strip())][-TAIL:]


__all__ = ["FIELDS", "PHASES", "PREFIX", "TAIL", "kept", "line", "valid"]
