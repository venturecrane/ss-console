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

    checkpoint: Any = None

    def save(self, value: Any) -> None:
        self.checkpoint = value

    def saved(self) -> Any:
        return self.checkpoint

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
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index, answer=None: Done(_order(SROGS)))
    held = planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]
    assert isinstance(held, NeedHelp) and held.stop_code == planned.SETS_DIFFER
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index, answer=None: Done(_order(SROGS, RFAS)))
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
    # The request mentions the form: who wants it is the planner's quoted read (here: nobody, as the answer
    # names other sets), checked by code, never "mention = choice".
    refused = {"for": [], "for_quote": None, "not_for": "all", "not_for_quote": "send form rogs"}
    monkeypatch.setattr(
        planned.work_order, "read", lambda c, kind, index, answer=None: Done({**_order(*sets), "form_read": refused})
    )
    assert isinstance(planned.order_step(ctx, "discovery_set"), Done)  # type: ignore[arg-type]
    # An order that plans other sets than the answered ones is still held.
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index, answer=None: Done(_order(SROGS)))
    held = planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]
    assert isinstance(held, NeedHelp) and held.stop_code == planned.SETS_DIFFER


def test_an_index_kept_before_the_sets_were_recorded_reads_the_request(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _Ctx("Special interrogatories to Alpha, please.")
    ctx.results[planned.INDEX] = {"request": "kept by an earlier release"}
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index, answer=None: Done(_order(SROGS)))
    assert isinstance(planned.order_step(ctx, "discovery_set"), Done)  # type: ignore[arg-type]


# -- a mentioned form: the planner's quoted per-party read decides, checked by code (second review of #4611) ----

TWO = [{"id": "p1", "name_as_printed": "SMITH, PAT"}, {"id": "p2", "name_as_printed": "ACME EXAMPLE INC"}]


def _two(form: dict[str, Any] | None, *sets: str) -> dict[str, Any]:
    made = {"ending": "planned", "parties": [{**p, "role": None} for p in TWO],
            "lines": [{"n": i, "kind": "discovery_set", "matter": "M-7", "to_party": p["id"], "set_type": s}
                      for i, (p, s) in enumerate(((p, s) for p in TWO for s in sets), 1)]}  # fmt: skip
    made["form_read"] = form
    return made


def _plan(monkeypatch: pytest.MonkeyPatch, ask: str, made: dict[str, Any], answer: str | None = None) -> Any:
    ctx = _Ctx(ask, answer=answer)
    ctx.results[planned.INDEX] = {"request": ask, planned.DEFAULT_KEY: list(propounded.default_sets(True))}
    ctx.keep = lambda name, data: {"name": name, "sha256": "0" * 64}  # type: ignore[method-assign]
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index, answer=None: Done(made))
    return planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]


def _types(got: Any) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for ln in got.result["lines"]:
        out.setdefault(ln["to_party"], []).append(ln["set_type"])
    return out


W = list(propounded.WORD_SETS)


def test_a_split_request_gives_the_form_to_one_party_only_by_the_planners_quotes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ask = "Discovery to both. Form interrogatories are not needed for Smith but please do them for Acme."
    form = {"for": ["Acme Example Inc"], "for_quote": "please do them for Acme", "not_for": ["Smith"],
            "not_for_quote": "Form interrogatories are not needed for Smith"}  # fmt: skip
    got = _plan(monkeypatch, ask, _two(form, *W, propounded.FROGS))
    assert isinstance(got, Ask)  # "please do them for Acme" never mentions the form: not a quote that counts
    form["for_quote"] = "Form interrogatories are not needed for Smith but please do them for Acme"
    form["not_for_quote"] = form["for_quote"]
    got = _plan(monkeypatch, ask, _two(form, *W, propounded.FROGS))
    assert isinstance(got, Done) and _types(got) == {"p1": W, "p2": [*W, propounded.FROGS]}
    assert got.result[planned.FORM_ASKED_KEY] is True
    assert [ln["n"] for ln in got.result["lines"]] == list(range(1, 8))  # renumbered by code


@pytest.mark.parametrize(
    ("ask", "form", "why"),
    [
        ("Send discovery to both but no form rogs.", None, "no read of the form at all"),
        (
            "Send discovery to both but no form rogs.",
            {"for": [], "not_for": "all", "not_for_quote": "keep it short"},
            "a quote not in the request",
        ),
        ("FROGs to Smith, please.", {"for": ["Smith"], "for_quote": "FROGs to Smith"}, "Acme in neither list"),
        (
            "FROGs to everyone.",
            {"for": "all", "for_quote": "FROGs to everyone", "not_for": ["Acme"], "not_for_quote": "FROGs to everyone"},
            "Acme in both lists",
        ),
    ],
)
def test_a_mentioned_form_whose_read_is_not_clear_asks_the_firm(
    monkeypatch: pytest.MonkeyPatch, ask: str, form: dict[str, Any] | None, why: str
) -> None:
    got = _plan(monkeypatch, ask, _two(form, *W, propounded.FROGS))
    assert isinstance(got, Ask) and got.question_code == planned.NO_SET, why


