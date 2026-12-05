"""The firm's rules checked once more after drafting (``drafting/rulebook/check.py``).

Invented rules, an invented book and invented responses; the model's answers
stood in by stage. The three shapes are the 12-04 hand rebuild's misses, with
every value invented: a rule the grid did not read onto one response (code
adds the firm's objection), a rule whose action no code makes (named), and a
rule code makes only in part (made, and still named).
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from jobs import firm_wording
from jobs.drafting import endings, outcome
from jobs.drafting.paper import target as tg
from jobs.drafting.rulebook import book as book_mod, check, grid, hook, left_notes, reading, rewrite, stage
from jobs.drafting.rulebook.types import StageDoc, StageJob

from test_drafting_rulebook import BOOK_ROWS, MD
from test_drafting_rulebook_stage import PRIV

#: R15's shape: the grid reads the rule onto request 1 only; request 2 is the miss.
WAGE = {"rule_id": "w1", "doc_kinds": ["discovery_response"],
        "text": "When a request asks for scene or billing records, add the privacy objection."}  # fmt: skip
WAGE_READ = {"rules": [{"rule": "w1", "clauses": [{"quote": "add the privacy objection", "standing": True,
                                                   "act": "add_objection", "doc_types": ["rfp_response"],
                                                   "keys": ["privacy"], "grounds": ["privacy"]}]}]}  # fmt: skip
WAGE_GRID = {"items": [{"item": "1", "marks": "Y", "cells": {"1": {"state": "apply", "keys": ["privacy"]}}},
                       {"item": "2", "marks": "N"}]}  # fmt: skip
#: R22's shape: an action no code makes.
ONLY = {"rule_id": "o2", "doc_kinds": ["discovery_response"],
        "text": "Give only what each request asks; never add documents it does not ask for."}  # fmt: skip
ONLY_READ = {"rules": [{"rule": "o2", "clauses": [{"quote": "Give only what each request asks", "standing": True,
                                                   "act": "other", "doc_types": ["rfp_response"]}]}]}  # fmt: skip
#: R03's shape: code makes one clause (the objection), not the other ("no other objection").
PART = {"rule_id": "p3", "doc_kinds": ["discovery_response"],
        "text": "On billing requests add the privacy objection and make no other objection."}  # fmt: skip
PART_READ = {"rules": [{"rule": "p3", "clauses": [
    {"quote": "add the privacy objection", "standing": True, "act": "add_objection",
     "doc_types": ["rfp_response"], "keys": ["privacy"], "grounds": ["privacy"]},
    {"quote": "make no other objection", "standing": True, "act": "other", "doc_types": ["rfp_response"]}]}]}  # fmt: skip
NO_GRID = {"items": [{"item": "1", "marks": "N"}, {"item": "2", "marks": "N"}]}


def _firm(after=("revise",)) -> SimpleNamespace:
    pb = {"path": "phrase-book.json", "stages": ["revise", "first_draft"]}
    if after is not None:
        pb["check_after"] = list(after)
    return SimpleNamespace(data={"phrase_book": pb}, read=lambda path: json.dumps(BOOK_ROWS),
                           model=lambda role: f"invented-{role}")  # fmt: skip


class Model:
    """The model's answers by stage, in turn when a list; each call recorded."""

    def __init__(self, **answers) -> None:
        #: A rewrite the test does not answer is refused (no JSON): the response stays as code left it.
        self.answers = {rewrite.STAGE: "no answer", **answers}
        self.calls: list[tuple[str, str]] = []

    def __call__(self, stage_name, system, user, max_tokens):
        self.calls.append((stage_name, user))
        got = self.answers[stage_name]
        if isinstance(got, list):
            got = got.pop(0)
        return got if isinstance(got, str) else json.dumps(got)

    def stages(self) -> list[str]:
        return [s for s, _ in self.calls]


def _job(tmp_path: Path, ask, rules, after=("revise",), mode="revise") -> StageJob:
    tmp_path.mkdir(parents=True, exist_ok=True)
    (tmp_path / firm_wording.FILE).write_text(json.dumps({"rules": rules}), encoding="utf-8")
    return StageJob(data=tmp_path, firm=_firm(after), ask=ask, log=print, request_text="invented", mode=mode)


