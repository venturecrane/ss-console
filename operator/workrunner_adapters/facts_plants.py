"""The planted errors of the facts checker (facts_question.py, run by check_agent.py): the standing measure of how
much it catches.

MADE BY CODE (:func:`plant_units`). In a copy of a section, up to :data:`EACH` sentences that state one amount or one
date have it swapped for a value of that shape that none of the section's handed pages prints (verify_statements
``plants``, given every handed page's text as the page), so a careful checker finds each one. Only a unit whose
leads are all page text is planted (a picture's words are not known to code), and only sentences it holds whole. Up
to :data:`SECTIONS` sections of a check, among those read, are planted, each copy read after the real ones.

KEPT APART. A planted copy's answer is never a finding and never written; only whether each plant was caught is
kept, by hash (check_agent's cache). A plant on a sentence the real read flagged is dropped from the count.

RECORDED (:func:`record`), for the copies read this run (never a cached answer counted again): caught, planted, the
false flags (sentences not planted that the copy flagged and the real read did not) and the sentences in the copies
go to ``worker-runs/check-rate.jsonl`` and to the note ``checker_catch_rate`` with ``at: [caught, planted,
false_flags, sentences]``; planted 0 when every plant fell on a flagged sentence, and planted 0 with a ``reason``
and the count ``unplanted`` in the line when the check had no room left to read them (``no_room``) or no unit read
this run could be planted (``none_plantable``): no measure this run, said so. A planted copy gets the same rounds as
its real section. A missed plant is not a note only: its section is read once more with another seed, and missed
again the check is ``facts_not_verified`` (check_tally ``proven``, decided on cached answers too, so a rerun cannot
turn a miss into a pass). Each real finding still stands or falls on its own confirmation. No name, value or document
is typed in here.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from workrunner_adapters import result_sweep as rs
from workrunner_adapters import verify_statements as vs
from workrunner_adapters.check_questions import Ctx, Unit

SECTIONS, EACH = 6, 2
RATE = "check-rate.jsonl"
NOTE = "checker_catch_rate"


def plantable(st: vs.Statement) -> bool:
    """A sentence that states exactly one amount or one date (with two, a page stating the other may be read as
    stating it)."""
    return st.valued and len(rs.cents(st.text)) + len(rs.dates(st.text)) == 1


def plant_units(ctx: Ctx, unit: Unit, seed: str) -> list[Unit] | None:
    """One copy of the unit with up to :data:`EACH` sentences planted (module doc), or None when none can be."""
    from workrunner_adapters import facts_question as fq

    lines: list[vs.Statement] = list(unit.context.get("lines", []))
    if any(m.kind != "text" for m in unit.material):
        return None
    owns = unit.context.get("owns")
    pages = "\n".join(m.text for m in unit.material)
    planted: list[int] = []
    for n, st in enumerate(lines, 1):
        if len(planted) >= EACH:
            break
        if not plantable(st) or (isinstance(owns, dict) and owns.get(n) != "whole"):
            continue
        made = vs.plants(st, pages, f"{seed}:{n}")
        if made:
            lines[n - 1] = vs.Statement(st.file, st.part, st.paragraph, st.sentence, made[0], st.before, st.valued)
            planted.append(n)
    if not planted:
        return None
    return [Unit(f"{unit.key}:plant", fq.text_of(lines), list(unit.material),
                 {**unit.context, "lines": lines, "planted": planted})]  # fmt: skip


def caught(planted: list[int], findings: list[dict[str, Any]]) -> list[int]:
    """The planted sentences the checker flagged (any finding on them)."""
    flagged = {f.get("n") for f in findings}
    return [n for n in planted if n in flagged]


def rate(caught_n: int, planted_n: int) -> float | None:
    return caught_n / planted_n if planted_n else None


def record(home: Path, question: str, caught_n: int, planted_n: int, false_flags: int = 0, sentences: int = 0,
           read: bool = True, reason: str = "", unplanted: int = 0) -> dict[str, Any] | None:  # fmt: skip
    """One line of ``worker-runs/check-rate.jsonl``, and the note; nothing when no planted copy was read this run."""
    if not read:
        return None
    from workrunner_adapters.prepare_reads import RUNS

    runs = Path(home) / RUNS
    runs.mkdir(parents=True, exist_ok=True)
    row = {"at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "question": question, "caught": caught_n,
           "planted": planted_n, "false_flags": false_flags, "sentences": sentences,
           **({"reason": reason, "unplanted": unplanted} if reason else {})}  # fmt: skip
    with (runs / RATE).open("a", encoding="utf-8") as fh:
        fh.write(json.dumps(row) + "\n")
    return {"code": NOTE, "at": [caught_n, planted_n, false_flags, sentences]}


__all__ = ["EACH", "NOTE", "RATE", "SECTIONS", "caught", "plant_units", "plantable", "rate", "record"]
