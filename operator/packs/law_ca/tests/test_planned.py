"""The planned document kind's own code (packs/law_ca/documents/planned.py), with invented parties.

Each document is named for its line's party and role and never shares a name; every line has exactly one
document; an order whose kinds of set are not the ones code reads from the request drafts nothing; and a
kind with no plan is untouched.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import planned, propounded
from workrunner.api import Ask, Done, NeedHelp

SROGS, RFAS = propounded.SROGS, propounded.RFAS
ALPHA = planned.Line(1, SROGS, "ALPHA EXAMPLE CORP", "owner")
GAMMA = planned.Line(2, SROGS, "DOE, JANE", None)


def test_a_name_gets_its_party_and_role_and_keeps_the_drafters_own_where_it_names_them() -> None:
    taken: set[str] = set()
    assert planned.file_name("Special Interrogatories Set One.docx", ALPHA, taken) == (
        "Special Interrogatories Set One - ALPHA EXAMPLE CORP (owner).docx"
    )
    # Already named for the party, given name first: kept, the role alone is added when there is one.
    assert planned.file_name("RFA to Jane Doe.docx", GAMMA, taken) == "RFA to Jane Doe.docx"
    # The same name twice is never filed twice: the second carries its line.
    again = planned.Line(3, RFAS, "ALPHA EXAMPLE CORP", "owner")
    assert planned.file_name("Special Interrogatories Set One.docx", again, taken).endswith(" - line 3.docx")
    # A character no file name may carry is never written into one.
    odd = planned.Line(4, SROGS, 'BETA "EXAMPLE" / LLC', None)
    assert planned.file_name("Set.docx", odd, set()) == "Set - BETA EXAMPLE LLC.docx"


def test_every_line_has_one_document_and_every_document_one_line() -> None:
    plan = [ALPHA, GAMMA]
    assert planned.findings(plan, [{"file": "a.docx", "line": 1}, {"file": "b.docx", "line": 2}]) == []
    found = planned.findings(plan, [{"file": "a.docx", "line": 1}, {"file": "c.docx", "line": 1}, {"file": "x.docx"}])
    assert [(f["file"], f["code"]) for f in found] == [
        ("c.docx", planned.NOT_FOLLOWED),  # line 1 made twice
        ("x.docx", planned.NOT_FOLLOWED),  # a document for no line
        (None, planned.NOT_FOLLOWED),  # line 2 never made
    ]
    assert "DOE, JANE" in found[-1]["say"]
    assert planned.findings([], [{"file": "x.docx"}]) == []  # a job with no plan is never held by it


class _Ctx:
    def __init__(self, ask: str, revise: bool = False, answer: str | None = None) -> None:
        self.given = {"matter": "M-7", "ask": ask, **({"revise": True} if revise else {})}
        self.answered = answer
        self.results: dict[str, Any] = {}
        self.kept: dict[str, bytes] = {}
        self.tmp = Path(".")

    def inputs(self) -> dict[str, Any]:
        return self.given

    def answer(self, code: str) -> str | None:
        assert code == planned.NO_SET
        return self.answered

    def result_of(self, step: str) -> Any:
        return self.results[step]

    # What work_order.index_step reads and keeps (an invented matter: one listed paper, one party record).
    def read(self, what: str, args: dict[str, Any]) -> Any:
        if what == "listing":
            path = self.tmp / "listing.json"
            path.write_text('[{"id": "f1", "name": "Complaint.pdf", "folder": "Pleadings"}]', encoding="utf-8")
            return {"path": str(path)}
        return {"parties": [{"name": "ALPHA EXAMPLE CORP", "side": "other"}]}

    def keep(self, name: str, data: bytes) -> dict[str, Any]:
        self.kept[name] = data
        return {"name": name, "sha256": "0" * 64}


def _order(*sets: str) -> dict[str, Any]:
    return {"ending": "not_planned", "parties": [{"id": "p1", "name_as_printed": "ALPHA EXAMPLE CORP", "role": None}],
            "lines": [{"n": i, "to_party": "p1", "set_type": s} for i, s in enumerate(sets, 1)]}  # fmt: skip


def test_an_order_whose_sets_are_not_the_ones_the_request_asks_for_drafts_nothing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _Ctx("Special interrogatories and requests for admission to Alpha, please.")
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index: Done(_order(SROGS)))
    held = planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]
    assert isinstance(held, NeedHelp) and held.stop_code == planned.SETS_DIFFER
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index: Done(_order(SROGS, RFAS)))
    assert isinstance(planned.order_step(ctx, "discovery_set"), Done)  # type: ignore[arg-type]


def test_a_revision_plans_nothing_and_has_no_plan() -> None:
    ctx = _Ctx("Shorten request 4.", revise=True)
    assert planned.order_step(ctx, "discovery_set").result == {"skipped": "revision"}  # type: ignore[arg-type,union-attr]
    assert planned.lines({"skipped": "revision"}) == [] and planned.reply_lines({"skipped": "revision"}) == []
    assert planned.brief([]) == "" and planned.check_brief([]) == ""
    said = planned.check_brief([ALPHA])
    assert "Line 1: special interrogatories to ALPHA EXAMPLE CORP (the owner)." in said and "set_unclear" not in said


# -- the firm's answer to set_unclear reaches the plan (2026-12-13) ---------------------------------------
#
# Before: the plan's two steps read the original request only, so a request for form interrogatories only,
# once the firm answered which sets it wants, was asked again (index) or held order_sets_differ (order).

FORM_ONLY = "Please send form rogs to the driver, Alpha Example Corp."


def test_a_request_for_form_interrogatories_only_plans_the_form_and_asks_nothing(tmp_path: Path) -> None:
    """Since 2026-12-13 the form is a set this kind makes (documents/forms_step.py): planned, never asked about."""
    ctx = _Ctx(FORM_ONLY)
    ctx.tmp = tmp_path
    got = planned.index_step(ctx)  # type: ignore[arg-type]
    assert isinstance(got, Done) and got.result[planned.SETS_KEY] == [propounded.FROGS]
    assert not isinstance(got, Ask)


@pytest.mark.parametrize(
    ("answer", "sets"),
    [
        ("Special interrogatories and RFAs, thanks.", [SROGS, RFAS]),
        # Not built from: the answer in the firm's own abbreviations, production by its "RFPD" name.
        ("SROGs and RFPDs please", [SROGS, propounded.RFPS]),
    ],
)
def test_an_answered_set_unclear_goes_on_with_the_answered_sets(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, answer: str, sets: list[str]
) -> None:
    ctx = _Ctx(FORM_ONLY, answer=answer)
    ctx.tmp = tmp_path
    got = planned.index_step(ctx)  # type: ignore[arg-type]
    assert isinstance(got, Done), got
    assert got.result[planned.SETS_KEY] == sets
    # The planner reads the firm's answer with the request, so it can plan those sets.
    assert answer in got.result["request"] and answer.encode() in ctx.kept["request.txt"]
    ctx.results[planned.INDEX] = got.result
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index: Done(_order(*sets)))
    assert isinstance(planned.order_step(ctx, "discovery_set"), Done)  # type: ignore[arg-type]
    # An order that plans other sets than the answered ones is still held.
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index: Done(_order(SROGS)))
    held = planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]
    assert isinstance(held, NeedHelp) and held.stop_code == planned.SETS_DIFFER


def test_an_index_kept_before_the_sets_were_recorded_reads_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _Ctx("Special interrogatories to Alpha, please.")
    ctx.results[planned.INDEX] = {"request": "kept by an earlier release"}
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index: Done(_order(SROGS)))
    assert isinstance(planned.order_step(ctx, "discovery_set"), Done)  # type: ignore[arg-type]
