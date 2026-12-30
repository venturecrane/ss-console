"""A number joined by any one dash is the same number to every check (2026-12-30).

Until the dash rule went, an em dash anywhere refused the whole message, and so hid
that the checks for case numbers, dates and Social Security numbers knew only "-".
A dash with a space beside it, or between words, is punctuation and joins nothing.
"""

from __future__ import annotations

import pytest
from records_contract.dashes import DASHES

from shared import (
    matter_binding,
    matter_gate,
    output_checklist,
)
from shared.identifier_filter import IdKind, ProvenanceRegister, check
from tests.conftest import load_plugin

JOINED = {
    "a matter number": ("The matter is 2026{d}PI{d}104 now.", IdKind.CASE_NUMBER),
    "a court number": ("Filed as 1:24{d}cv{d}01234 today.", IdKind.CASE_NUMBER),
    "a short number": ("Case No. 24{d}12345 was filed.", IdKind.CASE_NUMBER),
    "an SSN": ("His number is 123{d}45{d}6789.", IdKind.SSN),
    "an A-number": ("Her file is A{d}123{d}456{d}789.", IdKind.A_NUMBER),
    "a date, year first": ("The hearing is 2026{d}03{d}04.", IdKind.DATE),
    "a date, month first": ("The hearing is 3{d}4{d}2026.", IdKind.DATE),
}
ALL = "-" + DASHES


def _kinds(body: str, read: str = "") -> set[IdKind]:
    register = ProvenanceRegister()
    register.add_read_text(read)
    return {hit.kind for hit in check(body, register).unverified}


@pytest.mark.parametrize("dash", ALL)
@pytest.mark.parametrize("name", JOINED)
def test_a_value_nobody_read_is_found_whichever_dash_joins_it(name: str, dash: str) -> None:
    text, kind = JOINED[name]
    assert _kinds(text.format(d=dash)) == {kind}


@pytest.mark.parametrize("dash", DASHES)
@pytest.mark.parametrize("name", JOINED)
def test_a_value_read_with_one_dash_may_be_written_with_another(name: str, dash: str) -> None:
    text, _kind = JOINED[name]
    assert _kinds(text.format(d=dash), read=text.format(d="-")) == set()
    assert _kinds(text.format(d="-"), read=text.format(d=dash)) == set()


@pytest.mark.parametrize("dash", DASHES)
def test_a_dash_after_a_value_still_ends_it(dash: str) -> None:
    """Folded alone, "2026-03-04-moved" is no date, so the text is read as written too."""
    assert _kinds(f"It was 2026-03-04{dash}2026-03-09.") == {IdKind.DATE}
    assert _kinds(f"The hearing on 2026-03-04{dash}5 people came.") == {IdKind.DATE}
    assert matter_gate.cited_matters(f"PI-2026{dash}12 visits") >= {"PI-2026"}


@pytest.mark.parametrize(
    "text",
    [
        "Call 602{d}555{d}1212.",
        "See pages 318{d}320 of the file.",
        "The offer rose from $50,000{d}$75,000.",
        "The hearing is March 14 {d} 1600 Broadway, third floor.",
        "He was seen in March {d} twice.",
        "The well{d}known surgeon agreed.",
    ],
)
@pytest.mark.parametrize("dash", ALL)
def test_other_joined_words_and_numbers_are_not_identifiers(text: str, dash: str) -> None:
    assert _kinds(text.format(d=dash)) == set()


def test_the_written_value_is_what_a_person_is_shown() -> None:
    body = "The matter is 2026\u2014PI\u2014104 now."
    (hit,) = check(body, ProvenanceRegister()).unverified
    assert hit.raw == "2026\u2014PI\u2014104" == body[slice(*hit.span)]


@pytest.mark.parametrize("dash", ALL)
def test_a_wrong_pairing_is_found_whichever_dash_joins_it(dash: str) -> None:
    register = ProvenanceRegister()
    register.add_record("2026-PI-101", ["2026-08-06"])
    register.add_record("2026-PI-105", ["2026-09-09"])
    body = f"Matter 2026{dash}PI{dash}105, deposition 2026{dash}08{dash}06"
    assert {h.kind for h in check(body, register).unverified} == {IdKind.PAIR}


