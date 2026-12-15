"""Two propounded-set failures on the old route (2026-12-08), each with an invented set and invented parties.

1. The firm's form puts the declaration for additional discovery AFTER the proof of service; the old route's
   format check failed it. The drafter is told to lay the set out in the order of the firm's own example,
   and code's checks read the declaration wherever it stands.
2. A "NOT IN RECORD" placeholder reached a paper to be served. Code finds any placeholder where a fact
   belongs: the one revision fills it from the matter's file or leaves the request out with a note for the
   attorney; still there after it, the set is held and never filed.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from packs.law_ca.discovery import companion
from packs.law_ca.documents import propounded
from packs.law_ca.tests.test_document_job import _runs, _through
from packs.law_ca.tests.test_propounded_set import CLEAN, SPEC, Asking, _brief, _codes, _declaration, _docx
from workrunner.api import NeedHelp

ASK = "Propound 40 special interrogatories to the defendant Dana Roe."
SERVICE = (
    "PROOF OF SERVICE",
    "I served PLAINTIFF'S SPECIAL INTERROGATORIES, SET ONE on the attorney for Dana Roe by electronic mail.",
    "I declare under penalty of perjury that the foregoing is true and correct.",
)
SIGNED = ("Dated: December 8, 2026", "ATTORNEY FOR PLAINTIFF")


def _requests(n: int, *, text: str = "State all facts.") -> tuple[str, ...]:
    return tuple(f"SPECIAL INTERROGATORY NO. {i}: {text}" for i in range(1, n + 1))


def _listed(**more: Any) -> dict[str, Any]:
    return {"documents": [{"file": "SROG.docx", "count_asked": 40, **more}]}


def test_the_drafter_is_told_to_lay_the_set_out_in_the_firms_own_order() -> None:
    said = " ".join(_brief(ASK).split())
    assert "Lay each set out in the order the firm's example has its parts" in said
    assert "wherever the example puts the declaration" in said


def test_a_declaration_after_the_proof_of_service_is_read_as_the_sets_declaration(tmp_path: Path) -> None:
    for order in ("after", "before"):
        tail = (*SERVICE, *_declaration(40)) if order == "after" else (*_declaration(40), *SERVICE)
        doc = _docx(["DEFINITIONS", *_requests(40), *SIGNED, *tail])
        set_ = propounded.made(propounded_paragraphs(doc))
        assert set_ is not None and set_.declared and 40 in set_.stated and set_.count == 40, order
        (tmp_path / order).mkdir()
        ctx = Asking(ASK, runs=_runs({"SROG.docx": doc, "result.json": _listed()}, CLEAN), tmp=tmp_path / order)
        assert _codes(_through(SPEC, ctx, "discovery_set")) == [], order  # nothing held, nothing noted
        assert [p["name"] for p in ctx.effects] == ["SROG.docx"]


def propounded_paragraphs(doc: bytes) -> list[str]:
    from packs.law_ca.documents.code_checks import paragraphs

    got = paragraphs(doc)
    assert got is not None
    return got


def test_a_placeholder_is_filled_or_its_request_left_out_with_a_note_and_never_served(tmp_path: Path) -> None:
    placeholder = _docx(["DEFINITIONS", *_requests(39), "SPECIAL INTERROGATORY NO. 40: State the date of the "
                         "collision, NOT IN RECORD.", *SIGNED, *SERVICE, *_declaration(40)])  # fmt: skip
    left_out = _docx(["DEFINITIONS", *_requests(39), *SIGNED, *SERVICE, *_declaration(39)])
    runs = _runs({"SROG.docx": placeholder, "result.json": _listed()}, CLEAN)
    runs["redraft"] = {
        "SROG.docx": left_out,
        "result.json": _listed(left_out=["the date of the collision: the matter's file does not state it"]),
    }
    ctx = Asking(ASK, runs=runs, tmp=tmp_path)
    checked = _through(SPEC, ctx, "discovery_set")
    assert checked.result["revised"] is True
    assert propounded.PLACEHOLDER in [f["code"] for f in checked.result["findings"]]  # what the revision fixed
    noted = {f["code"]: f["say"] for f in checked.result["noted"]}
    assert "the date of the collision" in noted[propounded.LEFT_OUT]
    assert sorted(p["name"] for p in ctx.effects) == sorted(["SROG.docx", companion.NAME])
    filed = next(p for p in ctx.effects if p["name"] == "SROG.docx")
    assert b"NOT IN RECORD" not in ctx.blobs[filed["sha256"]]


def test_a_placeholder_still_there_after_the_revision_holds_the_set_unfiled(tmp_path: Path) -> None:
    doc = _docx(["DEFINITIONS", *_requests(2), "SPECIAL INTERROGATORY NO. 3: Identify [INSERT NAME].", *SIGNED])
    ctx = Asking("Propound special interrogatories to Dana Roe.", runs=_runs({"SROG.docx": doc,
                 "result.json": {"documents": [{"file": "SROG.docx"}]}}, CLEAN), tmp=tmp_path)  # fmt: skip
    held = _through(SPEC, ctx, "discovery_set")
    assert isinstance(held, NeedHelp) and held.stop_code == propounded.PLACEHOLDER, held
    assert ctx.effects == []


def test_a_highlighted_blank_or_an_ordinary_word_is_no_placeholder() -> None:
    paras = ["SPECIAL INTERROGATORY NO. 1: State the record of each repair.", "Dated: ____________", "Notably."]
    assert propounded.placeholder_findings("SROG.docx", paras) == []
    assert propounded.placeholder_findings("SROG.docx", ["Identify each witness. TBD"])[0]["code"] == (
        propounded.PLACEHOLDER
    )