def _doc(**kw) -> StageDoc:
    return StageDoc(key="00", md=MD, doc_type="requests_for_production", hint="requests_for_production", **kw)


def _verdict(*rows) -> dict:
    return {"rules": [{"rule": n, "met": "no" if items else "yes", "responses": list(items)} for n, items in rows]}


def _response(md: str, n: str) -> str:
    return md.split(f"RESPONSE TO REQUEST FOR PRODUCTION NO. {n}:")[1].split("REQUEST FOR PRODUCTION NO.")[0]


def test_a_rule_the_grid_missed_on_one_response_is_added_there_by_code(tmp_path):
    """R15's shape: the check finds the rule unmet on response 2; code adds the
    firm's own objection there, and nothing is left."""
    model = Model(**{reading.STAGE: WAGE_READ, grid.STAGE: WAGE_GRID, check.STAGE: _verdict((1, ["No. 2"]))})
    res = stage.run(_job(tmp_path, model, [WAGE]), _doc())
    assert model.stages() == [reading.STAGE, grid.STAGE, check.STAGE]
    assert PRIV in _response(res.md, "1") and PRIV in _response(res.md, "2")
    assert [(a.source, a.item) for a in res.applied] == [("rule:w1", "1"), ("rule:w1", "2")]
    assert res.left == ()
    assert "Response 2: the firm's objection added, by rule w1." in res.notes
    kept = json.loads((tmp_path / stage.DIR / "check-00.json").read_text())
    assert kept == {"asked": ["w1"], "unmet": [["w1", "2"]], "made": [["w1", "2"]], "rewritten": []}
    again = Model()
    assert stage.run(_job(tmp_path, again, [WAGE]), _doc()).md == res.md and again.calls == []  # kept: $0


def test_a_rule_no_code_makes_is_named_on_each_response_it_is_not_met_on(tmp_path):
    """R22's shape: nothing for code to make, so the stage asks no grid; the
    check finds it unmet twice and the notes name the rule by its own words."""
    model = Model(**{reading.STAGE: ONLY_READ, check.STAGE: _verdict((1, ["1", "2"]))})
    res = stage.run(_job(tmp_path, model, [ONLY]), _doc())
    assert model.stages() == [reading.STAGE, check.STAGE, rewrite.STAGE, rewrite.STAGE]
    assert res.md == MD
    assert [(x.source, x.item, x.reason) for x in res.left] == [
        ("rule:o2", "1", check.UNMET),
        ("rule:o2", "2", check.UNMET),
    ]
    assert res.notes == (
        "Responses 1, 2: the firm's rule \"Give only what each request asks; never add documents it does not ask "
        'for." was checked after drafting and is still not met.',
    )
    assert (
        left_notes.mark([("00", x.item, x.reason, x.source) for x in res.left])
        == "rule_unmet_checked: rule_unmet_checked 2"
    )


def test_a_rule_code_makes_only_in_part_is_made_and_still_named(tmp_path):
    """R03's shape: the objection is code's to add, "no other objection" is
    not; the objection goes in on the response it was missing from, and the
    rule is named on both, never called met."""
    model = Model(**{reading.STAGE: PART_READ, grid.STAGE: NO_GRID, check.STAGE: _verdict((1, ["1", "2"]))})
    res = stage.run(_job(tmp_path, model, [PART]), _doc())
    assert PRIV in _response(res.md, "1") and PRIV in _response(res.md, "2")
    assert {(x.item, x.reason) for x in res.left} == {("1", check.UNMET), ("2", check.UNMET)}
    assert [(a.source, a.item) for a in res.applied] == [("rule:p3", "1"), ("rule:p3", "2")]


ONE = (
    "Responding Party objects to this Request on the ground that it is overbroad. Without waiving said objections, "
    "Responding Party responds as follows: Responding Party will produce the photographs of the scene."
)
TWO = "Responding Party will produce the bills from Invented Clinic."


