"""The checking agent's ways out that read nothing (check_agent.py): never a silent pass (2026-12-22).

A check that leaves before any sentence of the filed documents is read against the matter says so, as an unread
section does: the note ``checker_partial`` with ``at: [0, sentences]``, what kept it from reading (``what``) and one
plain line for the lead (``say``), and ``verify`` in ``skipped``. The one way out with no note is a check with
nothing to read: no filed Word file prints a sentence (facts_sections ``conserved``), proven by counting them here.
A replay of a past result (result_replay.py) files nothing and is not a check of a filing: it adds nothing.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

from typing import Any

#: What kept the check from reading: a person holds the row, the row is no longer the workspace's, this is a
#: rehearsal, the documents' sentences made no section to ask (facts_sections ``units``).
HELD, CLOSED, REHEARSAL, NO_UNITS = "row_held", "row_closed", "rehearsal", "no_section_to_ask"
SAY = ("None of this document's{n} sentences was read against the matter file ({what}), so its facts are unchecked: "
       "check them yourself against the pages they cite before the reply says they are right.")  # fmt: skip


def sentences(ctx: Any) -> int:
    """How many sentences the filed Word files print (facts_sections ``conserved``)."""
    from workrunner_adapters import facts_sections
    from workrunner_adapters.result_drafts import word

    return sum(int(facts_sections.conserved(ctx, f)["sentences"]) for f in ctx.files if word(f.name))


def unread(ctx: Any, what: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """(findings, notes, skipped) of a check that read none of the documents: the note, or nothing when they print
    no sentence. A count that fails is still a note (``at: [0, 0]``): never silent for want of a count."""
    from workrunner_adapters.check_agent import PARTIAL

    try:
        n = sentences(ctx)
    except Exception:  # noqa: BLE001 - the count is the note's detail, never a reason to pass silently
        n = -1
    if n == 0:
        return [], [], []
    shown = max(n, 0)
    note = {
        "code": PARTIAL,
        "at": [0, shown],
        "what": what,
        "say": SAY.format(n=f" {shown}" if shown else "", what=what.replace("_", " ")),
    }
    return [], [note], ["verify"]


__all__ = ["CLOSED", "HELD", "NO_UNITS", "REHEARSAL", "SAY", "sentences", "unread"]
