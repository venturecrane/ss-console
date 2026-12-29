"""One reader's lists.json as code takes it (packs/law_ca/negotiation/reads.py), and the kind's declaration.
Made-up values only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.negotiation import job, reads
from workrunner.core import declaration

KIND = Path(__file__).resolve().parents[1] / "kinds" / "negotiation_offers"
INDEX = [
    {"doc": 1, "file": "doc-1.txt", "file_id": "f1", "matter": "m1", "messages": 2},
    {"doc": 2, "file": "doc-2.txt", "file_id": "f2", "matter": "m1", "messages": 1},
    {"doc": 3, "file": "doc-3.txt", "file_id": "f3", "matter": "m2", "messages": 1},
]


def _said(m1: Any = (), aside: Any = (), **m2: Any) -> dict[str, Any]:
    return {"matters": [{"matter": "m1", "events": list(m1), "set_aside": list(aside)},
                        {"matter": "m2", "events": [], "set_aside": [], **m2}]}  # fmt: skip


def test_each_place_becomes_a_file_of_the_entrys_own_matter_and_everything_else_goes_on_as_given() -> None:
    event = {"sources": [{"doc": 1, "message": 1}, {"doc": 3, "message": 0}, {"doc": 9, "message": 0}, "junk"],
             "amount": "a lot", "sent": {"by": "email", "doc": 2, "message": 0, "words": "x"}}  # fmt: skip
    aside = {"sources": [{"doc": 2, "message": 0}], "why": "draft"}
    got = reads.parse(_said([event], [aside]), INDEX)
    assert got["m1"]["events"] == [
        {"sources": [{"file": "f1", "message": 1}], "amount": "a lot",
         "sent": {"by": "email", "words": "x", "file": "f2", "message": 0}}
    ]  # fmt: skip
    assert got["m1"]["set_aside"] == [{"sources": [{"file": "f2", "message": 0}], "why": "draft"}]
    assert got["m2"] == {"events": [], "set_aside": []}


def test_a_sending_or_a_source_that_names_no_paper_names_nothing() -> None:
    event = {"sources": "doc 1", "sent": {"by": "email", "doc": 3, "message": 0}}
    (got,) = reads.parse(_said([event]), INDEX)["m1"]["events"]
    assert got == {"sources": [], "sent": {"by": "email"}}


@pytest.mark.parametrize(
    "raw",
    [None, [], "text", {"matters": None}, {"matters": []}, {"matters": ["m1", "m2"]},
     {"matters": _said()["matters"][:1]},  # one matter left out
     _said(events=None), _said(events=["junk"]), _said(set_aside={}),
     {"matters": [*_said()["matters"], {"matter": "m9", "events": [], "set_aside": []}]},
     _said([{"sources": []}] * (reads.MAX_ENTRIES + 1))],
)  # fmt: skip
def test_what_is_not_the_lists_asked_for_is_no_answer(raw: Any) -> None:
    with pytest.raises(reads.ReadUnusable):
        reads.parse(raw, INDEX)


def test_the_kind_declares_its_cap_its_stops_and_its_one_effect() -> None:
    decl = declaration.load(KIND / "kind.toml")
    assert decl.cap_micros == 10_000_000
    assert {job.WORK_FAILED, job.OVER_CAP, "brief_version_unknown"} <= set(decl.stops)
    assert [s.id for s in decl.steps] == ["documents", "read", "stage"]
    assert [(s.id, s.effects) for s in decl.steps if s.effects] == [("stage", (job.STAGE,))]


def test_the_one_brief_kept_is_the_one_planned_with_and_names_the_file_code_reads() -> None:
    assert [p.name for p in job.BRIEF_DIR.iterdir()] == [f"read_{job.BRIEFS}.txt"]
    assert f"{{out_dir}}/{job.ANSWER}" in (job.BRIEF_DIR / f"read_{job.BRIEFS}.txt").read_text()