def test_a_rule_still_unmet_is_rewritten_once_per_response_and_kept_when_checked_met(tmp_path):
    """R22's shape, fixed: one rewrite per response, the same check asked again
    over the rewritten responses finds the rule met, and nothing is left."""
    model = Model(**{reading.STAGE: ONLY_READ, rewrite.STAGE: [{"text": ONE}, {"text": TWO}],
                     check.STAGE: [_verdict((1, ["1", "2"])), _verdict((1, []))]})  # fmt: skip
    res = stage.run(_job(tmp_path, model, [ONLY]), _doc())
    assert model.stages() == [reading.STAGE, check.STAGE, rewrite.STAGE, rewrite.STAGE, check.STAGE]
    assert "=== REQUEST 1 ===" in model.calls[-1][1] and "=== REQUEST 2 ===" in model.calls[-1][1]
    assert _response(res.md, "1").strip() == ONE and _response(res.md, "2").strip().startswith(TWO + "\n")
    assert tg.changed(MD, res.md, "requests_for_production") == (["1", "2"], False)
    assert res.left == ()
    assert res.notes == tuple(f"Response {n}: rewritten to follow the firm's rules, then checked again." for n in "12")
    kept = json.loads((tmp_path / stage.DIR / "check-00.json").read_text())
    assert kept["rewritten"] == ["1", "2"]
    again = Model()
    assert stage.run(_job(tmp_path, again, [ONLY]), _doc()).md == res.md and again.calls == []  # kept: $0


def test_a_rewrite_the_check_still_finds_unmet_is_dropped_and_the_rule_named(tmp_path):
    model = Model(**{reading.STAGE: ONLY_READ, rewrite.STAGE: [{"text": ONE}, {"text": TWO}],
                     check.STAGE: [_verdict((1, ["1", "2"])), _verdict((1, ["2"]))]})  # fmt: skip
    res = stage.run(_job(tmp_path, model, [ONLY]), _doc())
    assert _response(res.md, "1").strip() == ONE and _response(res.md, "2") == _response(MD, "2")
    assert [(x.item, x.reason) for x in res.left] == [("2", check.UNMET)]


def test_a_refused_recheck_keeps_no_rewrite(tmp_path):
    model = Model(**{reading.STAGE: ONLY_READ, rewrite.STAGE: [{"text": ONE}, {"text": TWO}],
                     check.STAGE: [_verdict((1, ["1", "2"])), "{}", "{}"]})  # fmt: skip
    res = stage.run(_job(tmp_path, model, [ONLY]), _doc())
    assert res.md == MD and sorted(x.item for x in res.left) == ["1", "2"]


def test_a_rule_code_makes_in_part_is_finished_by_a_rewrite_that_keeps_codes_sentence(tmp_path):
    """R03's shape, fixed: code adds the firm's objection; the rewrite cuts the
    other objection ("no other objection") and keeps the one code added. A
    rewrite that drops code's sentence is refused before any check."""
    one = f"{PRIV} Without waiving said objections, Responding Party responds as follows: Responding Party will produce all documents, which can be found at Exhibit A."
    model = Model(**{reading.STAGE: PART_READ, grid.STAGE: NO_GRID, rewrite.STAGE: [{"text": one}, {"text": TWO}],
                     check.STAGE: [_verdict((1, ["1", "2"])), _verdict((1, []))]})  # fmt: skip
    res = stage.run(_job(tmp_path, model, [PART]), _doc())
    assert "overbroad" not in _response(res.md, "1") and PRIV in _response(res.md, "1")
    assert PRIV in _response(res.md, "2")  # the rewrite of 2 dropped it: refused
    assert [(x.item, x.reason) for x in res.left] == [("2", check.UNMET)]
    assert "=== REQUEST 2 ===" not in model.calls[-1][1]  # only the kept rewrite is checked again


