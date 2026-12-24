"""The firm's rules are kept for every kind on its one list of documents (2026-12-23).

Until now the wording-rules store typed its own ten kinds while the registry
(``operator/contracts/document-kinds.yaml``) held nineteen, so an attorney's
standing rule about a complaint, an answer or a medical chronology could not be
recorded at all. The store now reads the generated list (``shared/kinds_list.py``).

Three things are proven here:

* what the store said for its ten kinds is said byte for byte as before (the
  strings were captured from origin/main's code, the same calls);
* a rule for a kind the old ten lacked (a complaint) is accepted, read and
  selected for that kind and for no other;
* Law 19: a kind that exists only in this file's fixture list, injected as the
  list module's data, flows through the same code, and when it is taken off the
  list again the store that holds its rule is still read.

Every name and value is made up.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import os
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import shared
from shared import kinds_list, lane_proofs, rule_reach, wording_letter, wording_rules, wording_rules_store

#: The store's kinds before this change, in its order (origin/main).
OLD_TEN = (
    "mediation_brief",
    "discovery_set",
    "discovery_response",
    "memo",
    "depo_outline",
    "pleadings_chart",
    "osc_response",
    "demand_letter",
    "letter",
    "settlement_statement",
)
OLD_CHAT = frozenset({"letter", "settlement_statement"})
ATTORNEY = "Dana Q. Example"


def _rule(rule_id: str, kinds: list[str], words: str, **extra: Any) -> dict[str, Any]:
    return {"rule_id": rule_id, "text": words, "wording": [words], "doc_kinds": kinds, **extra}


@pytest.fixture
def spec_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    seat = tmp_path / "customer.yaml"
    seat.write_text("logic_in_code:\n  wording_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(seat))
    d = tmp_path / "specs"
    monkeypatch.setenv("SMD_SPEC_DIR", str(d))
    monkeypatch.setenv(lane_proofs.DIR_ENV, str(tmp_path / "no-proofs"))  # this seat hands nothing over
    return d


def _hands(spec_dir: Path) -> None:
    """This seat hands a firm person's requests to its workspace (``lane-proofs.yaml`` ``handover_reasons``)."""
    proofs = spec_dir.parent / "proofs"
    proofs.mkdir(exist_ok=True)
    (proofs / lane_proofs.AUTHORED_NAME).write_text(
        "schema: 1\nlanes: {}\nrevoked: []\nhandover_reasons:\n  - request\n", "utf-8"
    )
    os.environ[lane_proofs.DIR_ENV] = str(proofs)


def _store(spec_dir: Path, rules: list[dict[str, Any]]) -> None:
    path = spec_dir / wording_rules_store.WORDING_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(
        {"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": rules}
    ).encode()
    path.write_bytes(blob)
    sha = hashlib.sha256(blob).hexdigest()
    manifest = {
        wording_rules_store.MANIFEST_KEY: {wording_rules_store.WORDING_REL: {"sha256": sha}}
    }
    (spec_dir / "manifest.json").write_text(json.dumps(manifest), "utf-8")


def _letter(rule_id: str) -> tuple[str, str] | None:
    def compose(body: str, readback: str, *_a: Any, **kw: Any) -> str:
        return body.format(readback=readback, **{k: v for k, v in kw.items() if k != "firm"})

    return wording_letter.letter(
        rule_id,
        "READBACK",
        "tag",
        "admin@firm.example",
        "work_product",
        compose=compose,
        clause_truth=lambda *_a: None,
        clause_letter=lambda *_a: ("", ""),
        page=lambda *_a: None,
    )


# ---- the ten the store held: said exactly as before ------------------------------------


def test_the_old_ten_come_first_in_their_old_order_with_their_old_words():
    assert wording_rules_store.KINDS[: len(OLD_TEN)] == OLD_TEN
    assert wording_rules_store.CHAT_KINDS & set(OLD_TEN) == OLD_CHAT
    assert wording_rules_store.LANE_KINDS & set(OLD_TEN) == set(OLD_TEN) - OLD_CHAT
    assert wording_rules_store.KIND_WORDS["discovery_set"] == (
        "set of discovery requests",
        "sets of discovery requests",
    )


