"""The checking agent's ways out that read nothing (check_agent.py): never a silent pass (2026-12-22).

A check that leaves before any sentence of the filed documents is read against the matter says so, as an unread
section does: the note ``checker_partial`` with ``at: [0, sentences]``, what kept it from reading (``what``) and one
plain line for the lead (``say``), and ``verify`` in ``skipped``. The one way out with no note is a check with
nothing to ask: no filed Word file prints a sentence the check should ask (:func:`askable`, from facts_sections
``conserved``: every sentence printed, less those left out by design), proven by that count here.
A replay of a past result (result_replay.py) files nothing and is not a check of a filing: it adds nothing.

No name, value, matter or document is typed in here.
"""

from __future__ import annotations

from typing import Any

#: What kept the check from reading: a person holds the row, the row is no longer the workspace's, this is a
#: rehearsal, the documents' sentences made no section to ask (facts_sections ``units``).
HELD, CLOSED, REHEARSAL, NO_UNITS = "row_held", "row_closed", "rehearsal", "no_section_to_ask"
#: The lead's line for a check that read nothing of a document it will file: check the facts by hand.
SAY = ("None of this document's{n} sentences was read against the matter file ({what}), so its facts are unchecked: "
       "have a fresh reader who wrote none of it check every fact against the pages it cites, with errors planted in "
       "a copy to prove it catches them, before the reply says they are right.")  # fmt: skip
#: The lead's line where the row will not be filed from this run, so nothing is to be checked by hand: a held row's
#: finish stops before filing or replying (handover_finish ``HELD``, bin/ops-supervisor's ``--unless-held``), a closed
#: row ends with its own ending (still_ours ``RowClosed``), and a rehearsal files and sends nothing.
#: What the lead is told when the check was not run, for a reason that is not the document's. None of them names an
#: ending: the lead ends as the work stands (READY TO FILE when it is ready), never NOTHING ASKED for want of a check.
#: A held row's READY TO FILE waits out the hold (bin/ops-supervisor), and its file is staged, so checked, again then.
SAYS = {
    HELD: "The facts check was not run because a person holds this request. End as you otherwise would (READY TO "
          "FILE when the work is ready): code files it only once the person lets go, and the facts check runs then.",
    CLOSED: "The facts check was not run because this request is already delivered or is no longer this "
            "workspace's. End as you otherwise would: code files nothing more on it from here.",
    REHEARSAL: "The facts check is not run in a rehearsal. End as you otherwise would: nothing is filed or sent.",
}  # fmt: skip


def askable(ctx: Any) -> int:
    """How many sentences of the filed Word files the check should ask: those the files print (facts_sections
    ``conserved``), less those left out by design (``excluded``: unchanged from the base, the firm's own text;
    ``filtered``: no letters, authority alone). A sentence no line holds (``dropped``) still counts: it should have
    been asked."""
    from document_deliverables.support import facts_sections
    from document_deliverables.support.result_drafts import word

    total = 0
    for f in ctx.files:
        if word(f.name):
            c = facts_sections.conserved(ctx, f)
            total += int(c["sentences"]) - sum(c["excluded"].values()) - sum(c["filtered"].values())
    return max(total, 0)


def unread(ctx: Any, what: str) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[str]]:
    """(findings, notes, skipped) of a check that read none of the documents: the note, or nothing when no sentence
    is to be asked (:func:`askable`). A count that fails is still a note (``at: [0, 0]``): never silent for want of
    a count."""
    from document_deliverables.support.check_agent import PARTIAL

    try:
        n = askable(ctx)
    except Exception:  # noqa: BLE001 - the count is the note's detail, never a reason to pass silently
        n = -1
    if n == 0:
        return [], [], []
    shown = max(n, 0)
    say = SAYS.get(what) or SAY.format(n=f" {shown}" if shown else "", what=what.replace("_", " "))
    return [], [{"code": PARTIAL, "at": [0, shown], "what": what, "say": say}], ["verify"]


__all__ = ["CLOSED", "HELD", "NO_UNITS", "REHEARSAL", "SAY", "SAYS", "askable", "unread"]
