"""A stored rule for a kind this release does not know is kept, said, and harms nothing (2026-12-23).

The overlay's twin of the jobs runner's ``test_wording_rules_unknown_kind.py``:
the same reader, plus the words a stored kind is said in. The kind used here,
``fee_addendum``, appears nowhere in production code. Names are made up.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from shared import wording_rules_store

UNKNOWN = "fee_addendum"
KNOWN = "memo"


def _rule(rule_id: str, kinds: list[str], words: str) -> dict[str, Any]:
    return {"rule_id": rule_id, "text": words, "wording": [words], "doc_kinds": kinds}


KNOWN_RULES = [_rule(f"r{i}", [KNOWN], f"Rule {i} words.") for i in (1, 2, 3)]


@pytest.fixture
def spec_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    seat = tmp_path / "customer.yaml"
    seat.write_text("logic_in_code:\n  wording_rules: enforce\n", "utf-8")
    monkeypatch.setenv("SMD_CUSTOMER_YAML_PATH", str(seat))
    d = tmp_path / "specs"
    monkeypatch.setenv("SMD_SPEC_DIR", str(d))
    return d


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


def test_the_store_keeps_the_rule_and_serves_the_known_ones_as_before(spec_dir):
    assert UNKNOWN not in wording_rules_store.KINDS
    _store(spec_dir, [_rule("u1", [UNKNOWN], "Unknown words."), *KNOWN_RULES])
    store = wording_rules_store.read(spec_dir)
    assert store.status == wording_rules_store.OK
    served = wording_rules_store.applicable(store.rules, KNOWN)
    assert served == KNOWN_RULES
    assert not any(
        r["rule_id"] == "u1"
        for kind in wording_rules_store.KINDS
        for r in wording_rules_store.applicable(store.rules, kind)
    )


def test_every_place_a_kind_is_said_takes_an_unknown_one():
    assert wording_rules_store.kind_words(UNKNOWN) == ("fee addendum", "fee addendum")
    assert wording_rules_store.kinds_said([UNKNOWN]) == "fee addendum"
    assert wording_rules_store.kinds_said([UNKNOWN, KNOWN]) == "memos and fee addendum"


@pytest.mark.parametrize("bad", ["Fee Addendum!", "fee-addendum", "1fee", "x" * 41])
def test_a_malformed_kind_is_still_a_broken_file(spec_dir, bad):
    _store(spec_dir, [_rule("b1", [bad], "Bad words."), *KNOWN_RULES])
    assert wording_rules_store.read(spec_dir).status == wording_rules_store.UNUSABLE
    assert wording_rules_store.kinds_said([bad, KNOWN]) == "memos"


def test_known_only_words_are_as_before():
    """What origin/main said, byte for byte."""
    assert (
        wording_rules_store.kinds_said(["memo", "mediation_brief"]) == "mediation briefs and memos"
    )
    assert (
        wording_rules_store.kinds_said(["letter", "osc_response", "memo"])
        == "memos, responses to an Order to Show Cause and letters"
    )


@pytest.mark.parametrize("scope", ["salvage claims and their amendments", None])
def test_a_rule_kept_as_it_was_said_is_read_and_no_code_selects_it_for_a_kind(spec_dir, scope):
    """Which documents its words cover is judged by whoever makes one. One with no words for that is read too."""
    assert wording_rules_store.AS_SAID not in wording_rules_store.KINDS
    rule = _rule("s1", [wording_rules_store.AS_SAID], "Said words.")
    _store(spec_dir, [{**rule, "scope": scope} if scope else rule, *KNOWN_RULES])
    store = wording_rules_store.read(spec_dir)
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
def test_a_bad_scope_never_stops_every_other_rule(spec_dir, scope):
    """FALSIFIER: one malformed scope made the whole store unusable, and every job on the seat stopped."""
    said = {**_rule("s1", [wording_rules_store.AS_SAID], "Said words."), "scope": scope}
    _store(spec_dir, [said, *KNOWN_RULES])
    store = wording_rules_store.read(spec_dir)
    assert store.status == wording_rules_store.OK and len(store.rules) == 1 + len(KNOWN_RULES)
