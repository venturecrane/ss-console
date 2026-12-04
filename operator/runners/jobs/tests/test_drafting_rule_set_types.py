"""A firm rule that names the set types it covers reaches exactly those sets
(the rule step, item 1, runner half), and a narrower restatement's ``aliases``
stop only the sets it covers (item 2, runner half).

The store writes ``set_types`` (optional; absent = every set) and, for a rule
that replaced another, ``aliases`` on each rule (``shared/wording_rules.py``).
The job freezes its rules once (``firm_wording.freeze``); every reader that
applies a rule to a document asks for that document's set type's rules
(``firm_wording.rules_for``). The examples are the spec's, invented: no id,
name or sentence here is a client's.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jobs import firm_wording, wording_rules_store
from jobs.drafting import finish, outcome, rules_uncoded, served
from jobs.drafting.forms import lane_hook
from jobs.drafting.rulebook import reading, stage
from jobs.drafting.rulebook.types import Clause
from test_drafting_revise_set import world
from test_drafting_rulebook_stage import MD, Model, _doc, _job
from test_drafting_served import _set
from test_drafting_uncoded_rule_stop import REASON, _checker, _run, _stopped, pricing

__all__ = ["_checker", "pricing", "world"]  # the fixtures, used by name

RESPONSE = "discovery_response"
FORM, PROD, SPECIAL = "form_interrogatories", "requests_for_production", "special_interrogatories"
WIDE, NARROW = "a1b2c3d4", "e5f6a7b8"


def _rule(rule_id: str, text: str, *, set_types: list[str] | None = None, **more: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "rule_id": rule_id,
        "text": text,
        "wording": [text],
        "doc_kinds": [RESPONSE],
        "attorney": None,
        "at": "2026-12-01T02:10:00Z",
        **more,
    }
    if set_types is not None:
        r["set_types"] = set_types
    return r


def _freeze(data: Path, rules: list[dict[str, Any]], kind: str = RESPONSE) -> Path:
    """The job's frozen record, as ``firm_wording.freeze`` writes it."""
    data.mkdir(parents=True, exist_ok=True)
    body = {"kind": kind, "attorney": None, "reader": None, "rules": rules}
    (data / firm_wording.FILE).write_text(json.dumps(body, indent=1, sort_keys=True), encoding="utf-8")
    return data


# ---- Example 1: the narrower restatement reaches only the sets it names ----------------------------


def test_example_1_a_form_only_rule_reaches_a_form_set_and_not_a_production_set(tmp_path):
    """The re-recorded rule names form interrogatories and carries the wider
    rule's id as an alias. FALSIFIER: ``block_for`` ignoring ``set_types``
    hands the production response the rule too."""
    narrow = _rule(NARROW, "Never restate the request.", set_types=[FORM], aliases=[WIDE])
    data = _freeze(tmp_path, [narrow])
    assert firm_wording.block_for(data, PROD) == ""
    assert f"[rule {NARROW}] Never restate the request." in firm_wording.block_for(data, FORM)
    assert [r["rule_id"] for r in lane_hook._frozen_rules(data)] == [NARROW]  # the form lane reads the same filter
    assert firm_wording.block_for(data, None) == ""  # a set that cannot say its type: never a scoped rule


def test_example_1_end_to_end_each_set_is_composed_with_only_its_own_rules(tmp_path, pricing):
    """Through the real response lane: a special interrogatory set and a
    production set in one job, one rule scoped to special interrogatories and
    one for every set. The special set's compose prompt carries both; the
    production set's only the unscoped one. FALSIFIER: attach the job's whole
    block to every drafter (the code before this step)."""
    scoped = _rule("c1c1c1c1", "Answer each special interrogatory in one sentence.", set_types=[SPECIAL])
    every = _rule("d2d2d2d2", "Use the responding party's full name.")
    r, _seat, client = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator"), _set(PROD, 2, "operator")], None, [])
    _freeze(r.data, [scoped, every])
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    composed = _composed(client)
    assert set(composed) == {"Special Interrogatories", "Requests for Production"}, composed.keys()
    assert all("[rule c1c1c1c1]" in s and "[rule d2d2d2d2]" in s for s in composed["Special Interrogatories"])
    assert all("[rule d2d2d2d2]" in s for s in composed["Requests for Production"])
    assert not any("[rule c1c1c1c1]" in s for s in composed["Requests for Production"])


