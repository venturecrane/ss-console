"""The planted errors of the facts checker (facts_question.py, run by check_agent.py): the standing measure of how
much it catches.

MADE BY CODE (:func:`plant_units`). In a copy of a section, up to :data:`EACH` sentences that state one amount or one
date have it swapped for a value of that shape that neither the section's handed pages nor anything the checker's
search can reach prints (verify_statements ``plants``, then facts_asks ``search`` for the value finds nothing), so a
careful checker that searches is told no page prints it and finds each one; a sentence with no such value is not
planted. A scanned page is opened, never searched, so the value is also checked absent from every page the checker
can open, by the lead's own reading of a scan; a section handed pages of a file with a page no one has read (no text
at all) is not planted, for what it prints is unknown (recorded ``none_plantable``, never a hold). Only a unit whose leads are all page text
is planted (a picture's words are not known to code), and only sentences it holds whole. Up
to :data:`SECTIONS` sections of a check, among those read, are planted, each copy read after the real ones.

KEPT APART. A planted copy's answer is never a finding and never written; only whether each plant was caught is
kept, by hash (check_agent's cache). A plant on a sentence the real read flagged is dropped from the count.

RECORDED (:func:`record`), for the copies read this run (never a cached answer counted again): caught, planted, the
false flags (sentences not planted that the copy flagged and the real read did not) and the sentences in the copies
go to ``worker-runs/check-rate.jsonl`` and to the note ``checker_catch_rate`` with ``at: [caught, planted,
false_flags, sentences]``; planted 0 when every plant fell on a flagged sentence, and planted 0 with a ``reason``
and the count ``unplanted`` in the line when the check had no room left to read them (``no_room``) or no unit read
this run could be planted (``none_plantable``): no measure this run, said so. Planted copies left unread for want of room are
counted as ``unread`` in the note and the line. A planted copy gets the same rounds as
its real section. A missed plant is not a note only: its section is read once more with another seed, and missed
again the check is ``facts_not_verified`` (check_tally ``proven``, decided on cached answers too, so a rerun cannot
turn a miss into a pass). Each real finding still stands or falls on its own confirmation. No name, value or document
is typed in here.
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

from document_deliverables.support import result_sweep as rs
from document_deliverables.support import verify_statements as vs
from document_deliverables.support.check_questions import Ctx, Unit

SECTIONS, EACH = 6, 2
RATE = "check-rate.jsonl"
NOTE = "checker_catch_rate"


def plantable(st: vs.Statement) -> bool:
    """A sentence that states exactly one amount or one date (with two, a page stating the other may be read as
    stating it)."""
    return st.valued and len(rs.cents(st.text)) + len(rs.dates(st.text)) == 1


def plant_units(ctx: Ctx, unit: Unit, seed: str) -> list[Unit] | None:
    """One copy of the unit with up to :data:`EACH` sentences planted (module doc), or None when none can be."""
    from document_deliverables.support import facts_question as fq

    lines: list[vs.Statement] = list(unit.context.get("lines", []))
    if any(m.kind != "text" for m in unit.material) or _blind(ctx, unit):
        return None
    owns = unit.context.get("owns")
    pages = "\n".join([*(m.text for m in unit.material), *(t for _f, _p, t in _reach(ctx))])
    planted: list[int] = []
    for n, st in enumerate(lines, 1):
        if len(planted) >= EACH:
            break
        if not plantable(st) or (isinstance(owns, dict) and owns.get(n) != "whole"):
            continue
        made = next((x for x in vs.plants(st, pages, f"{seed}:{n}") if _unreachable(ctx, st.text, x)), None)
        if made:
            lines[n - 1] = vs.Statement(st.file, st.part, st.paragraph, st.sentence, made, st.before, st.valued)
            planted.append(n)
    if not planted:
        return None
    return [Unit(f"{unit.key}:plant", fq.text_of(lines), list(unit.material),
                 {**unit.context, "lines": lines, "planted": planted})]  # fmt: skip


def _reach(ctx: Ctx | None) -> list[tuple[str, int, str]]:
    """Everything the checker's search can reach (facts_asks ``corpus``); nothing without a check's context."""
    from document_deliverables.support import facts_asks

    return facts_asks.corpus(ctx) if ctx is not None else []


def _pages(ctx: Ctx | None) -> list[str]:
    """The text code holds of every page the checker can open (facts_asks ``open_page``), the lead's own reading of a
    scanned page included; nothing without a check's context."""
    if ctx is None:
        return []
    from document_deliverables.support import facts_question as fq

    return [t for texts in fq.plan(ctx)["pages"].values() for t in texts]