@pytest.mark.parametrize("dash", ALL)
def test_the_non_party_check_sees_the_matter(dash: str) -> None:
    sid = f"dash-{ord(dash)}"
    membership = matter_binding.membership_for(sid)
    membership.add("m-1", ["party@example.com"], complete=True)
    membership.add_alias("2026-PI-104", "m-1")
    for body in (f"About 2026{dash}PI{dash}104.", f"About 2026{dash}pi{dash}104."):
        verdict = matter_gate.evaluate(
            session_id=sid, body=body, recipients={"stranger@example.com"}
        )
        assert verdict.should_withhold
        verdict = matter_gate.evaluate(session_id=sid, body=body, recipients={"party@example.com"})
        assert not verdict.should_withhold


@pytest.mark.parametrize("dash", ALL)
@pytest.mark.parametrize(
    ("text", "rule"),
    [
        ("Booked for 2026{d}10{d}23T19:00:00Z.", "iso_timestamp"),
        ("It is 4f3a2b1c{d}1234{d}4abc{d}9def{d}1234567890ab.", "internal_id"),
        ("Reply ACK{d}7F3K2Q to close it.", "internal_id"),
    ],
)
def test_the_local_time_and_internal_id_rules(text: str, rule: str, dash: str) -> None:
    broken = output_checklist.check(text.format(d=dash), output_checklist.STAFF_SEND)
    assert [v.rule for v in broken] == [rule]


MONTHS_AND_NAMES = [
    "Responses are due January 5{d}2026-PI-104.",
    "He came June 3{d}2000 pages of bills.",
    "He hit it March 14{d}2019 Honda.",
    "The matter{d}2026-PI-104{d}is open.",
    "2026-PI-104{d}Demand letter.",
    "He was treated for it{d}2019-2023{d}at the clinic.",
    "See Exhibit A{d}2026-03-04.",
    "Unit A{d}602 555 1212.",
]


@pytest.mark.parametrize("dash", [*DASHES, *(f" {d} " for d in ALL)])
@pytest.mark.parametrize("text", MONTHS_AND_NAMES)
def test_a_dash_between_two_things_makes_no_new_number(text: str, dash: str) -> None:
    """FALSIFIER: fold every dash to a hyphen, as the first version did."""
    read = "Matter 2026-PI-104, 2026-03-04."
    assert _kinds(text.format(d=dash), read) == set()


def test_two_kinds_of_dash_are_not_one_number() -> None:
    for body in ("Exhibit A\u20142026-01-04-1", "it\u20142019\u20132023", "12\u201414-26 Main"):
        assert _kinds(body) == set()


ENTITIES = ("-", "&#45;", "&ndash;", "&mdash;", "&#8212;", "&#x2014;", "&#8209;", "&minus;")


@pytest.mark.parametrize("entity", ENTITIES)
def test_html_is_checked_as_the_reader_sees_it(entity: str) -> None:
    """Every reading of a message's body, and the message itself is left as written."""
    outbound = load_plugin("hermes-smd-trust").outbound
    relay = load_plugin("hermes-smd-reply").relay
    page = f"<p>It is 2026{entity}PI{entity}104, 123{entity}45{entity}6789.</p>"
    args = {"text": "Hi.", "html": page}
    for read in (
        outbound._extract_send_body(args),
        outbound._extract_draft_scan_text(args),
        outbound._extract_body({"html": page}) or "",
        relay.draft_body(args)[0],
        matter_gate.body_from_args(args),
    ):
        assert _kinds(read) == {IdKind.CASE_NUMBER, IdKind.SSN}
        assert matter_gate.cited_matters(read) == {"2026-PI-104"}
    assert args["html"] == page == relay.draft_body(args)[2]


def test_html_is_decoded_once() -> None:
    """What a reader sees as "&mdash;" stays those characters."""
    assert matter_gate.body_from_args({"html": "2026&amp;mdash;PI"}) == "2026&mdash;PI"