def _composed(client: Any) -> dict[str, list[str]]:
    """Each set's compose calls' system prompts, by the set the call drafts."""
    out: dict[str, list[str]] = {}
    for c in client.calls:
        system, user = json.dumps(c.get("system")), json.dumps(c.get("messages"))
        if "COMPOSE-PROMPT" not in system or "REPAIR-PROMPT" in system:
            continue
        for label in ("Special Interrogatories", "Requests for Production"):
            if f"draft ONLY the Responses to {label}," in user:
                out.setdefault(label, []).append(system)
    return out


# ---- Example 7 and the resumed job: no set types, the bytes of today ------------------------------


def test_example_7_no_rules_and_unscoped_rules_send_exactly_todays_block(tmp_path):
    """A firm with no rules sends nothing; a firm whose rules name no set types
    sends, for every set type and for none, the byte-identical block the job
    sent before set types existed (``wording_rules_store.block`` of every
    frozen rule). This is also the job resumed after a release whose frozen
    file was written before set types existed. FALSIFIER: filter an unscoped
    rule, or reorder the block."""
    assert firm_wording.block_for(tmp_path / "never-frozen", PROD) == ""
    empty = _freeze(tmp_path / "empty", [])
    old = [_rule("e1e1e1e1", "First rule."), _rule("f2f2f2f2", "Second rule.", doc_kinds=[RESPONSE, "memo"])]
    data = _freeze(tmp_path / "old", old)
    today = wording_rules_store.block(old)
    assert today
    for t in (None, FORM, PROD, SPECIAL, "requests_for_admission"):
        assert firm_wording.block_for(empty, t) == ""
        assert firm_wording.block_for(data, t) == today


def test_example_7_end_to_end_unscoped_rules_reach_every_set_as_before(tmp_path, pricing):
    """Through the real lane: with rules that name no set types every set's
    compose prompt carries the job's whole block, as it did before."""
    rules = [_rule("e1e1e1e1", "First rule."), _rule("f2f2f2f2", "Second rule.")]
    r, _seat, client = _run(tmp_path, pricing, [_set(SPECIAL, 2, "operator"), _set(PROD, 2, "operator")], None, [])
    _freeze(r.data, rules)
    v = r.run()
    assert v.outcome == "delivered", (v.stage, v.reason)
    block = json.dumps(wording_rules_store.block(rules))[1:-1]
    composed = _composed(client)
    assert len(composed) == 2 and all(block in s for systems in composed.values() for s in systems)


def test_mixed_kinds_the_scope_binds_only_the_set_kinds(tmp_path):
    """A rule recorded for responses and memos with a set-type scope binds the
    scope on responses only: a memo job carries it. FALSIFIER: apply the scope
    to every kind and the memo loses the rule."""
    rule = _rule("a9a9a9a9", "Keep it short.", set_types=[FORM], doc_kinds=[RESPONSE, "memo"])
    memo = _freeze(tmp_path / "memo", [rule], kind="memo")
    assert "[rule a9a9a9a9]" in firm_wording.block_for(memo)
    resp = _freeze(tmp_path / "resp", [rule])
    assert firm_wording.block_for(resp, PROD) == ""


def test_a_propounded_job_keeps_a_scoped_rule_on_every_unit_even_one_of_no_known_type(tmp_path):
    """The contract scopes discovery responses only: a propounded set's plan is
    made after spend and may hold a unit of variant None, so a scoped rule on a
    ``discovery_set`` job binds every unit, and nothing stops. FALSIFIER: a
    ``discovery_set`` in ``SET_KINDS`` drops the rule from the None unit."""
    rule = _rule("b8b8b8b8", "Number every request.", set_types=[FORM], doc_kinds=["discovery_set"])
    data = _freeze(tmp_path, [rule], kind="discovery_set")
    for variant in (None, "requests_for_admission", PROD, SPECIAL):
        assert "[rule b8b8b8b8]" in firm_wording.block_for(data, variant), variant
    assert firm_wording.scoped_ids(data) == []
    rules_uncoded.before_spend(_stub(data, ["requests_for_admission", None]))  # no stop