@pytest.mark.parametrize(
    "text, why",
    [
        (TWO + " Produced within 30 days.", "adds the number 30"),
        (TWO + " {{EXHIBIT}}", "changes a {{...}} marker"),
        ("RESPONSE TO REQUEST FOR PRODUCTION NO. 1:\n\n" + TWO, "does not read back"),
    ],
)
def test_the_rewrite_guards(text, why):
    new = rewrite.splice(MD, "requests_for_production", "2", text)
    assert new is not None
    assert any(p.startswith(why) for p in rewrite.problems(MD, new, "requests_for_production", "2", []))


def test_a_clean_rewrite_passes_the_guards():
    new = rewrite.splice(MD, "requests_for_production", "2", TWO)
    assert new is not None and rewrite.problems(MD, new, "requests_for_production", "2", []) == []


def test_every_rule_met_changes_nothing(tmp_path):
    model = Model(**{reading.STAGE: ONLY_READ, check.STAGE: _verdict((1, []))})
    res = stage.run(_job(tmp_path, model, [ONLY]), _doc())
    assert res.md == MD and res.left == () and res.notes == ()


def test_a_rule_code_wholly_makes_is_never_asked(tmp_path):
    """A rule whose clauses are all decided by code (``always``, by book key)
    was made and rechecked by the stage: the reader is not asked about it."""
    rule = {
        "rule_id": "a1",
        "doc_kinds": ["discovery_response"],
        "text": "On every production response add the privacy objection.",
    }
    read = {"rules": [{"rule": "a1", "clauses": [{"quote": "add the privacy objection", "standing": True,
                                                  "act": "add_objection", "doc_types": ["rfp_response"],
                                                  "keys": ["privacy"], "grounds": ["privacy"], "when": "always"}]}]}  # fmt: skip
    model = Model(**{reading.STAGE: read})
    res = stage.run(_job(tmp_path, model, [rule]), _doc())
    assert model.stages() == [reading.STAGE]
    assert PRIV in _response(res.md, "2")


@pytest.mark.parametrize("kind", ["layout", "exhibits", "none"])
def test_a_rule_another_part_applies_is_never_asked(tmp_path, kind):
    model = Model(**{reading.STAGE: ONLY_READ})
    res = stage.run(_job(tmp_path, model, [{**ONLY, "kind": kind}]), _doc())
    assert model.stages() == [reading.STAGE] and res.md == MD and res.left == ()


@pytest.mark.parametrize(
    "bad",
    [
        "not json",
        {"rules": []},
        {"rules": [{"rule": 1, "met": "no", "responses": []}]},
        {"rules": [{"rule": 1, "met": "yes", "responses": ["2"]}]},
        {"rules": [{"rule": 1, "met": "no", "responses": ["9"]}]},
        {"rules": [{"rule": 1, "met": "no", "responses": ["1"]}, {"rule": 1, "met": "yes"}]},
        {"rules": [{"rule": 2, "met": "yes"}]},
        {"rules": [{"rule": 1, "met": "maybe"}]},
    ],
)
def test_an_answer_code_refuses_is_asked_once_more_then_left_unchecked_and_named(tmp_path, bad):
    model = Model(**{reading.STAGE: ONLY_READ, check.STAGE: [bad, bad]})
    res = stage.run(_job(tmp_path, model, [ONLY]), _doc())
    assert model.stages() == [reading.STAGE, check.STAGE, check.STAGE]
    assert "YOUR LAST ANSWER WAS REFUSED BY CODE" in model.calls[-1][1]
    assert res.md == MD and [(x.item, x.reason) for x in res.left] == [("", check.UNCHECKED)]
    assert res.notes[-1].endswith("was not confirmed on this document; the check after drafting could not be read.")
    assert (tmp_path / "rulebook" / "refused-00-check.json").is_file()


def test_a_refused_answer_corrected_on_the_second_ask_stands(tmp_path):
    model = Model(**{reading.STAGE: ONLY_READ, check.STAGE: ["{}", _verdict((1, ["2"]))]})
    res = stage.run(_job(tmp_path, model, [ONLY]), _doc())
    assert [(x.item, x.reason) for x in res.left] == [("2", check.UNMET)]