def test_sentences_about_the_old_ten_are_byte_identical_to_main():
    ten = list(reversed(OLD_TEN))
    assert wording_rules_store.kinds_said(ten) == (
        "mediation briefs, sets of discovery requests, discovery responses, memos, deposition outlines, "
        "pleadings charts, responses to an Order to Show Cause, demand letters, letters and settlement statements"
    )
    assert wording_letter._singular_list(ten) == (
        "mediation brief, set of discovery requests, discovery response, memo, deposition outline, "
        "pleadings chart, response to an Order to Show Cause, demand letter, letter or settlement statement"
    )
    assert rule_reach.reach_sentence(ten, ATTORNEY, "court") == (
        "(This rule covers mediation briefs, sets of discovery requests, discovery responses, memos, "
        "deposition outlines, pleadings charts, responses to an Order to Show Cause, demand letters, "
        "letters and settlement statements, in Dana Q. Example's name, written to the court, and nothing else.)"
    )
    assert rule_reach.reach_sentence(["demand_letter", "discovery_set"], None, "adjuster") == (
        "(This rule covers sets of discovery requests and demand letters, for any attorney, "
        "written to an adjuster, and nothing else.)"
    )
    assert rule_reach.kinds_named("In memos and demand letters and briefs, never say that.") == (
        "mediation_brief",
        "memo",
        "demand_letter",
    )


def test_the_install_letter_for_old_kinds_is_byte_identical_to_main(spec_dir):
    _store(
        spec_dir,
        [
            _rule(
                "g1", ["memo", "letter", "mediation_brief"], "Never say soon.", attorney=ATTORNEY
            ),
            _rule("g2", ["demand_letter"], "Use plain words."),
        ],
    )
    assert _letter("g1") == (
        "Your rule is partly in effect",
        "admin@firm.example applied the rule you asked for:\n\nREADBACK\n\n"
        "It is in effect from the next mediation brief or memo in Dana Q. Example's name.\n\n"
        "For letters we have recorded the rule, but it is not yet in effect: that work is\n"
        "produced by a part of the Operator that does not read the firm's rules yet, so the\n"
        "rule has been passed to SMD to build into it.\n",
    )
    assert _letter("g2") == (
        "Your rule is in effect",
        "admin@firm.example applied the rule you asked for:\n\nREADBACK\n\nIt is in effect from the next demand letter.\n",
    )


# ---- a kind the old ten lacked -----------------------------------------------------


def test_a_complaint_rule_is_accepted_read_and_selected_for_complaints_only(spec_dir):
    reach, errors = wording_rules.reach_fields(
        {"doc_kinds": ["complaint"], "attorney": ATTORNEY}, "item"
    )
    assert errors == []
    assert reach["doc_kinds"] == ["complaint"]
    rule = _rule(
        "c1", ["complaint"], "Plead every element of each cause of action.", attorney=ATTORNEY
    )
    _store(spec_dir, [rule, _rule("m1", ["memo"], "Memo words.")])
    store = wording_rules_store.read(spec_dir)
    assert store.status == wording_rules_store.OK
    for kind in wording_rules_store.KINDS:
        got = wording_rules_store.applicable(store.rules, kind, ATTORNEY)
        assert (rule in got) is (kind == "complaint"), kind
    assert _letter("c1") is None  # a seat that hands nothing to its workspace makes no complaint
    _hands(spec_dir)
    assert _letter("c1") == (
        "Your rule is in effect",
        "admin@firm.example applied the rule you asked for:\n\nREADBACK\n\n"
        "It is in effect from the next complaint in Dana Q. Example's name.\n",
    )