def test_compose_and_the_stage_both_choose_rules_by_the_plans_set_type(tmp_path):
    """A unit the plan typed as special interrogatories whose headings read as
    production: compose (``block_for`` with the unit's variant) and the rules
    stage (the document's ``hint``, the plan's) take the special rule and not
    the production one. FALSIFIER: the stage choosing by the headings' type."""
    from test_drafting_rulebook_stage import RULES

    special = [{**r, "wording": [r["text"]], "set_types": [SPECIAL]} for r in RULES]
    _freeze(tmp_path / "special", special)
    data = tmp_path / "special"
    assert "[rule r1]" in firm_wording.block_for(data, SPECIAL) and firm_wording.block_for(data, PROD) == ""
    planned = stage.StageDoc(key="00", md=MD, doc_type=SPECIAL, hint=SPECIAL)  # MD's headings read as production
    model = Model()
    job = _job(tmp_path / "special", model, rules=None)
    assert stage.plan_chars(job, [planned]) > 0
    assert stage.run(job, planned).md != MD and model.calls  # the special rules applied
    prod_only = _freeze(tmp_path / "prod", [{**r, "set_types": [PROD]} for r in RULES])
    model2 = Model()
    job2 = _job(prod_only, model2, rules=None)
    assert stage.run(job2, planned).md == MD and model2.calls == []
    assert stage.plan_chars(job2, [planned]) == 0


def test_a_rule_replaced_mid_run_leaves_the_job_on_its_frozen_copy(tmp_path, monkeypatch):
    """The store drops the wide rule for the narrow one after the job froze:
    the job keeps writing by what it froze. FALSIFIER: re-read the store."""
    from test_firm_wording import _store, _switch

    spec = tmp_path / "spec"
    monkeypatch.setenv(firm_wording.ENV_DIR, str(spec))
    _switch(tmp_path, monkeypatch, True)
    _store(spec, [_rule(WIDE, "Never restate the request.")])
    data = tmp_path / "job"
    data.mkdir()
    firm_wording.freeze(data, RESPONSE, None)
    _store(spec, [_rule(NARROW, "Never restate the request.", set_types=[FORM], aliases=[WIDE])])
    firm_wording.freeze(data, RESPONSE, None)
    assert f"[rule {WIDE}]" in firm_wording.block_for(data, PROD)


# ---- the fold ------------------------------------------------------------------------------------


def test_the_fold_keeps_the_same_words_for_other_set_types_apart():
    """FALSIFIER: a text key without ``set_types`` folds the narrow rule into
    the wide one, and the wide rule's reach (every set) wins."""
    wide = _rule(WIDE, "Never restate the request.", at="2026-11-01T00:00:00Z")
    narrow = _rule(NARROW, "Never restate the request.", set_types=[FORM])
    assert firm_wording.fold([wide, narrow]) == [wide, narrow]
    again = _rule("b0b0b0b0", "never  restate the request.", set_types=[FORM], at="2026-12-02T00:00:00Z")
    folded = firm_wording.fold([narrow, again])
    assert [(r["rule_id"], r["set_types"], r["aliases"]) for r in folded] == [(NARROW, [FORM], ["b0b0b0b0"])]


def test_the_fold_unions_the_aliases_each_row_carries_and_dates_by_the_newest_row():
    """A rule that replaced another carries the replaced id as an alias; folded
    with its repeat, both the repeat's id and the replaced id stay aliases, and
    the firm's date is the newest row's. FALSIFIER: aliases of the folded-away
    rows only, and a hand list naming the replaced id stops nothing."""
    a = _rule(NARROW, "Never restate.", aliases=[WIDE], at="2026-11-01T00:00:00Z", stated_on="October 31, 2026")
    b = _rule("c3c3c3c3", "Never restate.", aliases=["d4d4d4d4"], at="2026-12-01T02:10:00Z",
              stated_on="November 30, 2026")  # fmt: skip
    folded = firm_wording.fold([a, b])
    assert len(folded) == 1
    assert folded[0]["rule_id"] == NARROW and folded[0]["aliases"] == ["c3c3c3c3", WIDE, "d4d4d4d4"]
    assert folded[0]["stated_on"] == "November 30, 2026"
    lone = _rule("e7e7e7e7", "Alone.", aliases=[WIDE])
    assert firm_wording.fold([lone]) == [lone]


