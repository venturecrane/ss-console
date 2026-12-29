"""A rule kept as it was said, for documents outside the store's kinds, through the applier and the intake's check
(2026-12-29). Names are made up."""

from __future__ import annotations

import json

import pytest

from establish_intake.intake import EstablishIntake
from shared import wording_rules_store
from tests.test_wording_rules import ADMIN, ATTORNEY, _adj, _install


@pytest.mark.parametrize("scope", ["salvage claims, and their amendments", None])
@pytest.mark.parametrize("prop", ["voice", "format"])
def test_it_carries_its_words_to_the_store_and_the_chat(tmp_path, monkeypatch, scope, prop):
    """FALSIFIER: a chat turn read it as a rule for every document. One with no words for which is kept too."""
    text = "Double space the caption, then name the vessel."
    reach = {"doc_kinds": ["as_said"], "attorney": ATTORNEY, **({"scope": scope} if scope else {})}
    result, spec_dir = _install(tmp_path, monkeypatch, [_adj(text=text, **reach)], prop=prop)
    assert result.applied
    (rule,) = wording_rules_store.read(spec_dir).rules
    assert (rule["doc_kinds"], rule.get("scope"), "scope" in rule) == (
        ["as_said"],
        scope,
        scope is not None,
    )
    said = (spec_dir / f"classes/work_product/{prop}.md").read_text()
    assert said.count("said for: ") == (1 if scope else 0) and (scope or "") in said
    if prop == "format":  # code lays out only the kinds it knows: the whole sentence stays words
        layout = json.loads((spec_dir / "classes/work_product/layout.json").read_text())
        assert [r["compiled"] for r in layout["rules"]] == [[]]


@pytest.mark.parametrize(
    "reach",
    [
        {"doc_kinds": ["memo"], "scope": "claims"},
        {"doc_kinds": ["as_said", "memo"], "scope": "claims"},
        {"scope": "claims"},
        {"doc_kinds": ["as_said"], "scope": ""},
        {"doc_kinds": ["as_said"], "scope": "claims\nand letters"},
        {"doc_kinds": ["as_said"], "scope": "w" * 81},
        {"doc_kinds": ["as_said"], "scope": ["claims"]},
        {"doc_kinds": ["as_said"], "scope": "claims\u200b"},
        {"doc_kinds": ["as_said"], "scope": "..."},
    ],
)
def test_a_malformed_scope_refuses_the_whole_document(tmp_path, monkeypatch, reach):
    result, _ = _install(tmp_path, monkeypatch, [_adj(**reach)])
    assert not result.applied
    record, problems = EstablishIntake._verify_adjustment(
        {**_adj(**reach), "sha256": "x", "applied_by": ADMIN}
    )
    assert record is None and any("scope" in p for p in problems)


@pytest.mark.parametrize(
    ("said", "kind"),
    [
        ("Demand Letter", "demand_letter"),
        ("discovery-response", "discovery_response"),
        ("memos", ""),
        ("letter.to the harbor master", ""),
        ("memo.1", ""),
        (None, ""),
        (7, ""),
    ],
)
def test_a_kind_is_named_only_by_its_own_name_however_it_is_spelled(said, kind):
    assert wording_rules_store.kind_named(said) == kind
