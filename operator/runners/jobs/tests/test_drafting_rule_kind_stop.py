"""A frozen rule's own kind stops the job before spend, with no hand list (2026-12-03).

Rule intake stores each rule's kind, checked by code. A rule of kind ``none``
(no code applies it) stops a response job planning a set it covers; one of kind
``exhibits`` stops every set but production, which drafts only while the exhibit
build is on; every other kind stops nothing. A hand entry naming the rule keeps
today's behaviour; one carrying ``kind:`` overrides the stored kind on its set
types. Every id and sentence is invented.
"""

from __future__ import annotations

import ast
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from jobs import firm_wording, wording_rules_store
from jobs.drafting import exhibit_stage, finish, outcome, rules_uncoded
from jobs.drafting.set_types import SET_TYPES

RESPONSE = "discovery_response"
FORM, PROD, SPECIAL, ADMIT = (
    "form_interrogatories",
    "requests_for_production",
    "special_interrogatories",
    "requests_for_admission",
)
RID, ALIAS = "c0ffee01", "c0ffee00"


def _rule(kind: str | None, *, set_types: list[str] | None = None, **more: Any) -> dict[str, Any]:
    r: dict[str, Any] = {
        "rule_id": RID,
        "text": "an invented rule asking for something to be made",
        "wording": ["an invented rule asking for something to be made"],
        "doc_kinds": [RESPONSE],
        "attorney": None,
        "at": "2026-12-03T17:00:00Z",
        **more,
    }
    if kind is not None:
        r["kind"] = kind
    if set_types is not None:
        r["set_types"] = set_types
    return r


def _run(tmp_path: Path, rules: list[dict[str, Any]], variants: list[str], firm_data: dict | None = None) -> Any:
    body = {"kind": RESPONSE, "attorney": None, "reader": None, "rules": rules}
    (tmp_path / firm_wording.FILE).write_text(json.dumps(body, indent=1, sort_keys=True), encoding="utf-8")
    units = [finish.Unit(f"set-{i}", "x", v, None, tmp_path) for i, v in enumerate(variants, 1)]
    return SimpleNamespace(data=tmp_path, firm=SimpleNamespace(data=firm_data or {}), units=lambda: units)


def _stop(run: Any) -> str:
    with pytest.raises(outcome.DraftingFailed) as got:
        rules_uncoded.before_spend(run)
    reason = str(got.value)
    assert outcome.REASON.match(reason) and reason.startswith("rule_uncoded: ")
    assert "invented rule" not in reason  # ids, kinds and set types only
    return reason


def test_the_kinds_are_the_stores():
    assert wording_rules_store.RULE_KINDS == ("written", "word_search", "layout", "judgment", "exhibits", "none")


def test_a_rule_of_kind_none_stops_with_no_hand_list_naming_id_kind_and_set_type(tmp_path):
    reason = _stop(_run(tmp_path, [_rule("none")], [SPECIAL]))
    assert f"rule {RID} (none) on {SPECIAL}" in reason


def test_a_kind_none_rule_stops_only_the_set_types_it_covers(tmp_path):
    rules_uncoded.before_spend(_run(tmp_path, [_rule("none", set_types=[FORM])], [PROD, SPECIAL]))
    reason = _stop(_run(tmp_path, [_rule("none", set_types=[FORM])], [PROD, FORM]))
    assert f"rule {RID} (none) on {FORM}" in reason and PROD not in reason


def test_a_kind_none_rule_with_no_set_types_covers_all_four(tmp_path):
    reason = _stop(_run(tmp_path, [_rule("none")], list(SET_TYPES)))
    assert all(f"rule {RID} (none) on {t}" in reason for t in SET_TYPES)


def test_exhibits_stops_with_the_build_off_and_passes_on_production_with_it_on(tmp_path, monkeypatch):
    monkeypatch.setattr(exhibit_stage, "on", lambda _firm: False)
    assert f"rule {RID} (exhibits) on {PROD}" in _stop(_run(tmp_path, [_rule("exhibits")], [PROD]))
    monkeypatch.setattr(exhibit_stage, "on", lambda _firm: True)
    rules_uncoded.before_spend(_run(tmp_path, [_rule("exhibits")], [PROD]))  # no stop
    reason = _stop(_run(tmp_path, [_rule("exhibits")], [PROD, ADMIT]))
    assert f"rule {RID} (exhibits) on {ADMIT}" in reason and PROD not in reason


@pytest.mark.parametrize("kind", ["written", "word_search", "layout", "judgment"])
def test_every_other_kind_stops_nothing(tmp_path, kind):
    rules_uncoded.before_spend(_run(tmp_path, [_rule(kind)], list(SET_TYPES)))


def test_a_hand_kind_entry_lifts_the_stored_kinds_stop_on_its_set_types(tmp_path):
    entry = {"rule_id": RID, "set_types": [SPECIAL], "kind": "written"}
    assert rules_uncoded.validate([entry]) == []
    hand = {rules_uncoded.KEY: [entry]}
    rules_uncoded.before_spend(_run(tmp_path, [_rule("none")], [SPECIAL], hand))  # lifted
    reason = _stop(_run(tmp_path, [_rule("none")], [SPECIAL, FORM], hand))
    assert f"rule {RID} (none) on {FORM}" in reason and SPECIAL not in reason