# ---- item 2: a hand-listed id whose rule was replaced ---------------------------------------------


def test_a_hand_listed_id_whose_rule_was_replaced_stops_only_the_sets_the_new_rule_covers():
    """The hand list names the wide id on production and form sets; the job
    froze the narrow rule (form only) carrying that id as an alias. Only the
    form set is carried. FALSIFIER: match the id alone and the production set stops."""
    narrow = _rule(NARROW, "Index every exhibit.", set_types=[FORM], aliases=[WIDE])
    listed = [{"rule_id": WIDE, "set_types": [PROD, FORM]}]
    frozen = {WIDE: [narrow], NARROW: [narrow]}
    assert rules_uncoded.carried(listed, frozen, [PROD], RESPONSE) == []
    assert rules_uncoded.carried(listed, frozen, [PROD, FORM], RESPONSE) == [(WIDE, FORM)]
    wide = _rule(WIDE, "Index every exhibit.")
    assert rules_uncoded.carried(listed, {WIDE: [wide]}, [PROD, FORM], RESPONSE) == [(WIDE, PROD), (WIDE, FORM)]


# ---- the stop before spend for a set of no known type ----------------------------------------------


def _stub(data: Path, variants: list[str | None]) -> Any:
    units = [finish.Unit(f"set-{i}", "x", v, None, data) for i, v in enumerate(variants, 1)]
    return SimpleNamespace(data=data, firm=SimpleNamespace(data={}), units=lambda: units)


def test_a_scoped_rule_and_a_set_of_no_known_type_stops_before_spend(tmp_path):
    """FALSIFIER: without the stop the scoped rule is silently left off that set."""
    data = _freeze(tmp_path, [_rule(NARROW, "Never restate.", set_types=[FORM])])
    with pytest.raises(outcome.DraftingFailed) as got:
        rules_uncoded.before_spend(_stub(data, [PROD, None]))
    reason = str(got.value)
    assert outcome.REASON.match(reason) and reason.startswith(f"{REASON}: ") and NARROW in reason
    assert "Never restate" not in reason  # ids only, never rule text


@pytest.mark.parametrize(
    "rules, variants",
    [
        ([_rule(WIDE, "Never restate.")], [PROD, None]),  # no scoped rule: nothing to leave off
        ([_rule(NARROW, "Never restate.", set_types=[FORM])], [PROD, FORM]),  # every set known
        ([], [None]),  # no rules at all
    ],
    ids=["unscoped", "known", "none"],
)
def test_no_scoped_rule_or_every_set_known_stops_nothing(tmp_path, rules, variants):
    rules_uncoded.before_spend(_stub(_freeze(tmp_path, rules), variants))


def test_the_stop_ends_the_real_job_failed_before_any_call_with_smds_note(tmp_path, pricing, monkeypatch):
    """Through the real response lane's plan: a planned set code cannot type,
    a scoped rule frozen. Failed ``rule_uncoded``, nothing paid or filed, and
    SMD's note carries the whole frozen record. FALSIFIER: the lane pays and
    drafts that set without the rule."""
    r, seat, client = _run(tmp_path, pricing, [_set(PROD, 2, "operator")], None, [])
    rules = [_rule(NARROW, "Never restate.", set_types=[FORM])]
    _freeze(r.data, rules)
    real = finish.Finish.units

    def units(self: Any) -> list[Any]:
        got = real(self)
        return [finish.Unit(u.key, u.label, None, u.instruction, u.data, u.party) for u in got]

    monkeypatch.setattr(finish.Finish, "units", units)
    v = r.run()
    _stopped(v, client, seat)
    note = json.loads((r.job.job_dir / served.STOP_NOTE).read_text())
    assert note["code"] == REASON and note["wording_rules"]["rules"] == rules and "write" not in note


# ---- the rules stage filters every read ------------------------------------------------------------


