"""A stored rule for a kind this release does not know stops no job (2026-12-23).

The image and the jobs bundle are released apart and either can be rolled back,
so this reader can meet a ``wording.json`` a newer writer made. One rule naming
a kind outside ``KINDS`` used to make the whole file UNUSABLE, and every job of
every kind was held ``rule_store_unusable``. Now such a rule is kept and selected
by nobody; only a malformed kind is a broken file. The kind used here,
``fee_addendum``, appears nowhere in production code. Names are made up.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from tasks import firm_wording, wording_rules_store

UNKNOWN = "fee_addendum"
KNOWN = "memo"

#: What the reader said for a known-only store before this change (origin/main), byte for byte.
OLD_BLOCK = (
    "## THE FIRM'S STANDING RULES (said by the firm and confirmed by it; binding on this document. "
    "Where a rule and anything above disagree, the rule is the firm's later instruction and wins)\n\n"
    "- [rule r1] Rule 1 words.\n- [rule r2] Rule 2 words.\n- [rule r3] Rule 3 words."
)


def _rule(rule_id: str, kinds: list[str], words: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "text": words, "wording": [words], "doc_kinds": kinds}


KNOWN_RULES = [_rule(f"r{i}", [KNOWN], f"Rule {i} words.") for i in (1, 2, 3)]


def _store(spec_dir: Path, rules: list[dict[str, Any]]) -> None:
    path = spec_dir / wording_rules_store.WORDING_REL
    path.parent.mkdir(parents=True, exist_ok=True)
    blob = json.dumps({"schema_version": wording_rules_store.SCHEMA_VERSION, "rules": rules}).encode()
    path.write_bytes(blob)
    manifest = {
        wording_rules_store.MANIFEST_KEY: {
            wording_rules_store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}
        }
    }
    (spec_dir / "manifest.json").write_text(json.dumps(manifest), "utf-8")


def _switch(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "customer.yaml"
    path.write_text("logic_in_code:\n  wording_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(path))


def test_the_test_kind_is_one_this_release_does_not_know():
    assert UNKNOWN not in wording_rules_store.KINDS
    assert UNKNOWN not in wording_rules_store.KIND_WORDS


def test_a_rule_for_an_unknown_kind_is_kept_and_selected_by_nobody(_spec_store):
    _store(_spec_store, [_rule("u1", [UNKNOWN], "Unknown words."), *KNOWN_RULES])
    store = wording_rules_store.read(_spec_store)
    assert store.status == wording_rules_store.OK
    assert [r["rule_id"] for r in store.rules] == ["u1", "r1", "r2", "r3"]
    assert wording_rules_store.block(wording_rules_store.applicable(store.rules, KNOWN)) == OLD_BLOCK
    for kind in wording_rules_store.KINDS:
        assert "u1" not in [r["rule_id"] for r in wording_rules_store.applicable(store.rules, kind)]


def test_a_rule_for_known_and_unknown_kinds_applies_to_its_known_kinds(_spec_store):
    _store(_spec_store, [_rule("m1", [KNOWN, UNKNOWN], "Mixed words.")])
    store = wording_rules_store.read(_spec_store)
    assert store.status == wording_rules_store.OK
    assert [r["rule_id"] for r in wording_rules_store.applicable(store.rules, KNOWN)] == ["m1"]
    assert wording_rules_store.applicable(store.rules, "depo_outline") == []


def test_freezing_a_task_does_not_hold_it(tmp_path, monkeypatch, _spec_store):
    _store(_spec_store, [_rule("u1", [UNKNOWN], "Unknown words."), *KNOWN_RULES])
    _switch(tmp_path, monkeypatch)
    data = tmp_path / "job"
    data.mkdir()
    rules = firm_wording.freeze(data, KNOWN, None)
    assert [r["rule_id"] for r in rules] == ["r1", "r2", "r3"]
    assert firm_wording.block_for(data) == OLD_BLOCK


def test_saying_an_unknown_kind_does_not_raise():
    assert wording_rules_store.kind_words(UNKNOWN) == ("fee addendum", "fee addendum")
    assert wording_rules_store.kinds_said([UNKNOWN, KNOWN]) == "memos and fee addendum"


@pytest.mark.parametrize("bad", ["Fee Addendum!", "fee-addendum", "1fee", "", "x" * 41])
def test_a_malformed_kind_still_makes_the_file_a_problem(_spec_store, bad):
    _store(_spec_store, [_rule("b1", [bad], "Bad words."), *KNOWN_RULES])
    store = wording_rules_store.read(_spec_store)
    assert store.status == wording_rules_store.UNUSABLE
    assert "b1" in store.reason


def test_a_known_only_store_reads_as_before(_spec_store):
    _store(_spec_store, KNOWN_RULES)
    assert wording_rules_store.read(_spec_store) == wording_rules_store.Store(wording_rules_store.OK, KNOWN_RULES)
    assert wording_rules_store.kinds_said(["memo", "mediation_brief"]) == "mediation briefs and memos"
    assert (
        wording_rules_store.kinds_said(["letter", "osc_response", "memo"])
        == "memos, responses to an Order to Show Cause and letters"
    )
    assert wording_rules_store.kinds_said([]) == ""


@pytest.mark.parametrize("scope", ["salvage claims and their amendments", None])
def test_a_rule_kept_as_it_was_said_is_read_and_no_code_selects_it_for_a_kind(_spec_store, scope):
    """Which documents its words cover is judged by whoever makes one. One with no words for that is read too."""
    assert wording_rules_store.AS_SAID not in wording_rules_store.KINDS
    rule = _rule("s1", [wording_rules_store.AS_SAID], "Said words.")
    _store(_spec_store, [{**rule, "scope": scope} if scope else rule, *KNOWN_RULES])
    store = wording_rules_store.read(_spec_store)
    assert store.status == wording_rules_store.OK and store.rules[0].get("scope") == scope
    for kind in wording_rules_store.KINDS:
        assert "s1" not in [r["rule_id"] for r in wording_rules_store.applicable(store.rules, kind)]


@pytest.mark.parametrize(
    ("said", "kept"),
    [("salvage  claims\n", "salvage claims"), ("some_kind", "some kind"), ("w" * 80, "w" * 80)]
    + [(bad, "") for bad in ("w" * 81, " ", "_", None, 7, ["salvage claims"])]
    + [(bad, "") for bad in ("?!", "\u200b", "a\x00b", "\u202eclaims", "claims \ud83d")],
)
def test_the_words_for_which_documents_are_kept_on_one_line(said, kept):
    assert wording_rules_store.scope_words(said) == kept


@pytest.mark.parametrize("scope", ["", " ", 7, ["claims"], "a\x00b", "w" * 500])
def test_a_bad_scope_never_stops_every_other_rule(_spec_store, scope):
    """FALSIFIER: one malformed scope made the whole store unusable, and every job on the seat stopped."""
    said = {**_rule("s1", [wording_rules_store.AS_SAID], "Said words."), "scope": scope}
    _store(_spec_store, [said, *KNOWN_RULES])
    store = wording_rules_store.read(_spec_store)
    assert store.status == wording_rules_store.OK and len(store.rules) == 1 + len(KNOWN_RULES)
