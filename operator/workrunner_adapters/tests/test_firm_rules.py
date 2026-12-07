"""The firm's rules for one kind: wording and layout, the ones whose reach covers the kind, numbered once."""

from __future__ import annotations

import json

from workrunner_adapters import firm_rules

WORDING = {
    "schema_version": 1,
    "rules": [
        {
            "rule_id": "w1",
            "text": "Never cite the medical records.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
        },
        {"rule_id": "w2", "text": "Say plaintiff, not claimant.", "wording": ["x"], "doc_kinds": ["memo"]},
        {
            "rule_id": "w3",
            "text": "Sign as the partner.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "attorney": "A. Partner",
        },
    ],
}
LAYOUT = {
    "schema_version": 2,
    "rules": [
        {"rule_id": "l1", "doc_classes": [], "compiled": [{"text": "Use 12 point type."}], "prose": []},
        {"rule_id": "l2", "doc_classes": ["mediation_brief"], "compiled": [{"text": "Double space."}], "prose": []},
        {
            "rule_id": "l3",
            "doc_classes": ["discovery_response"],
            "compiled": [],
            "prose": [{"text": "Bold each heading.", "reason": "r"}],
        },
    ],
}


def test_only_the_rules_that_reach_the_kind_numbered_with_their_type_and_own_text() -> None:
    text, count = firm_rules.compose("discovery_response", json.dumps(WORDING).encode(), json.dumps(LAYOUT).encode())
    assert count == 3
    assert text.splitlines()[2:] == [
        "1. [wording] Never cite the medical records.",
        "2. [layout] Use 12 point type.",
        "3. [layout] Bold each heading.",
    ]


def test_no_store_says_so_plainly() -> None:
    assert firm_rules.compose("discovery_response", b"", b"") == (firm_rules.NONE_RECORDED + "\n", 0)