def test_a_refused_form_is_never_planned_and_the_default_word_sets_go_out(monkeypatch: pytest.MonkeyPatch) -> None:
    ask = "Send discovery to both but no form rogs."
    form = {"for": [], "for_quote": None, "not_for": "all", "not_for_quote": "no form rogs"}
    got = _plan(monkeypatch, ask, _two(form, *W))
    assert isinstance(got, Done) and _types(got) == {"p1": W, "p2": W}
    assert got.result[planned.FORM_ASKED_KEY] is False
    # A planner that adds Word sets the request cannot mean (only two of the three, named nowhere) is held.
    held = _plan(monkeypatch, ask, _two(form, *W[:2]))
    assert isinstance(held, NeedHelp) and held.stop_code == planned.SETS_DIFFER


# -- the firm's answer is read the same way: the planner's quoted read of request and answer (review 3) -------

ASK_BOTH = "Discovery to Smith and Acme, and FROGs."
F = propounded.FROGS


@pytest.mark.parametrize(
    ("answer", "sets", "form", "types"),
    [
        # The coordinator's three.
        ("Just RFAs, no FROGs.", [propounded.RFAS],
         {"for": [], "not_for": "all", "not_for_quote": "no FROGs"},
         {"p1": [propounded.RFAS], "p2": [propounded.RFAS]}),
        ("Yes, the form rogs too.", [*W, F],
         {"for": "all", "for_quote": "the form rogs too", "not_for": []},
         {"p1": [*W, F], "p2": [*W, F]}),
        ("Form rogs for the driver only.", [*W, F],
         {"for": ["Smith"], "for_quote": "Form rogs for the driver only", "not_for": ["Acme"],
          "not_for_quote": "Form rogs for the driver only"},
         {"p1": [*W, F], "p2": W}),
        # Variations of our own.
        ("Skip the FROGs, the rest is fine.", W,
         {"for": [], "not_for": "all", "not_for_quote": "Skip the FROGs"}, {"p1": W, "p2": W}),
        ("FROGs to Acme, not Smith.", [*W, F],
         {"for": ["Acme"], "for_quote": "FROGs to Acme, not Smith", "not_for": ["Smith"],
          "not_for_quote": "FROGs to Acme, not Smith"}, {"p1": W, "p2": [*W, F]}),
        ("Only special rogs, and form interrogatories for both.", [propounded.SROGS, F],
         {"for": "all", "for_quote": "form interrogatories for both", "not_for": []},
         {"p1": [propounded.SROGS, F], "p2": [propounded.SROGS, F]}),
    ],
)  # fmt: skip
def test_the_firms_answer_is_read_by_the_same_quoted_read_never_mention_as_choice(
    monkeypatch: pytest.MonkeyPatch, answer: str, sets: list[str], form: dict[str, Any], types: dict[str, list[str]]
) -> None:
    got = _plan(monkeypatch, ASK_BOTH, _two(form, *sets), answer=answer)
    assert isinstance(got, Done), got
    assert _types(got) == types


def test_an_answer_the_read_cannot_settle_asks_once_more_then_holds(monkeypatch: pytest.MonkeyPatch) -> None:
    """Never a guess: the fixed question once, once more on an unsettled answer, then a declared hold."""
    ctx = _Ctx(ASK_BOTH)
    ctx.results[planned.INDEX] = {"request": ASK_BOTH, planned.DEFAULT_KEY: list(propounded.default_sets(True))}
    ctx.keep = lambda name, data: {"name": name, "sha256": "0" * 64}  # type: ignore[method-assign]
    vague = {"for": ["Smith"], "for_quote": "FROGs"}  # Acme in neither list
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index, answer=None: Done(_two(vague, *W, F)))
    first = planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]
    assert isinstance(first, Ask) and first.question_code == planned.NO_SET
    ctx.answered = "Whatever you think."
    again = planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]
    assert isinstance(again, Ask)
    ctx.answered = "Same as before."
    held = planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]
    assert isinstance(held, NeedHelp) and held.stop_code == planned.STILL_UNCLEAR


def test_the_answer_is_set_beside_the_request_the_planner_reads(monkeypatch: pytest.MonkeyPatch) -> None:
    from packs.law_ca.work_order import job as work_order

    ctx = _Ctx(ASK_BOTH)
    planned_index = {"request": ASK_BOTH, "request_sha256": "x"}
    kept = work_order.with_answer(ctx, planned_index, "Just RFAs, no FROGs.")  # type: ignore[arg-type]
    assert kept["request"].endswith(f"{work_order.ANSWER_HEAD}\nJust RFAs, no FROGs.")
    assert ctx.kept["request.txt"] == kept["request"].encode()
    assert work_order.with_answer(ctx, kept, "again") is kept  # an answer already beside it: not added twice