def _blind(ctx: Ctx | None, unit: Unit) -> bool:
    """Whether a file the section is handed pages of has a page with no text code can read (a scan no one has read,
    the pages a reader opens around its own): what it prints is unknown, so no value can be checked absent from it."""
    if ctx is None:
        return False
    from document_deliverables.support import facts_question as fq

    pl = fq.plan(ctx)
    files = {pl["alias"].get(f, f) for m in unit.material if (f := m.label.rsplit(" | page ", 1)[0])}
    return any(not t.strip() for f in files for t in pl["pages"].get(f, []))


def _put_in(was: str, made: str) -> tuple[str, str]:
    """(the value the plant put in, its kind): the amount or date of ``made`` that starts at or runs past where it
    first differs from ``was``."""
    from packs.law_ca.chronology import values

    head = len(os.path.commonprefix([was, made]))
    if rs.cents(was):
        return next((m.group(0) for m in vs._DOLLARS.finditer(made) if m.end() > head), ""), "amount"
    return next((made[a:b] for a, b, _iso in values.date_spans(made) if b > head), ""), "date"


def _unreachable(ctx: Ctx | None, was: str, made: str) -> bool:
    """Whether the value the plant put in is one the checker's own search (facts_asks ``search``) finds nowhere, so a
    reader that searches for it is told no page prints it, and no page it could open prints it either (the lead's
    reading of a scan included)."""
    if ctx is None:
        return True
    from document_deliverables.support import facts_asks

    value, kind = _put_in(was, made)
    if not value or facts_asks.search(ctx, value, kind, "")[1]:
        return False
    test = facts_asks._matches(value, kind)
    return not any(test(t) for t in _pages(ctx))  # a scan the search skips, as the lead read it


def caught(planted: list[int], findings: list[dict[str, Any]]) -> list[int]:
    """The planted sentences the checker flagged (any finding on them)."""
    flagged = {f.get("n") for f in findings}
    return [n for n in planted if n in flagged]


def rate(caught_n: int, planted_n: int) -> float | None:
    return caught_n / planted_n if planted_n else None


def record(home: Path, question: str, caught_n: int, planted_n: int, false_flags: int = 0, sentences: int = 0,
           read: bool = True, reason: str = "", unplanted: int = 0, unread: int = 0) -> dict[str, Any] | None:  # fmt: skip
    """One line of ``worker-runs/check-rate.jsonl``, and the note; nothing when no planted copy was read this run."""
    if not read:
        return None
    from document_deliverables.support.prepare_reads import RUNS

    runs = Path(home) / RUNS
    runs.mkdir(parents=True, exist_ok=True)
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "question": question, "caught": caught_n,
           "planted": planted_n, "false_flags": false_flags, "sentences": sentences,
           **({"reason": reason, "unplanted": unplanted} if reason else {}), **({"unread": unread} if unread else {})}  # fmt: skip
    with (runs / RATE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    return {"code": NOTE, "at": [caught_n, planted_n, false_flags, sentences], **({"unread": unread} if unread else {})}


__all__ = ["EACH", "NOTE", "RATE", "SECTIONS", "caught", "plant_units", "plantable", "rate", "record"]