def test_the_rules_stage_reads_and_applies_only_the_documents_set_types_rules(tmp_path):
    """A production response with one rule scoped to special interrogatories:
    unchanged, nothing asked, nothing estimated. Scoped to production: the
    stage reads it. FALSIFIER: the stage reading every frozen rule asks the model."""
    from test_drafting_rulebook_stage import RULES

    elsewhere = [{**r, "set_types": [SPECIAL]} for r in RULES]
    model = Model()
    job = _job(tmp_path / "other", model, rules=None)
    _freeze(Path(job.data), elsewhere)
    res = stage.run(job, _doc())
    assert res.md == MD and model.calls == []
    assert stage.plan_chars(job, [_doc()]) == 0
    here = [{**r, "set_types": [PROD]} for r in RULES]
    job2 = _job(tmp_path / "here", Model(), rules=None)
    _freeze(Path(job2.data), here)
    assert stage.plan_chars(job2, [_doc()]) > len(MD)
    assert stage.run(job2, _doc()).md != MD


def test_the_estimate_with_unscoped_rules_is_todays(tmp_path):
    """The stage's estimate for rules that name no set types is the number it
    was: the read of every rule plus each document's grid."""
    from test_drafting_rulebook_stage import RULES

    job = _job(tmp_path, None, rules=None)
    _freeze(Path(job.data), RULES)
    book = stage.book_mod.load(job.firm) or stage.Book()
    base = stage.tg.read(MD, PROD)
    stand_in = [Clause(str(r["rule_id"]), 1, reading.rule_text(r), True, (), "add_objection") for r in RULES]
    today = reading.plan_chars(RULES, book, Path(job.data)) + stage.grid.plan_chars(stand_in, base, book)
    assert stage.plan_chars(job, [_doc()]) == today


def test_a_revision_marker_counts_only_its_set_types_standing_rules(tmp_path):
    """``book_run._standing_grounds``: a rule scoped to special interrogatories
    never allows a marker's objection in a production response. FALSIFIER: read
    every rule in force."""
    from jobs.drafting.revise import book_run

    rule = _rule("a5a5a5a5", "Object to every request as overbroad.", set_types=[SPECIAL])
    clause = Clause("a5a5a5a5", 1, "object as overbroad", True, ("rfp_response", "srog_response"), "add_objection",
                    ("overbroad",))  # fmt: skip
    data = tmp_path
    (data / reading.FILE).write_text(
        json.dumps({reading.sha(rule): {"rule": "a5a5a5a5", "clauses": [clause.to_dict()], "entries": []}}),
        encoding="utf-8",
    )
    run = SimpleNamespace(data=data, cls=RESPONSE, _rules_in_force=lambda: [rule])
    bk = stage.Book()
    assert book_run._standing_grounds(run, bk, PROD) == set()
    assert book_run._standing_grounds(run, bk, SPECIAL) == {"overbroad"}


def test_a_set_revision_asks_values_only_for_documents_a_rule_covers(world):
    """The revision lane (``revise/set_run.py``): every rule scoped to production
    responses. Only the production document is asked for values and revised;
    the special and form documents ask nothing. FALSIFIER: every document asked
    with every rule in force (or asked with none)."""
    from test_drafting_revise_set import ANSWERS, NAMES, RULES as SET_RULES, _run as revise_run, _three
    from test_firm_wording import _store

    _store(world / "spec", [{**r, "set_types": [PROD]} for r in SET_RULES])
    seat = _three()
    v, client, _jd = revise_run(world, seat, ANSWERS)
    assert v.outcome == "delivered", (v.stage, v.reason)
    assert client.calls == ["rfp"]
    assert [f["name"] for f in v.files] == [NAMES["rfp"]]


# ---- every reader of the frozen file goes through a helper -----------------------------------------

JOBS = Path(firm_wording.__file__).parent
#: Code that names the frozen file itself, each with why it may. Every other
#: reader asks ``firm_wording`` (``rules_for`` / ``block_for`` / ``attach``
#: filter by the document's set type; ``frozen`` / ``record`` are every rule).
NAMES_FILE = {
    "firm_wording.py": "the one reader; its helpers filter by set type",
    "drafting/revise/book_rehearse.py": "writes a rehearsal's frozen file; reads none",
}
#: Code that reads EVERY frozen rule (``firm_wording.frozen`` / ``record``),
#: unfiltered, each with why that cannot put a rule on a set it does not cover.
UNFILTERED = {
    "firm_wording.py": "the helpers themselves",
    "drafting/served.py": "SMD's stop note: the whole record, each rule with its own set_types",
    "drafting/rules_uncoded.py": "ids and aliases for the hand list; set types checked by firm_wording.covers",
    "drafting/audit_accept.py": "the firm's own phrases accepted as its words in any set; applies nothing",
    "drafting/meetconfer/memo.py": "names rules by the ids the stage applied to each response; applies nothing",
    "drafting/revise/set_run.py": "rules in force for the job; each document filters (_unit_rules, book_run)",
    "drafting/rulebook/stage.py": "skips a job with no rule at all, and sizes the read; documents filter",
    "drafting/finisher/lane.py": "whether the job froze rules at all (held rules_unread); rules applied are rules_for",
}


