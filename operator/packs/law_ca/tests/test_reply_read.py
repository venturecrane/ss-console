"""What a reply in the thread of filed sets asks for: two blind reads, code's checks, the route (reply_read.py).

Every name, file and reply is invented.
"""

from __future__ import annotations

from typing import Any

from packs.law_ca.documents import propounded, reply_read as rr

DRIVER = {"id": "p1", "name_as_printed": "JOHN ROE", "role": "driver", "roles": ["driver"]}
FILES = {
    propounded.SROGS: "Plaintiff's Special Interrogatories, Set One - JOHN ROE (driver).docx",
    propounded.RFAS: "Plaintiff's Requests for Admission, Set One - JOHN ROE (driver).docx",
    propounded.RFPS: "Plaintiff's Requests for Production, Set One - JOHN ROE (driver).docx",
}
FACTS = rr.Facts(tuple({"name": n, "set_type": st, "party": "p1"} for st, n in FILES.items()), (DRIVER,))
DEFAULTS = propounded.default_sets(False)


def read(made: dict[str, tuple[str, str]] | None = None, changes: list[tuple[str, str]] | None = None,
         others: list[tuple[str, str]] | None = None) -> dict[str, Any]:  # fmt: skip
    """An honest read: ``made`` set -> (quote, ref quote); every other cell not asked."""
    made = made or {}
    refs = [{"quote": rq, "parties": "all"} for _q, rq in made.values()]
    cells = []
    for st in propounded.SETS:
        if st in made:
            i = list(made).index(st)
            cells.append({"party": "JOHN ROE", "set": st, "state": "made", "basis": "named", "quotes": [made[st][0]], "ref": i})
        else:
            cells.append({"party": "JOHN ROE", "set": st, "state": "not_made", "basis": "not_asked", "quotes": [], "ref": None})
    return {"refs": refs, "cells": cells, "passing": [],
            "changes": [{"quote": q, "target": FILES[t]} for q, t in changes or []],
            "others": [{"quote": q, "name": n} for q, n in others or []]}  # fmt: skip


MIXED = "Fix RFA 5. Also prepare FROGs for him."


def test_fix_rfa_5_never_makes_an_rfa_set() -> None:
    """Honest reads give the FROGs and the change; reads that both wrongly make an RFA set from "Fix RFA 5" still
    give the FROGs only (the item quote backs no made cell, and RFAs were filed: struck)."""
    honest = read({propounded.FROGS: ("Also prepare FROGs for him.", "for him")}, [("Fix RFA 5.", propounded.RFAS)])
    got = rr.decide_reads([honest, honest], MIXED, FACTS, DEFAULTS)
    assert got["route"] == rr.BOTH and [(c["party"], c["set"]) for c in got["cells"]] == [("p1", propounded.FROGS)]
    wrong = read({propounded.FROGS: ("Also prepare FROGs for him.", "for him"), propounded.RFAS: ("Fix RFA 5.", "Fix RFA 5.")})
    got = rr.decide_reads([wrong, wrong], MIXED, FACTS, DEFAULTS)
    assert [(c["party"], c["set"]) for c in got["cells"]] == [("p1", propounded.FROGS)]


def test_a_reply_that_asks_nothing_and_one_that_only_changes() -> None:
    nothing = read()
    assert rr.decide_reads([nothing, nothing], "Thanks, looks good.", FACTS, DEFAULTS)["route"] == rr.NOTHING
    change = read(changes=[("Please trim the special interrogatories to 35.", propounded.SROGS)])
    got = rr.decide_reads([change, change], "Please trim the special interrogatories to 35.", FACTS, DEFAULTS)
    assert got["route"] == rr.REVISION and got["cells"] == []


def test_disagreement_asks_only_when_a_read_makes_a_set_and_the_tiebreak_takes_a_whole_answer() -> None:
    frogs = read({propounded.FROGS: ("Can you do FROGs too?", "Can you do FROGs too?")})
    none = read()
    text = "Can you do FROGs too?"
    assert rr.decide_reads([frogs, none], text, FACTS, DEFAULTS) == {"tiebreak": True, "reads": {"b": "ok", "a": "fault_f"}}
    assert rr.decide_reads([frogs, none, frogs], text, FACTS, DEFAULTS)["route"] == rr.NEW
    assert rr.decide_reads([frogs, none, none], text, FACTS, DEFAULTS)["route"] == rr.UNCLEAR
