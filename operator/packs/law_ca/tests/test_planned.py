"""The planned document kind's own code (packs/law_ca/documents/planned.py), with invented parties.

Each document is named for its line's party and role and never shares a name; every line has exactly one
document; the order's lines are the one decision of which sets each party gets (documents/sets_decided.py),
each with its source, and a party with none is not covered; the kind asks its one question once, then holds;
and a kind with no plan is untouched.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.documents import planned, propounded, sets_decided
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
Decision = sets_decided.Decision


def _made(parties: list[dict[str, Any]] = TWO, **more: Any) -> dict[str, Any]:
    """An order as records_contract.order builds it on a v5 read: every eligible party, no lines (the kind
    decides them), the read's table carried."""
    return {"ending": "planned" if len(parties) > 1 else "not_planned", "parties": [dict(p) for p in parties],
            "lines": [], "excluded": [], "read": {"refs": [], "cells": [], "passing": []}, **more}  # fmt: skip


def _ctx(ask: str, answer: str | None = None, ready: bool = False) -> _Ctx:
    ctx = _Ctx(ask, answer=answer)
    ctx.results[planned.INDEX] = {"request": ask, "briefs": "v5",
                                  planned.DEFAULT_KEY: list(propounded.default_sets(ready))}  # fmt: skip
    return ctx


def _decided(made: dict[tuple[str, str], str], **more: Any) -> Any:
    """A decision as sets_decided ``settle`` gives it: the made cells with their sources and the agreed outcomes."""
    agreed = {k: f"made:{v}" for k, v in made.items()}
    return Decision(made=dict(made), agreed=agreed, **more)


def _plan(monkeypatch: pytest.MonkeyPatch, ctx: _Ctx, made: dict[str, Any], decided: Any) -> tuple[Any, list[Any]]:
    """The order step with the papers read and the two reads stood in: the step's outcome, and each call the
    step made to the two reads (its answer and whether no round one stands behind it)."""
    calls: list[Any] = []

    def decide_sets(
        c: Any, kind: str, m: Any, index: Any, defaults: Any, answer: Any = None, fresh: bool = False
    ) -> Any:
        calls.append({"answer": answer, "fresh": fresh, "defaults": tuple(defaults)})
        return decided

    monkeypatch.setattr(planned.work_order, "read", lambda c, kind, index: Done(made))
    monkeypatch.setattr(planned.work_order, "decide_sets", decide_sets)
    return planned.order_step(ctx, "discovery_set"), calls  # type: ignore[arg-type]


def _types(got: Any) -> dict[str, list[str]]:
    out: dict[str, list[str]] = {}
    for ln in got.result["lines"]:
        out.setdefault(ln["to_party"], []).append(ln["set_type"])
    return out


