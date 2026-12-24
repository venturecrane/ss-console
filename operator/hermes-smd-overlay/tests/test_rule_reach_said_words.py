"""A rule's kinds come from the requester's words, read against the one list of kinds (2026-12-23).

``shared/rule_reach.py`` used to keep its own table of kind names. It knew eight of the list's kinds, so a rule
for any of the others (an answer, a complaint, a trial binder) named no kind, and the model was told to ask the
attorney which documents it was for. Now every kind is named by its ``said`` words, singular and plural, and by
its ``also_said`` words from the list, matched as whole phrases, longest first.

Words that name no kind are no longer refused with a question: the rule is recorded with its reach unresolved,
applies to no document, and is put on SMD's desk. Every value here is invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from shared import kinds_list, layout_rules, rule_reach, wording_rules, wording_rules_store
from shared.rule_reach import kinds_named


def _subject(**extra: Any) -> dict[str, Any]:
    return {"output_class": wording_rules.RULE_CLASS, "property": "voice", **extra}


@pytest.mark.parametrize("kind", kinds_list.KEYS)
def test_every_kind_is_named_by_its_said_words_singular_and_plural(kind: str) -> None:
    for words in kinds_list.SAID[kind]:
        assert kinds_named(f"In our {words}, number each page.") == (kind,), words
        assert kinds_named(f"IN OUR {words.upper()}, NUMBER EACH PAGE.") == (kind,), words


@pytest.mark.parametrize("kind", sorted(kinds_list.ALSO_SAID))
def test_each_also_said_word_names_its_kind_and_is_one_the_said_words_miss(kind: str) -> None:
    """An ``also_said`` word earns its place only where the said words do not already name the kind."""
    said = [layout_rules.normalize(w) for w in kinds_list.SAID[kind]]
    for words in kinds_list.ALSO_SAID[kind]:
        assert kind in kinds_named(f"In our {words}, number each page."), words
        plain = f" {layout_rules.normalize(words)} "
        assert not any(f" {s} " in plain for s in said), (
            f"{words} is already said by {kind}'s said words"
        )


# Each phrase as the table before this change read it (``git show 9855a8aa1:.../rule_reach.py``), and as it reads now.
TODAY = [
    ("In every mediation brief, open with the posture.", ("mediation_brief",)),
    ("In briefs and memos, two blank lines before the court name.", ("mediation_brief", "memo")),
    ("In persuasive briefs, lead with the strongest point.", ("mediation_brief",)),
    ("Memos and depo outlines get a summary up top.", ("memo", "depo_outline")),
    ("All memoranda should be single spaced.", ("memo",)),
    ("Each memorandum starts with a question presented.", ("memo",)),
    ("Dana's demands close with Cordially.", ("demand_letter",)),
    ("In demand letters, say we object to the offer.", ("demand_letter",)),
    ("In letters to adjusters, keep it short.", ("letter",)),
    ("Every letter and every demand letter is signed.", ("demand_letter", "letter")),
    ("Our requests for production go out numbered.", ("discovery_set",)),
    ("Requests for admission are short.", ("discovery_set",)),
    ("In our discovery sets, define terms first.", ("discovery_set",)),
    ("In RFP responses, object to the definitions first.", ("discovery_response",)),
    (
        "In our responses to the requests for production, object to the definitions first.",
        ("discovery_set", "discovery_response"),
    ),
    ("Please do this on our settlement statements.", ("settlement_statement",)),
]


@pytest.mark.parametrize(("words", "kinds"), TODAY)
def test_the_phrases_the_old_table_named_are_named_as_before(
    words: str, kinds: tuple[str, ...]
) -> None:
    assert set(kinds_named(words)) == set(kinds)


def test_kinds_the_old_table_never_knew_are_now_named() -> None:
    """FALSIFIER: the old table named none of these, so each was refused and the attorney was asked."""
    assert kinds_named("In the answer, deny each paragraph.") == ("answer",)
    assert kinds_named("In our minors' compromises, list the guardian first.") == (
        "minors_compromise",
    )
    assert kinds_named("Every trial binder opens with the witness list.") == ("trial_binder",)


def test_a_longer_phrase_takes_its_words_from_a_shorter_kind() -> None:
    """ "Answers to interrogatories" are discovery responses, never the Answer pleading."""
    assert kinds_named("Our answers to interrogatories are verified.") == ("discovery_response",)
    assert kinds_named("In cross-complaints, plead each cause separately.") == ("cross_complaint",)


def test_a_phrase_naming_two_kinds_yields_both() -> None:
    got = kinds_named("In complaints and trial binders, number the exhibits.")
    assert set(got) == {"complaint", "trial_binder"} and len(got) == 2


def test_a_phrase_naming_no_kind_names_none() -> None:
    assert kinds_named("Keep everything shorter from now on.") == ()


# ---- words naming no kind: recorded unresolved, applied to nobody, never asked ------------


def test_the_unresolved_reach_is_no_kind_of_the_list() -> None:
    assert wording_rules.UNRESOLVED_KIND not in kinds_list.KEYS
    assert wording_rules_store.KIND_SLUG.match(wording_rules.UNRESOLVED_KIND)


def test_a_rule_naming_no_kind_passes_the_gate_as_unresolved_with_no_ask() -> None:
    for subject in (_subject(), _subject(doc_kinds=["memo"])):
        verdict = rule_reach.check(subject, "Keep everything shorter.", None)
        assert verdict.refusal == ""
        assert verdict.kinds == (wording_rules.UNRESOLVED_KIND,)
    assert rule_reach.reach_sentence([wording_rules.UNRESOLVED_KIND], None) == ""


def test_words_naming_some_kinds_still_refuse_a_reach_past_them() -> None:
    """Recognised words behave as before: the proposal is held to what they name."""
    verdict = rule_reach.check(
        _subject(doc_kinds=["memo", "letter"]), "In memos, keep it short.", None
    )
    assert "names only" in verdict.refusal and "ask" not in verdict.refusal.lower()
    assert rule_reach.check(
        _subject(doc_kinds=["memo"]), "In memos, keep it short.", None
    ).kinds == ("memo",)


def _store(spec_dir: Path, rules: list[dict[str, Any]]) -> None:
    path = spec_dir / wording_rules_store.WORDING_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps(
        {"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": rules}
    ).encode()
    path.write_bytes(blob)
    entry = {wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}}
    (spec_dir / "manifest.json").write_text(
        json.dumps({wording_rules_store.MANIFEST_KEY: entry}), "utf-8"
    )


def test_an_unresolved_rule_is_stored_and_selected_for_no_kind(tmp_path: Path, monkeypatch) -> None:
    seat = tmp_path / "customer.yaml"
    seat.write_text("logic_in_code:\n  wording_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(seat))
    reach, errors = wording_rules.reach_fields(
        {"doc_kinds": [wording_rules.UNRESOLVED_KIND]}, "item"
    )
    assert errors == [] and reach["doc_kinds"] == [wording_rules.UNRESOLVED_KIND]
    _reach, mixed = wording_rules.reach_fields(
        {"doc_kinds": [wording_rules.UNRESOLVED_KIND, "memo"]}, "item"
    )
    assert mixed, "unresolved is the rule's only kind"
    rule = {
        "rule_id": "u1",
        "doc_kinds": [wording_rules.UNRESOLVED_KIND],
        "text": "Keep everything shorter.",
    }
    other = {"rule_id": "m1", "doc_kinds": ["memo"], "text": "Memo words."}
    spec = tmp_path / "specs"
    _store(spec, [rule, other])
    store = wording_rules_store.read(spec)
    assert store.status == wording_rules_store.OK, store.reason
    for kind in wording_rules_store.KINDS:
        assert all(
            r["rule_id"] != "u1" for r in wording_rules_store.applicable(store.rules, kind)
        ), kind
    assert wording_rules.lane_truth("u1", wording_rules.RULE_CLASS) is None