def test_answers_read_with_its_own_numbering_and_yes_no_forms(tmp_path):
    answer = {"rules": [{"rule": "1", "met": False, "responses": [2, "Request No. 1"]}]}
    model = Model(**{reading.STAGE: ONLY_READ, check.STAGE: answer})
    res = stage.run(_job(tmp_path, model, [ONLY]), _doc())
    assert sorted(x.item for x in res.left) == ["1", "2"]


def test_off_by_default_asks_nothing_more(tmp_path):
    """No ``check_after``: the stage is today's, byte for byte, and asks no check."""
    model = Model(**{reading.STAGE: WAGE_READ, grid.STAGE: WAGE_GRID})
    res = stage.run(_job(tmp_path, model, [WAGE], after=None), _doc())
    assert model.stages() == [reading.STAGE, grid.STAGE]
    assert PRIV not in _response(res.md, "2")
    assert not (tmp_path / stage.DIR / "check-00.json").exists()


def test_on_for_revisions_only_leaves_a_first_draft_unchecked(tmp_path):
    model = Model(**{reading.STAGE: ONLY_READ})
    res = stage.run(_job(tmp_path, model, [ONLY], after=("revise",), mode="first_draft"), _doc())
    assert model.stages() == [reading.STAGE] and res.left == ()


def test_a_check_only_document_is_never_written(tmp_path):
    """``StageDoc.fix`` false: what code could add is named instead."""
    model = Model(**{reading.STAGE: WAGE_READ, grid.STAGE: WAGE_GRID, check.STAGE: _verdict((1, ["2"]))})
    res = stage.run(_job(tmp_path, model, [WAGE]), _doc(fix=False))
    assert PRIV not in _response(res.md, "2")
    assert [(x.item, x.reason) for x in res.left] == [("2", check.UNMET)]


def test_a_first_draft_gate_carries_the_rows_into_the_delivered_reason(tmp_path):
    """The first-draft gate keeps the check's rows like any firm-rule row, so
    the delivered reason leads with the code and the hourly triage names it."""
    model = Model(**{reading.STAGE: ONLY_READ, check.STAGE: _verdict((1, ["1"]))})
    job = _job(tmp_path, model, [ONLY], after=("first_draft",), mode="first_draft")
    run = SimpleNamespace(firm=job.firm, data=tmp_path, _ask=lambda model_name: model, log=print, cls="rfp",
                          job=SimpleNamespace(request_text="invented"))  # fmt: skip
    unit = SimpleNamespace(key="u1", variant="requests_for_production")
    out = hook.at_gate(run, unit, MD)
    assert "was checked after drafting and is still not met" in out
    reason = left_notes.reason(left_notes.kept(tmp_path), None)
    assert reason == "rule_unmet_checked: rule_unmet_checked 1"


def test_the_plan_counts_the_check_when_on(tmp_path):
    on = _job(tmp_path / "on", None, [ONLY])
    off = _job(tmp_path / "off", None, [ONLY], after=None)
    assert stage.plan_chars(on, [_doc()]) - stage.plan_chars(off, [_doc()]) >= (check.ROUNDS + 2) * len(MD)


def test_the_setting_is_validated():
    ok = {"path": "p.json", "stages": ["revise"], "check_after": ["revise"]}
    assert book_mod.validate(ok) == [] and book_mod.check_after({"phrase_book": ok}) == ("revise",)
    assert book_mod.validate({**ok, "check_after": ["first_draft"]})  # a stage not switched on
    assert book_mod.validate({**ok, "check_after": []})
    assert book_mod.validate({**ok, "check_after": ["revise", "revise"]})
    assert book_mod.validate({**ok, "other": 1})
    assert book_mod.check_after({"phrase_book": {"path": "p.json", "stages": ["revise"]}}) == ()


def test_the_codes_are_in_every_table():
    for code in (check.UNMET, check.UNCHECKED):
        assert code in outcome.REASON_CODES
        assert endings.ENDINGS[code].owner == "smd" and code in endings.SILENT_DELIVERED
        assert code in left_notes.DEFECTS and code in left_notes.CODES
