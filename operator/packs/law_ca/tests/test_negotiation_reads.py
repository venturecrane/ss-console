"""One reader's lists.json as code takes it (packs/law_ca/negotiation/reads.py), and the kind's declaration.
Made-up values only."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.negotiation import task, reads
from document_deliverables.runs.core import declaration

KIND = Path(__file__).resolve().parents[1] / "kinds" / "negotiation_offers"
INDEX = [
    {"doc": 1, "file": "doc-1.txt", "file_id": "f1", "matter": "m1", "messages": 2},
    {"doc": 2, "file": "doc-2.txt", "file_id": "f2", "matter": "m1", "messages": 1},
]


def _said(said: Any = (), aside: Any = (), **more: Any) -> dict[str, Any]:
    return {"matters": [{"matter": "m1", "events": list(said), "set_aside": list(aside), **more}]}


def test_each_place_becomes_a_file_and_everything_else_goes_on_as_given() -> None:
    event = {"sources": [{"doc": 1, "message": 1}, {"doc": 9, "message": 0}, "junk"],
             "amount": "a lot", "sent": {"by": "email", "doc": 2, "message": 0, "words": "x"}}  # fmt: skip
    aside = {"sources": [{"doc": 2, "message": 0}], "why": "draft"}
    got = reads.parse(_said([event], [aside]), INDEX)
    assert got["events"] == [
        {"sources": [{"file": "f1", "message": 1}], "amount": "a lot",
         "sent": {"by": "email", "words": "x", "file": "f2", "message": 0}}
    ]  # fmt: skip
    assert got["set_aside"] == [{"sources": [{"file": "f2", "message": 0}], "why": "draft"}]


def test_a_sending_or_a_source_that_names_no_paper_names_nothing() -> None:
    event = {"sources": "doc 1", "sent": {"by": "email", "doc": 3, "message": 0}}
    (got,) = reads.parse(_said([event]), INDEX)["events"]
    assert got == {"sources": [], "sent": {"by": "email"}}


@pytest.mark.parametrize(
    "raw",
    [None, [], "text", {"matters": None}, {"matters": 5}, {"matters": []}, {"matters": ["m1"]},
     _said(matter="m9"), _said(events=None), _said(["junk"]), _said(set_aside={}),
     {"matters": [*_said()["matters"], {"matter": "m9", "events": [], "set_aside": []}]}],
)  # fmt: skip
def test_what_is_not_the_lists_asked_for_is_no_answer(raw: Any) -> None:
    with pytest.raises(reads.ReadUnusable):
        reads.parse(raw, INDEX)


def test_the_kind_declares_its_cap_its_stops_and_its_one_effect() -> None:
    decl = declaration.load(KIND / "kind.toml")
    assert decl.cap_micros == 10_000_000
    assert {task.WORK_FAILED, task.OVER_CAP, "brief_version_unknown"} <= set(decl.stops)
    assert [s.id for s in decl.steps] == ["documents", "read", "stage"]
    assert [(s.id, s.effects) for s in decl.steps if s.effects] == [("stage", (task.STAGE,))]


def test_the_one_brief_kept_is_the_one_planned_with_and_names_the_file_code_reads() -> None:
    assert sorted(p.name for p in task.BRIEF_DIR.iterdir()) == [f"read_{task.BRIEFS}.txt", "sift_v1.txt"]
    assert f"{{out_dir}}/{task.ANSWER}" in (task.BRIEF_DIR / f"read_{task.BRIEFS}.txt").read_text()
