"""A firm rule that names the set types it covers reaches exactly those sets
(the rule step, item 1, runner half), and a narrower restatement's ``aliases``
stop only the sets it covers (item 2, runner half).

The store writes ``set_types`` (optional; absent = every set) and, for a rule
that replaced another, ``aliases`` on each rule (``shared/wording_rules.py``).
The task freezes its rules once (``firm_wording.freeze``); every reader that
applies a rule to a document asks for that document's set type's rules
(``firm_wording.rules_for``). The examples are the spec's, invented: no id,
name or sentence here is a client's.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from typing import Any

from tasks import firm_wording, wording_rules_store
from tasks.drafting import rules_uncoded
from test_drafting_uncoded_rule_stop import _checker, pricing

__all__ = ["_checker", "pricing"]  # the fixtures, used by name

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
    """The task's frozen record, as ``firm_wording.freeze`` writes it."""
    data.mkdir(parents=True, exist_ok=True)
    body = {"kind": kind, "attorney": None, "reader": None, "rules": rules}
    (data / firm_wording.FILE).write_text(json.dumps(body, indent=1, sort_keys=True), encoding="utf-8")
    return data


# ---- Example 7 and the resumed task: no set types, the bytes of today ------------------------------


def test_example_7_no_rules_and_unscoped_rules_send_exactly_todays_block(tmp_path):
    """A firm with no rules sends nothing; a firm whose rules name no set types
    sends, for every set type and for none, the byte-identical block the task
    sent before set types existed (``wording_rules_store.block`` of every
    frozen rule). This is also the task resumed after a release whose frozen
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


def test_mixed_kinds_the_scope_binds_only_the_set_kinds(tmp_path):
    """A rule recorded for responses and memos with a set-type scope binds the
    scope on responses only: a memo task carries it. FALSIFIER: apply the scope
    to every kind and the memo loses the rule."""
    rule = _rule("a9a9a9a9", "Keep it short.", set_types=[FORM], doc_kinds=[RESPONSE, "memo"])
    memo = _freeze(tmp_path / "memo", [rule], kind="memo")
    assert "[rule a9a9a9a9]" in firm_wording.block_for(memo)
    resp = _freeze(tmp_path / "resp", [rule])
    assert firm_wording.block_for(resp, PROD) == ""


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
    """The hand list names the wide id on production and form sets; the task
    froze the narrow rule (form only) carrying that id as an alias. Only the
    form set is carried. FALSIFIER: match the id alone and the production set stops."""
    narrow = _rule(NARROW, "Index every exhibit.", set_types=[FORM], aliases=[WIDE])
    listed = [{"rule_id": WIDE, "set_types": [PROD, FORM]}]
    frozen = {WIDE: [narrow], NARROW: [narrow]}
    assert rules_uncoded.carried(listed, frozen, [PROD], RESPONSE) == []
    assert rules_uncoded.carried(listed, frozen, [PROD, FORM], RESPONSE) == [(WIDE, FORM)]
    wide = _rule(WIDE, "Index every exhibit.")
    assert rules_uncoded.carried(listed, {WIDE: [wide]}, [PROD, FORM], RESPONSE) == [(WIDE, PROD), (WIDE, FORM)]


# ---- every reader of the frozen file goes through a helper -----------------------------------------

TASKS = Path(firm_wording.__file__).parent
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
    "drafting/rulebook/stage.py": "skips a job with no rule at all, and sizes the read; documents filter",
}


def _sources() -> list[tuple[str, ast.Module]]:
    return [(str(p.relative_to(TASKS)), ast.parse(p.read_text(encoding="utf-8"))) for p in sorted(TASKS.rglob("*.py"))]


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
    """FALSIFIER: a kind of work reading ``wording-rules.json`` itself (the pattern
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
