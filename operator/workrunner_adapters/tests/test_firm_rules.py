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


# Whose rules a document follows: the firm's, and the requesting attorney's (2026-12-09). Almost every rule a
# real firm recorded was one attorney's, and rules.txt carried none of them. Names invented.
SCOPED = {
    "schema_version": 1,
    "rules": [
        {
            "rule_id": "w1",
            "text": "Firm-wide: number every page.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
        },
        {
            "rule_id": "w2",
            "text": "Mine: underline each heading.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "attorney": "Pat  Asker",
        },
        {
            "rule_id": "w3",
            "text": "Another's: sign as the partner.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "attorney": "Lee Other",
        },
        {
            "rule_id": "w4",
            "text": "For opposing counsel: no first names.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "reader": "opposing_counsel",
        },
        {
            "rule_id": "w5",
            "text": "For the client: plain words.",
            "wording": ["x"],
            "doc_kinds": ["discovery_response"],
            "reader": "client",
        },
    ],
}
ROSTER = {
    "schema_version": 1,
    "attorneys": [
        {"name": "Pat Asker", "emails": ["pat@firm.example"]},
        {"name": "Lee Other", "emails": ["lee@firm.example"]},
    ],
}


def _lines(attorney: str | None, reader: str | None = None) -> list[str]:
    text, _count = firm_rules.compose("discovery_response", json.dumps(SCOPED).encode(), b"", attorney, reader)
    return text.splitlines()[2:]


def test_the_requesting_attorneys_own_rule_is_included_beside_the_firm_wide_ones() -> None:
    lines = _lines("pat asker")
    assert "1. [wording] Firm-wide: number every page." in lines
    assert "2. [wording] Mine: underline each heading." in lines


def test_a_rule_scoped_to_another_attorney_is_never_included() -> None:
    assert not any("Another's" in line for line in _lines("Pat Asker"))
    assert not any("Mine" in line or "Another's" in line for line in _lines(None))


def test_firm_wide_rules_stay_included_and_a_reader_rule_only_for_the_kinds_reader() -> None:
    lines = _lines("Pat Asker", "opposing_counsel")
    assert lines[0] == "1. [wording] Firm-wide: number every page."
    assert any("no first names" in line for line in lines)
    assert not any("plain words" in line for line in lines)
    assert any("number every page" in line for line in _lines(None))


def test_the_requester_is_the_roster_attorney_with_that_email_else_nobody() -> None:
    roster = json.dumps(ROSTER).encode()
    assert firm_rules.attorney_of(roster, " PAT@firm.example ") == "Pat Asker"
    assert firm_rules.attorney_of(roster, "someone@else.example") is None
    assert firm_rules.attorney_of(b"", "pat@firm.example") is None  # no roster installed: firm-wide rules only
    assert firm_rules.attorney_of(b"{not json", "pat@firm.example") is None  # unreadable: never a guess


def test_the_seat_reads_the_roster_and_writes_the_requesters_rules(monkeypatch: object, tmp_path: object) -> None:
    from pathlib import Path

    from workrunner_adapters import seat_calls

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[3], log=lambda _line: None)
    files = {"wording.json": json.dumps(SCOPED).encode(), firm_rules.roster_path(): json.dumps(ROSTER).encode()}
    seat._read_file = lambda path: files.get(path) or files.get(Path(path).name)  # type: ignore[method-assign]
    dest = Path(str(tmp_path)) / "rules.txt"
    got = seat("rules", {"kind": "discovery_response", "dest": str(dest), "requester": "pat@firm.example"})
    text = dest.read_text(encoding="utf-8")
    assert got["ok"] and "Firm-wide: number every page." in text and "Mine: underline each heading." in text
    assert "Another's" not in text and "plain words" not in text


def test_a_discovery_response_is_written_for_opposing_counsel() -> None:
    import pytest

    pytest.importorskip("operator_connector_sdk.library.readers", reason="the registry is the jobs venv's")
    assert firm_rules.reader_of("discovery_response") == "opposing_counsel"
