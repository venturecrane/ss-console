"""The planned document kind's own code (packs/law_ca/documents/planned.py), with invented parties.

Each document is named for its line's party and role and never shares a name; every line has exactly one
document; the order's lines are the one decision of which sets each party gets (documents/sets_decided.py),
each with its source, and a party with none is not covered; the kind asks its one question once, then holds;
and a kind with no plan is untouched.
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
    assert planned.file_name("Set.docx", odd, set()) == "Set - BETA EXAMPLE - LLC.docx"
    # A trade name's "d/b/a" is never read as folders: one home for a file name's parts (records_contract.file_names).
    dba = planned.Line(5, RFAS, "ROE d/b/a ROE HAULING", None)
    assert (
        planned.file_name("Requests for Admission.docx", dba, set())
        == "Requests for Admission - ROE d-b-a ROE HAULING.docx"
    )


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


def test_a_revision_plans_nothing_and_has_no_plan() -> None:
    ctx = _Ctx("Shorten request 4.", revise=True)
    assert planned.order_step(ctx, "discovery_set").result == {"skipped": "revision"}  # type: ignore[arg-type,union-attr]
    assert planned.lines({"skipped": "revision"}) == [] and planned.reply_lines({"skipped": "revision"}) == []
    assert planned.brief([]) == "" and planned.check_brief([]) == ""
    said = planned.check_brief([ALPHA])
    assert "Line 1: special interrogatories to ALPHA EXAMPLE CORP (the owner)." in said and "set_unclear" not in said


TWO = [{"id": "p1", "name_as_printed": "SMITH, PAT", "role": None},
       {"id": "p2", "name_as_printed": "ACME EXAMPLE INC", "role": None}]  # fmt: skip
F = propounded.FROGS
W = list(propounded.WORD_SETS)


def _made(read: dict[str, Any] | None, parties: list[dict[str, Any]] = TWO, **more: Any) -> dict[str, Any]:
    """An order as records_contract.order builds it on a v4 read: its parties, no lines (the kind decides them)."""
    return {"ending": "planned" if len(parties) > 1 else "not_planned", "parties": [dict(p) for p in parties],
            "lines": [], "excluded": [], "read": read, **more}  # fmt: skip


def _ctx(ask: str, answer: str | None = None, ready: bool = False) -> _Ctx:
    ctx = _Ctx(ask, answer=answer)
    ctx.results[planned.INDEX] = {"request": ask, planned.DEFAULT_KEY: list(propounded.default_sets(ready))}
    ctx.keep = lambda name, data: {"name": name, "sha256": "0" * 64}  # type: ignore[method-assign]
    return ctx


def _plan(monkeypatch: pytest.MonkeyPatch, ctx: _Ctx, made: dict[str, Any]) -> Any:
    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index, answer=None: Done(made))
    return planned.order_step(ctx, "discovery_set")  # type: ignore[arg-type]


def _types(got: Any) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for ln in got.result["lines"]:
        out.setdefault(ln["to_party"], []).append(ln["set_type"])
    return out


def _s(
    set_type: str, for_: Any = None, quote: str | None = None, not_for: Any = None, nq: str | None = None
) -> dict[str, Any]:
    return {"set_type": set_type, "for": for_, "for_quote": quote, "not_for": not_for, "not_for_quote": nq}


def test_the_lines_are_the_decision_each_with_its_source_and_a_party_with_none_is_not_covered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ask = "RFAs to Smith only."
    got = _plan(monkeypatch, _ctx(ask), _made({"sets": [_s(RFAS, ["Smith"], "RFAs to Smith only")]}))
    assert isinstance(got, Done), got
    assert got.result["lines"] == [{"n": 1, "kind": "discovery_set", "matter": "M-7", "to_party": "p1",
                                    "set_type": RFAS, "source": "named"}]  # fmt: skip
    # Acme got nothing: never named in "This covers", listed as not requested.
    assert [p["id"] for p in got.result["parties"]] == ["p1"] and got.result["ending"] == "not_planned"
    assert planned.reply_lines(got.result) == [
        "This covers: 1. SMITH, PAT.",
        "Not covered: ACME EXAMPLE INC, because your request does not ask for them.",
    ]
    assert [ln.source for ln in planned.lines(got.result)] == ["named"]


def test_the_usual_sets_go_out_with_their_source_and_the_skipped_form_is_recorded(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ask = "Please propound discovery to both defendants."
    general = {"for": "all", "quote": "propound discovery to both defendants"}
    got = _plan(monkeypatch, _ctx(ask), _made({"sets": [], "general": general}))
    assert isinstance(got, Done) and _types(got) == {"p1": W, "p2": W}
    assert {ln["source"] for ln in got.result["lines"]} == {"general"}
    assert got.result[planned.FORM_SKIPPED_KEY] is True  # the library was not ready: the note says so
    ready = _plan(monkeypatch, _ctx(ask, ready=True), _made({"sets": [], "general": general}))
    assert _types(ready) == {"p1": [*W, F], "p2": [*W, F]} and ready.result[planned.FORM_SKIPPED_KEY] is False
    assert [ln["source"] for ln in ready.result["lines"] if ln["set_type"] == F] == ["default", "default"]


def test_the_index_asks_nothing_and_records_what_no_set_named_means(tmp_path: Path) -> None:
    """A request for the form only, or one that names no set, is indexed alike: the index decides no set."""
    for ask in ("Please send form rogs to the driver, Alpha Example Corp.", "Please handle the Alpha matter."):
        ctx = _Ctx(ask)
        ctx.tmp = tmp_path
        got = planned.index_step(ctx)  # type: ignore[arg-type]
        assert isinstance(got, Done) and got.result[planned.DEFAULT_KEY] == list(propounded.DEFAULT_SETS)
        assert "sets" not in got.result and planned.FORM_SKIPPED_KEY not in got.result


def test_one_question_then_a_declared_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    """Asked once; an answer that still settles nothing is the hold set_still_unclear, never a second question."""
    ask = "Send discovery to Smith and Acme. Don't forget the form rogs."
    read = {"sets": [_s(F, "all", "Don't forget the form rogs")], "general": {"for": "all", "quote": "Send discovery"}}
    ctx = _ctx(ask, ready=True)
    first = _plan(monkeypatch, ctx, _made(read))
    assert isinstance(first, Ask) and first.question_code == planned.NO_SET
    ctx.answered = "Whatever you think is best."
    held = _plan(monkeypatch, ctx, _made(read))
    assert isinstance(held, NeedHelp) and held.stop_code == planned.STILL_UNCLEAR
    assert planned.STILL_UNCLEAR in planned.NEEDS_SMD  # the seat ends it needs_smd, the firm is told nothing more
    ctx.answered = "Acme"  # a party-only answer settles the open set
    got = _plan(monkeypatch, ctx, _made(read))
    assert isinstance(got, Done) and _types(got) == {"p1": W, "p2": [*W, F]}
    assert [ln["source"] for ln in got.result["lines"] if ln["set_type"] == F] == ["answer"]


def test_a_scope_name_two_parties_share_asks_and_the_answer_says_which(monkeypatch: pytest.MonkeyPatch) -> None:
    smiths = [{"id": "p1", "name_as_printed": "JOHN SMITH", "role": None},
              {"id": "p2", "name_as_printed": "JOHN SMITH TRUCKING, INC.", "role": None}]  # fmt: skip
    ask = "RFAs to Smith."
    made = _made({"sets": [_s(RFAS, "all", "RFAs to Smith")]}, smiths, ambiguous=["Smith"])
    ctx = _ctx(ask)
    assert isinstance(_plan(monkeypatch, ctx, made), Ask)
    ctx.answered = "John Smith Trucking"
    got = _plan(monkeypatch, ctx, made)
    assert isinstance(got, Done) and _types(got) == {"p2": [RFAS]}
    assert planned.reply_lines(got.result)[-1].startswith("Not covered: JOHN SMITH,")


def test_an_answer_an_earlier_version_set_beside_the_indexed_request_is_cut_from_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from packs.law_ca.work_order import job as work_order

    ctx = _ctx("RFAs to Smith.", answer="Smith only")
    ctx.results[planned.INDEX]["request"] = f"RFAs to Smith.\n\n{work_order.ANSWER_HEAD}\nSmith only"
    got = _plan(monkeypatch, ctx, _made({"sets": [_s(RFAS, ["Smith"], "RFAs to Smith")]}))
    assert isinstance(got, Done) and _types(got) == {"p1": [RFAS]}


def test_an_order_of_more_lines_than_one_job_carries_is_held(monkeypatch: pytest.MonkeyPatch) -> None:
    many = [{"id": f"p{i}", "name_as_printed": f"PARTY{i} EXAMPLE", "role": None} for i in range(1, 12)]
    got = _plan(monkeypatch, _ctx("Discovery to all defendants."), _made({"sets": []}, many))
    assert isinstance(got, NeedHelp) and got.stop_code == planned.order.TOO_MANY_LINES


def test_the_answer_is_set_beside_the_request_the_planner_reads() -> None:
    from packs.law_ca.work_order import job as work_order

    ctx = _Ctx("Discovery to Smith and Acme, and FROGs.")
    planned_index = {"request": "Discovery to Smith and Acme, and FROGs.", "request_sha256": "x"}
    kept = work_order.with_answer(ctx, planned_index, "Just RFAs, no FROGs.")  # type: ignore[arg-type]
    assert kept["request"].endswith(f"{work_order.ANSWER_HEAD}\nJust RFAs, no FROGs.")
    assert ctx.kept["request.txt"] == kept["request"].encode()
    assert work_order.with_answer(ctx, kept, "again") is kept  # an answer already beside it: not added twice


def test_the_orders_own_lines_reach_the_filed_note() -> None:
    """S3: the Doe line, an unfiled dismissal's line and a machine-read name's line, each in the filed note."""
    import importlib.util

    from packs.law_ca.discovery import companion
    from packs.law_ca.work_order import page_read
    from records_contract import order_rules
    from packs.law_ca.wordxml import read_xml, text_of

    said = [order_rules.DOE_NOTE, order_rules.UNFILED_NOTE.format(name="LEE EXAMPLE"),
            page_read.MACHINE_NOTE.format(name="DANA EXAMPLE")]  # fmt: skip
    ctx = _Ctx("Discovery to every defendant.")
    ctx.results[planned.ORDER] = {"ending": "planned", "parties": [], "lines": [], "notes": said}
    noted = planned.order_notes(ctx)  # type: ignore[arg-type]
    assert [n["detail"] for n in noted] == said and {n["code"] for n in noted} == {planned.ORDER_NOTE}
    kind = Path(planned.__file__).resolve().parents[1] / "kinds" / "discovery_set" / "plugin.py"
    spec = importlib.util.spec_from_file_location("order_notes_discovery_set", kind)
    assert spec is not None and spec.loader is not None
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    text = text_of(read_xml(companion.docx(noted, plugin.JOB.notes, {})))
    assert all(line in text for line in said)
    ctx.results[planned.ORDER] = {"skipped": "revision"}
    assert planned.order_notes(ctx) == []  # type: ignore[arg-type]  # a revision has no plan of its own
