"""The Knowledge Base's one question, asked inside the Broker: what applies to this kind of work for this person.

On a store written as the seat's root writer leaves it. Every person, kind and sentence is invented.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest
from operator_connector_sdk.library import roster
from workspace_broker import seat_layout

from core.caretaker import firm_forms
from core.knowledge_base import knowledge_base, store_limits
from core.knowledge_base import wording_rules_store as store

AVERY, BLAKE, K = "avery@firm.example", "blake@firm.example", "stock_list"
RULES: list[dict[str, Any]] = [
    {"rule_id": "00000001", "text": "Keep it to one page.", "doc_kinds": [K]},
    {"rule_id": "00000002", "text": "Oldest first.", "doc_kinds": [K], "person": AVERY, "attorney": "Avery Quill"},
    {"rule_id": "00000003", "text": "On the one.", "doc_kinds": [K], "subject": "W-7"},
    {"rule_id": "00000004", "text": "Be formal.", "doc_kinds": [K], "reader": "vendor"},
]


@pytest.fixture
def seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    specs, people = tmp_path / "specs", tmp_path / "attorneys"
    (specs / store.WORDING_REL).parent.mkdir(parents=True)
    people.mkdir()
    blob = json.dumps({"rules": RULES}).encode()
    (specs / store.WORDING_REL).write_bytes(blob)
    named = {store.WORDING_REL: {"sha256": hashlib.sha256(blob).hexdigest()}}
    (specs / store.MANIFEST).write_text(json.dumps({store.MANIFEST_KEY: named}))
    listed = [{"name": "Avery Quill", "emails": [AVERY]}, {"name": "Blake Orr", "emails": [BLAKE]}]
    (people / roster.FILE_NAME).write_text(json.dumps({"schema_version": 1, "attorneys": listed}))
    monkeypatch.setattr(seat_layout, "SPECS", str(specs))
    monkeypatch.setenv(roster.DIR_ENV, str(people))
    return tmp_path


def given(person: str, **about: str) -> set[str]:
    return {s["words"][0] for s in knowledge_base.for_task(person, K, **about)["standards"]}


def test_a_persons_rule_reaches_them_alone(seat: Path) -> None:
    everybodys = {"Keep it to one page.", "Be formal."}
    assert given(AVERY) == given("avery  quill") == everybodys | {"Oldest first."}
    assert given(BLAKE) == given("") == everybodys


def test_the_reader_and_the_piece_of_work_narrow_it(seat: Path) -> None:
    assert given("", subject="W-7", reader="owners") == {"Keep it to one page.", "On the one."}


@pytest.mark.parametrize(("person", "unread"), [(AVERY, ["people"]), ("", [])])
def test_a_roster_that_cannot_be_read_is_said_when_a_person_was_asked_about(
    seat: Path, person: str, unread: list[str]
) -> None:
    (seat / "attorneys" / roster.FILE_NAME).write_text("{")
    assert knowledge_base.for_task(person, K)["unread"] == unread


def test_a_rule_file_nobody_vouches_for_is_said_and_never_given(seat: Path) -> None:
    (seat / "specs" / store.WORDING_REL).write_text(json.dumps({"rules": []}))
    got = knowledge_base.for_task(AVERY, K)
    assert got["standards"] == [] and got["unread"] == ["wording"]


def test_the_root_writer_and_the_broker_hold_one_limit() -> None:
    assert firm_forms.MAX_ADJUSTMENTS is store_limits.MAX_ADJUSTMENTS


@pytest.mark.parametrize(
    ("kind", "set_type", "code"),
    [
        ("memo", None, None),
        ("notice_of_lien_example", None, None),
        ("discovery_set", "requests_for_admission", None),
        ("demand_letter", None, "kind_has_no_examples"),
        ("Notice Of Lien", None, "kind_has_no_examples"),
        ("discovery_set", None, "set_type_required"),
        ("discovery_set", "form_interrogatories", "set_type_not_for_kind"),
        ("memo", "requests_for_admission", "set_type_not_for_kind"),
    ],
)
def test_which_examples_are_taken(kind: str, set_type: str | None, code: str | None) -> None:
    refused = store_limits.example_refusal(kind, set_type)
    assert (refused and refused[0]) == code
