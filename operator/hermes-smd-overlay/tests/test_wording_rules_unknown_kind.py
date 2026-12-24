"""A stored rule for a kind this release does not know is kept, said, and harms nothing (2026-12-23).

The overlay's twin of the jobs runner's ``test_wording_rules_unknown_kind.py``:
the same reader, plus the places the overlay turns a stored kind into words (the
install letter, the reach sentence, the read-back). The kind used here,
``fee_addendum``, appears nowhere in production code. Names are made up.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from shared import rule_reach, wording_letter, wording_rules, wording_rules_store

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
    assert store.unknown_kind_rules == 1
    served = wording_rules_store.applicable(store.rules, KNOWN)
    assert served == KNOWN_RULES
    assert not any(
        r["rule_id"] == "u1"
        for kind in wording_rules_store.KINDS
        for r in wording_rules_store.applicable(store.rules, kind)
    )


def test_lane_truth_reads_a_store_holding_an_unknown_kind(spec_dir):
    _store(spec_dir, [_rule("u1", [UNKNOWN], "Unknown words."), *KNOWN_RULES])
    assert wording_rules.lane_truth("r1", "work_product") == {
        "read": [KNOWN],
        "unread": [],
        "attorney": None,
    }
    assert wording_rules.lane_truth("u1", "work_product") is None


def test_a_mixed_rule_is_read_for_its_known_kind_and_says_the_other(spec_dir):
    _store(spec_dir, [_rule("m1", [KNOWN, UNKNOWN], "Mixed words.")])
    truth = wording_rules.lane_truth("m1", "work_product")
    assert truth == {"read": [KNOWN], "unread": [UNKNOWN], "attorney": None}
    pages: list[tuple[str, str]] = []
    out = wording_letter.letter(
        "m1",
        "Mixed words.",
        "tag",
        "admin@firm.example",
        "work_product",
        compose=lambda _body, *_a, **kw: f"next {kw['kinds']}|{kw['unread']}",
        clause_truth=lambda *_a: None,
        clause_letter=lambda *_a: ("", ""),
        page=lambda *a: pages.append(a),
    )
    assert out is not None
    assert "next memo|" in out[1]
    assert "fee addendum" in out[1]


def test_every_place_a_kind_is_said_takes_an_unknown_one():
    assert wording_rules_store.kind_words(UNKNOWN) == ("fee addendum", "fee addendum")
    assert wording_rules_store.kinds_said([UNKNOWN]) == "fee addendum"
    assert wording_rules_store.kinds_said([UNKNOWN, KNOWN]) == "memos and fee addendum"
    assert wording_letter._singular_list([KNOWN, UNKNOWN]) == "memo or fee addendum"
    assert "fee addendum" in rule_reach.reach_sentence([UNKNOWN], None)


@pytest.mark.parametrize("bad", ["Fee Addendum!", "fee-addendum", "1fee", "x" * 41])
def test_a_malformed_kind_is_still_a_broken_file(spec_dir, bad):
    _store(spec_dir, [_rule("b1", [bad], "Bad words."), *KNOWN_RULES])
    assert wording_rules_store.read(spec_dir).status == wording_rules_store.UNUSABLE
    assert wording_rules.lane_truth("r1", "work_product") is None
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
    assert wording_letter._singular_list(["memo", "mediation_brief"]) == "mediation brief or memo"
    assert rule_reach.reach_sentence(["memo"], None) == (
        "(This rule covers memos, for any attorney, for any reader, and nothing else.)"
    )
    assert rule_reach.reach_sentence([], None) == ""