def test_every_lane_kind_has_a_rules_reader_and_a_chat_kind_none():
    """A kind the letter calls in effect is one some code reads the rules for."""
    for kind in wording_rules_store.KINDS:
        readers = [r for p in kinds_list.PRODUCED_BY[kind] for r in kinds_list.RULES_READ_BY[p]]
        assert bool(readers) is (kind in wording_rules_store.LANE_KINDS), kind
        if kind in wording_rules_store.CHAT_KINDS:
            assert readers == [], kind
    assert set(wording_rules_store.KINDS) == set(kinds_list.KEYS)


def test_a_rule_for_a_kind_only_a_chat_turn_makes_is_not_called_in_effect(spec_dir):
    chat_only = sorted(wording_rules_store.CHAT_KINDS - OLD_CHAT)
    assert chat_only
    _store(spec_dir, [_rule(f"x{i}", [k], "Words.") for i, k in enumerate(chat_only)])
    for i, _kind in enumerate(chat_only):
        assert wording_rules.lane_truth(f"x{i}", "work_product") is None


def test_all_documents_names_every_kind_on_the_list():
    assert rule_reach.kinds_named("Do this for all our documents.") == wording_rules_store.KINDS
    assert len(wording_rules_store.KINDS) == len(kinds_list.KEYS)


# ---- Law 19: a kind that exists only in this file -----------------------------------

FIXTURE_KIND = "site_survey_report"


def _with_kind(base: ModuleType) -> ModuleType:
    """The list module with one more kind, as data: never a name in production code."""
    mod = ModuleType("shared.kinds_list")
    for name in ("UNLISTED", "keys", "said", "is_listed", "RULES_READ_BY"):
        setattr(mod, name, getattr(base, name))
    mod.KEYS = (*base.KEYS, FIXTURE_KIND)
    mod.RULES_ORDER = (*base.RULES_ORDER, FIXTURE_KIND)
    mod.SAID = {**base.SAID, FIXTURE_KIND: ("site survey report", "site survey reports")}
    mod.PRODUCED_BY = {**base.PRODUCED_BY, FIXTURE_KIND: ("workspace_lead",)}
    return mod


@pytest.fixture
def listed(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(shared, "kinds_list", _with_kind(kinds_list))
    importlib.reload(wording_rules_store)
    yield
    monkeypatch.setattr(shared, "kinds_list", kinds_list)
    importlib.reload(wording_rules_store)


def test_a_kind_only_the_fixture_lists_flows_end_to_end(spec_dir, listed):
    assert FIXTURE_KIND in wording_rules_store.KINDS
    assert FIXTURE_KIND in wording_rules_store.LANE_KINDS
    _reach, errors = wording_rules.reach_fields({"doc_kinds": [FIXTURE_KIND]}, "item")
    assert errors == []
    _store(spec_dir, [_rule("f1", [FIXTURE_KIND], "Fixture words.")])
    store = wording_rules_store.read(spec_dir)
    assert [r["rule_id"] for r in wording_rules_store.applicable(store.rules, FIXTURE_KIND)] == [
        "f1"
    ]
    assert rule_reach.reach_sentence([FIXTURE_KIND], None) == (
        "(This rule covers site survey reports, for any attorney, for any reader, and nothing else.)"
    )
    _hands(spec_dir)
    assert _letter("f1") == (
        "Your rule is in effect",
        "admin@firm.example applied the rule you asked for:\n\nREADBACK\n\n"
        "It is in effect from the next site survey report.\n",
    )


def test_taking_the_fixture_kind_off_the_list_leaves_its_store_readable(spec_dir):
    assert FIXTURE_KIND not in wording_rules_store.KINDS
    _reach, errors = wording_rules.reach_fields({"doc_kinds": [FIXTURE_KIND]}, "item")
    assert errors, "a kind off the list is not recorded"
    _store(
        spec_dir,
        [_rule("f1", [FIXTURE_KIND], "Fixture words."), _rule("m1", ["memo"], "Memo words.")],
    )
    store = wording_rules_store.read(spec_dir)
    assert store.status == wording_rules_store.OK
    assert [r["rule_id"] for r in wording_rules_store.applicable(store.rules, "memo")] == ["m1"]
    assert wording_rules_store.kinds_said([FIXTURE_KIND]) == "site survey report"