def _sources() -> list[tuple[str, ast.Module]]:
    return [(str(p.relative_to(JOBS)), ast.parse(p.read_text(encoding="utf-8"))) for p in sorted(JOBS.rglob("*.py"))]


def _names_file(tree: ast.Module) -> bool:
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr == "FILE" and getattr(n.value, "id", "") == "firm_wording":
            return True
        if isinstance(n, ast.ImportFrom) and (n.module or "").endswith("firm_wording"):
            if any(a.name == "FILE" for a in n.names):
                return True
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and n.value.strip() == firm_wording.FILE:
            return True
    return False


def _reads_unfiltered(tree: ast.Module) -> bool:
    for n in ast.walk(tree):
        if isinstance(n, ast.Attribute) and n.attr in ("frozen", "record"):
            if getattr(n.value, "id", "") == "firm_wording":
                return True
    return False


def test_no_reader_of_the_frozen_file_bypasses_the_filtered_helpers():
    """FALSIFIER: a lane reading ``wording-rules.json`` itself (the pattern
    every reader used before this step) hands a set a rule scoped elsewhere."""
    named = {path for path, tree in _sources() if _names_file(tree)}
    assert named <= set(NAMES_FILE), sorted(named - set(NAMES_FILE))
    unfiltered = {path for path, tree in _sources() if _reads_unfiltered(tree)}
    assert unfiltered <= set(UNFILTERED), sorted(unfiltered - set(UNFILTERED))


def test_the_reader_check_can_fail():
    """The instrument catches the old reader shape."""
    old = ast.parse("from .. import firm_wording\np = data / firm_wording.FILE\n")
    assert _names_file(old)
    assert _names_file(ast.parse('p = data / "wording-rules.json"\n'))
    assert _reads_unfiltered(ast.parse("rules = firm_wording.frozen(data)\n"))
    assert not _names_file(ast.parse('"""Reads ``wording-rules.json`` in its docstring."""\n'))


# ---- item 4: the date the firm reads ----------------------------------------------------------------


def test_the_firm_reads_stated_on_when_recorded_and_todays_date_bytes_otherwise():
    """FALSIFIER: print ``at``'s UTC date, "2026-12-01", for a rule a Pacific
    firm stated on November 30."""
    from jobs.drafting.revise import notes_book

    with_date = _rule(NARROW, "Never restate.", stated_on="November 30, 2026")
    without = _rule(WIDE, "Never restate.")
    rules = {NARROW: with_date, WIDE: without}
    assert notes_book.source_label(f"rule:{NARROW}", rules) == f"the firm's rule {NARROW} of November 30, 2026"
    assert notes_book.source_label(f"rule:{WIDE}", rules) == f"the firm's rule {WIDE} of 2026-12-01"
    assert firm_wording.stated(with_date) == "November 30, 2026"
    assert firm_wording.stated(without) == "2026-12-01"
    assert firm_wording.stated({"rule_id": "x"}) == ""


def test_the_meet_and_confer_memo_names_the_firms_date(tmp_path):
    from jobs.drafting.meetconfer import memo

    applied = {"applied": [{"source": f"rule:{NARROW}", "item": "1"}, {"source": f"rule:{WIDE}", "item": "1"}]}
    (tmp_path / "rulebook").mkdir()
    (tmp_path / "rulebook" / "set-1.json").write_text(json.dumps(applied), encoding="utf-8")
    rules = [_rule(NARROW, "Never restate.", stated_on="November 30, 2026"), _rule(WIDE, "Always cite.")]
    assert memo.governing(tmp_path, "set-1", "1", rules) == [
        '"Never restate." (stated November 30, 2026)',
        '"Always cite." (stated 2026-12-01)',
    ]