def test_the_lines_are_the_decision_each_with_its_source_and_a_party_with_none_is_not_covered(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    got, calls = _plan(monkeypatch, _ctx("RFAs to Smith only."), _made(), _decided({("p1", RFAS): "named"}))
    assert isinstance(got, Done), got
    assert got.result["lines"] == [{"n": 1, "kind": "discovery_set", "matter": "M-7", "to_party": "p1",
                                    "set_type": RFAS, "source": "named"}]  # fmt: skip
    # Acme got nothing: never named in "This covers", listed as not requested.
    assert [p["id"] for p in got.result["parties"]] == ["p1"] and got.result["ending"] == "not_planned"
    assert planned.reply_lines(got.result) == [
        "This covers: 1. SMITH, PAT.",
        "Not covered: ACME EXAMPLE INC, because your request does not ask for them.",
    ]
    assert calls == [{"answer": None, "fresh": False, "defaults": tuple(propounded.default_sets(False))}]


def test_the_usual_sets_go_out_and_the_skipped_form_is_recorded(monkeypatch: pytest.MonkeyPatch) -> None:
    usual = _decided({(p, st): "usual" for p in ("p1", "p2") for st in W})
    got, _ = _plan(monkeypatch, _ctx("Please propound discovery to both defendants."), _made(), usual)
    assert isinstance(got, Done) and _types(got) == {"p1": W, "p2": W}
    assert got.result[planned.FORM_SKIPPED_KEY] is True  # the library was not ready: the note says so
    ready = _decided({(p, st): "usual" for p in ("p1", "p2") for st in (*W, F)})
    got, _ = _plan(monkeypatch, _ctx("Please propound discovery to both.", ready=True), _made(), ready)
    assert _types(got) == {"p1": [*W, F], "p2": [*W, F]} and got.result[planned.FORM_SKIPPED_KEY] is False
    named = _decided({("p1", RFAS): "named"})
    got, _ = _plan(monkeypatch, _ctx("RFAs to Smith."), _made(), named)
    assert got.result[planned.FORM_SKIPPED_KEY] is False  # nothing usual was asked: no form was skipped


def test_the_index_asks_nothing_and_records_what_no_set_named_means(tmp_path: Path) -> None:
    """A request for the form only, or one that names no set, is indexed alike: the index decides no set."""
    for ask in ("Please send form rogs to the driver, Alpha Example Corp.", "Please handle the Alpha matter."):
        ctx = _Ctx(ask)
        ctx.tmp = tmp_path
        got = planned.index_step(ctx)  # type: ignore[arg-type]
        assert isinstance(got, Done) and got.result[planned.DEFAULT_KEY] == list(propounded.DEFAULT_SETS)
        assert got.result["briefs"] == "v5" and planned.FORM_SKIPPED_KEY not in got.result


def test_one_question_with_its_open_cells_kept_then_a_declared_hold(monkeypatch: pytest.MonkeyPatch) -> None:
    """Asked once, round one's agreed and open cells kept in order.json; the answer goes to the two answer reads
    (never the papers read again); an answer that still settles nothing is the hold set_still_unclear."""
    open_cell = frozenset({("p2", F)})
    unsettled = _decided({("p1", RFAS): "named"}, gaps=[sets_decided.Gap(F, "the reads disagree")], open=open_cell)
    monkeypatch.setattr(sets_decided, "stored", lambda d: {"frozen": ["p1"], "open": sorted(map(list, d.open))})
    ctx = _ctx("RFAs to Smith; FROGs maybe.")
    first, calls = _plan(monkeypatch, ctx, _made(), unsettled)
    assert isinstance(first, Ask) and first.question_code == planned.NO_SET
    kept = json.loads(ctx.kept["order.json"])
    assert kept["sets"] == {"frozen": ["p1"], "open": [["p2", F]]} and calls[-1]["answer"] is None
    ctx.answered = "Whatever you think is best."
    held, calls = _plan(monkeypatch, ctx, _made(), unsettled)
    assert isinstance(held, NeedHelp) and held.stop_code == planned.STILL_UNCLEAR
    assert calls == [{"answer": "Whatever you think is best.", "fresh": False,
                      "defaults": tuple(propounded.default_sets(False))}]  # fmt: skip
    assert planned.STILL_UNCLEAR in planned.NEEDS_SMD  # the seat ends it needs_smd, the firm is told nothing more
    ctx.answered = "FROGs to Acme too."
    got, _ = _plan(monkeypatch, ctx, _made(), _decided({("p1", RFAS): "named", ("p2", F): "answer"}))
    assert isinstance(got, Done) and _types(got) == {"p1": [RFAS], "p2": [F]}


def test_a_stated_count_the_decision_does_not_match_asks_once(monkeypatch: pytest.MonkeyPatch) -> None:
    """The papers read's quoted "both defendants" against a decision for one party: the firm is asked (the count
    is the kind's check now that the scope trims nobody); after its answer the count is not checked again."""
    one = _decided({("p1", RFAS): "named"})
    got, _ = _plan(monkeypatch, _ctx("RFAs to both defendants."), _made(stated_count=2), one)
    assert isinstance(got, Ask) and got.question_code == planned.NO_SET
    two = _decided({("p1", RFAS): "named", ("p2", RFAS): "named"})
    got, _ = _plan(monkeypatch, _ctx("RFAs to both defendants."), _made(stated_count=2), two)
    assert isinstance(got, Done)
    got, _ = _plan(monkeypatch, _ctx("RFAs to both defendants.", answer="Smith only."), _made(stated_count=2), one)
    assert isinstance(got, Done) and _types(got) == {"p1": [RFAS]}


def test_an_answer_an_earlier_version_set_beside_the_indexed_request_is_cut_from_the_request(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from packs.law_ca.work_order import job as work_order

    ctx = _ctx("RFAs to Smith.", answer="Smith only")
    ctx.results[planned.INDEX]["request"] = f"RFAs to Smith.\n\n{work_order.ANSWER_HEAD}\nSmith only"
    assert planned._request(ctx, ctx.results[planned.INDEX]) == "RFAs to Smith."  # type: ignore[arg-type]


def test_an_order_of_more_lines_than_one_job_carries_is_held(monkeypatch: pytest.MonkeyPatch) -> None:
    many = [{"id": f"p{i}", "name_as_printed": f"PARTY{i} EXAMPLE", "role": None} for i in range(1, 12)]
    every = _decided({(p["id"], st): "usual" for p in many for st in W})
    got, _ = _plan(monkeypatch, _ctx("Discovery to all defendants."), _made(many), every)
    assert isinstance(got, NeedHelp) and got.stop_code == planned.order.TOO_MANY_LINES


# -- the reply step (version 7): a reply in a delivered job's thread, read before anything else is paid ----------


def test_a_reply_new_request_takes_its_agreed_cells_as_the_order_with_no_second_sets_read(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The reply step's agreed cells name each party as the delivery's facts print it, under the facts' own ids
    (never the order's): each is matched to the one order party of that name, and nothing is read again."""
    cells = [{"party": "p9", "name": "Acme Example Inc.", "set": F, "outcome": "made:named"}]
    ctx = _ctx("Also prepare FROGs for Acme.")
    ctx.results[planned.REPLY] = {"route": planned.NEW_AND_REVISION, "cells": cells, "changes": [{"quote": "Fix"}]}
    got, calls = _plan(monkeypatch, ctx, _made(), _decided({("p1", RFAS): "named"}))
    assert isinstance(got, Done) and _types(got) == {"p2": [F]} and calls == []  # the two reads never ran
    assert [ln["source"] for ln in got.result["lines"]] == ["named"]
    assert planned.reply_lines(got.result)[-1].startswith("Not covered: SMITH, PAT,")


@pytest.mark.parametrize("name", ["ROE EXAMPLE LLC", "SMITH"])
def test_a_reply_cell_whose_party_is_no_one_or_two_of_the_order_asks_never_guesses(
    monkeypatch: pytest.MonkeyPatch, name: str
) -> None:
    """A variation the mapping was not built from: a party the order does not plan, or a name two of its parties
    share. The kind's one question, never a set dropped in silence or given to a guess."""
    smiths = [{"id": "p1", "name_as_printed": "SMITH, PAT", "role": None},
              {"id": "p2", "name_as_printed": "SMITH, LEE", "role": None}]  # fmt: skip
    ctx = _ctx("RFAs to him too.")
    ctx.results[planned.REPLY] = {"route": planned.NEW, "cells": [{"party": "p1", "name": name, "set": RFAS,
                                                                   "outcome": "made:named"}]}  # fmt: skip
    got, calls = _plan(monkeypatch, ctx, _made(smiths), _decided({("p1", RFAS): "named"}))
    assert isinstance(got, Ask) and got.question_code == planned.NO_SET and calls == []


def test_a_reply_whose_own_question_was_answered_reads_the_answer_with_every_cell_open(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ctx = _ctx("Prepare the other sets for him.", answer="RFAs to Acme.")
    ctx.results[planned.REPLY] = {"route": planned.NEW, "cells": None}
    got, calls = _plan(monkeypatch, ctx, _made(), _decided({("p2", RFAS): "answer"}))
    assert isinstance(got, Done) and calls[0]["fresh"] is True and calls[0]["answer"] == "RFAs to Acme."


class _ReplyCtx(_Ctx):
    def __init__(self, reply_of: str | None, answer: str | None = None) -> None:
        super().__init__("Fix RFA 5 please.", answer=answer)
        if reply_of:
            self.given["reply_of"] = reply_of


@pytest.mark.parametrize(
    ("route", "answer", "want"),
    [
        (planned.REVISION, None, "done"),
        (planned.NOT_A_REQUEST, None, "done"),
        (planned.NEW, None, "done"),
        (planned.NO_SET, None, "ask"),
        (planned.NO_SET, "RFAs to Acme.", "new"),
    ],
)
def test_the_reply_step_routes_and_asks_its_one_question_once(
    monkeypatch: pytest.MonkeyPatch, route: str, answer: str | None, want: str
) -> None:
    from packs.law_ca.documents import reply_read

    monkeypatch.setattr(reply_read, "decide", lambda ctx: {"route": route, "cells": [], "changes": []})
    got = planned.reply_step(_ReplyCtx("01HDELIVERED", answer))  # type: ignore[arg-type]
    if want == "ask":
        assert isinstance(got, Ask) and got.question_code == planned.NO_SET
    elif want == "new":
        assert isinstance(got, Done) and got.result["route"] == planned.NEW and got.result["cells"] is None
    else:
        assert isinstance(got, Done) and got.result["route"] == route
    no_reply = planned.reply_step(_ReplyCtx(None))  # type: ignore[arg-type]
    assert isinstance(no_reply, Done) and "route" not in no_reply.result


@pytest.mark.parametrize(("route", "ended"), [(planned.REVISION, True), (planned.NOT_A_REQUEST, True),
                                             (planned.NEW, False), (planned.NEW_AND_REVISION, False)])  # fmt: skip
def test_a_reply_that_asks_for_nothing_new_plans_drafts_and_files_nothing(route: str, ended: bool) -> None:
    """Every step after ``reply`` returns the skip for a change only or nothing asked: no library question, no
    pick, no papers read, nothing filed. FALSIFIER: drop the check in documents/job.py ``run_step`` and the
    library step reads the firm's library (this stand-in has none, so it raises)."""
    import importlib.util

    kind = Path(planned.__file__).resolve().parents[1] / "kinds" / "discovery_set" / "plugin.py"
    spec = importlib.util.spec_from_file_location("reply_discovery_set", kind)
    assert spec is not None and spec.loader is not None
    plugin = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(plugin)
    ctx = _ReplyCtx("01HDELIVERED")
    ctx.results[planned.REPLY] = {"route": route, "cells": None}
    ctx.should_pause = lambda: False  # type: ignore[attr-defined]
    assert planned.reply_ended(ctx) is ended  # type: ignore[arg-type]
    if ended:
        for step in ("library", "order_index", "order", "forms", "draft", "check", "file"):
            assert plugin.JOB.run_step(step, ctx).result == planned.REPLY_ENDED
    assert planned.reply_ended(_ReplyCtx(None)) is False  # type: ignore[arg-type]  # no reply step ran: not ended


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