def test_a_hand_kind_entry_can_stop_a_rule_stored_without_one(tmp_path):
    hand = {rules_uncoded.KEY: [{"rule_id": RID, "set_types": [FORM], "kind": "none"}]}
    assert f"rule {RID} (none) on {FORM}" in _stop(_run(tmp_path, [_rule(None)], [FORM, PROD], hand))


def test_a_hand_entry_by_alias_keeps_todays_stop_and_overrides_the_kind(tmp_path):
    """A rule a hand entry without ``kind`` names (here by its alias) is the
    hand list's alone: its stop reads as today's, not the kind's."""
    hand = {rules_uncoded.KEY: [{"rule_id": ALIAS, "set_types": [PROD]}]}
    reason = _stop(_run(tmp_path, [_rule("none", aliases=[ALIAS])], [PROD, SPECIAL], hand))
    assert reason == f"rule_uncoded: the firm's rule(s) {ALIAS} on {PROD} have no code yet; stopped before drafting"


def test_the_exhibit_build_entry_never_releases_a_rule_the_seat_stored_as_none(tmp_path, monkeypatch):
    """Review 2026-12-04: "exhibits plus an index" is stored ``none``; a hand
    ``coded_by: exhibits_build`` entry, with the build on, still stops it."""
    monkeypatch.setattr(exhibit_stage, "on", lambda _firm: True)
    hand = {rules_uncoded.KEY: [{"rule_id": RID, "set_types": [PROD], "coded_by": "exhibits_build"}]}
    assert rules_uncoded.validate(hand[rules_uncoded.KEY]) == []
    reason = _stop(_run(tmp_path, [_rule("none")], [PROD], hand))
    assert f"rule {RID} (none) on {PROD}" in reason
    rules_uncoded.before_spend(_run(tmp_path, [_rule("exhibits")], [PROD], hand))  # released
    rules_uncoded.before_spend(_run(tmp_path, [_rule(None)], [PROD], hand))  # today's release


def test_no_kind_and_no_hand_entry_stops_nothing(tmp_path):
    rules_uncoded.before_spend(_run(tmp_path, [_rule(None)], list(SET_TYPES)))


def test_a_hand_list_with_no_kinds_gives_todays_bytes(tmp_path):
    hand = {rules_uncoded.KEY: [{"rule_id": RID, "set_types": [PROD]}]}
    reason = _stop(_run(tmp_path, [_rule(None)], [PROD], hand))
    assert reason == f"rule_uncoded: the firm's rule(s) {RID} on {PROD} have no code yet; stopped before drafting"


@pytest.mark.parametrize(
    "entry",
    [
        {"rule_id": RID, "set_types": [PROD], "kind": "sometimes"},
        {"rule_id": RID, "set_types": [PROD], "kind": "none", "coded_by": "exhibits_build"},
        {"rule_id": RID, "kind": "written"},
    ],
)
def test_a_malformed_hand_kind_entry_is_refused(entry):
    assert rules_uncoded.validate([entry])


def test_freeze_carries_the_stored_kind(tmp_path, monkeypatch):
    """The job's frozen record keeps each rule's kind, as the store wrote it."""
    import hashlib

    spec = tmp_path / "specs"
    wording = {"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": [_rule("none")]}
    blob = json.dumps(wording).encode()
    target = spec / wording_rules_store.WORDING_REL
    target.parent.mkdir(parents=True)
    target.write_bytes(blob)
    manifest = {
        wording_rules_store.MANIFEST_KEY: {
            wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}
        }
    }
    (spec / wording_rules_store.MANIFEST).write_text(json.dumps(manifest))
    monkeypatch.setenv(firm_wording.ENV_DIR, str(spec))
    monkeypatch.setattr(firm_wording, "switched_on", lambda: True)
    data = tmp_path / "job"
    data.mkdir()
    (rule,) = firm_wording.freeze(data, RESPONSE, None)
    assert rule["kind"] == "none"
    assert firm_wording.frozen(data)[0]["kind"] == "none"


def test_the_runner_store_copy_is_the_overlays():
    root = Path(__file__).resolve().parents[3]
    overlay = root / "hermes-smd-overlay" / "shared" / "wording_rules_store.py"
    runner = root / "runners" / "jobs" / "jobs" / "wording_rules_store.py"
    assert overlay.read_bytes() == runner.read_bytes()
    for node in ast.parse(runner.read_text("utf-8")).body:
        if isinstance(node, ast.AnnAssign) and getattr(node.target, "id", "") == "RULE_KINDS":
            assert tuple(ast.literal_eval(node.value)) == wording_rules_store.RULE_KINDS
            break
    else:
        raise AssertionError("RULE_KINDS not found")
