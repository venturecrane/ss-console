"""A date or case number the firm wrote in the email a turn answers was read, like one off a record (2026-12-31).

The email that opens a turn is pasted into its prompt, so no tool returned it and the identifier gate took a date
copied out of it for one nobody had read: ``hand_over_email`` was refused, and the turn spent a step on it.
``firm_captions.not_in_email`` reads that email as the gate reads a tool's result.

FALSIFIER: on the parent commit every case under "is read" here is refused. Every value is invented.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest
from core.gatekeeper import inbound, inbound_bodies

from shared import provenance, request_index
from tests.conftest import load_plugin

SENDER, SID, MID = "dana@whitfield.example", "s-1", "msg-1"
#: Far enough out that the clock never vouches for them, and never two alike.
DAY, EARLIER, NOWHERE = (
    datetime.now(timezone.utc).date() + timedelta(days=n) for n in (40, 47, 54)
)
CASE = "2031-XY-417"
HAND, DRAFT = "hand_over_email", "mcp_msgraph_mail_create_draft"
NOTE = "mcp_smokeball_create_memo"


def _long(day) -> str:
    return f"{day:%B} {day.day}, {day.year}"


@pytest.fixture
def gate():
    """The draft gate in a session that has read one of the firm's records, so an unread value is refused."""
    provenance._reset_for_tests()
    inbound_bodies._reset_for_tests()
    trust = load_plugin("hermes-smd-trust")
    trust.outbound._AUDIT_CLIENT = trust.outbound._AUDIT_CUSTOMER_SLUG = None
    trust.outbound._AUDIT_WIRED = False
    provenance.record_read(SID, "Opened January 5, 2026.")

    def check(text: str, tool: str = HAND, **args) -> bool:
        """Whether it goes through."""
        body = {HAND: "note", DRAFT: "body", NOTE: "text"}.get(tool, "body_text")
        call = {"tool_name": tool, "args": {body: text, **args}, "session_id": SID}
        run = trust.outbound.check_outbound_draft
        if "send" in tool:
            run = trust.outbound.check_outbound_send
        return run(**call) is None

    yield check
    provenance._reset_for_tests()
    inbound_bodies._reset_for_tests()


def _email(
    body: str, *, subject: str = "Update", firm: bool = True, mid: str = MID, thread="", shown=True
):
    """One verified inbound as the router records it. ``firm``: the request index has it, which is only ever so for
    one of the firm's own. ``shown``: it opened this session's turn."""
    if shown:
        origins = inbound.SESSION_INBOUND_ORIGIN
        origins.record(SID, inbound.InboundOrigin(SENDER, mid, subject=subject))
        origins.note_turn_prompt(SID, mid)
        inbound_bodies.note(mid, body)
    if firm:
        request_index.record_inbound(
            vendor_message_id=mid, sender=SENDER, subject=subject, body=body, thread_ref=thread
        )


# -- is read


@pytest.mark.parametrize("written", [_long(DAY), f"{DAY:%m/%d/%Y}", DAY.isoformat()])
@pytest.mark.parametrize("tool", [HAND, DRAFT, "mcp_msgraph_mail_send_message"])
def test_a_date_in_the_opening_email_goes_through_on_every_tool(gate, tool, written):
    """However either of them spells it, as for a date off a record."""
    _email(f"Please move the deposition to {written} and tell the reporter.")
    assert gate(f"They want the deposition moved to {_long(DAY)}.", tool)


def test_a_case_number_in_its_subject_goes_through(gate):
    _email("Where are we on this one?", subject=f"Re: {CASE}")
    assert gate(f"They ask where {CASE} stands.")
    assert not gate("They ask where 2031-XY-418 stands."), "one digit off is not the firm's"


def test_a_structured_date_from_the_email_goes_through(gate):
    _email(f"Put the mediation on the calendar for {_long(DAY)}.")
    when = {"start_time": f"{DAY.isoformat()}T10:00:00", "subject": "Mediation"}
    assert gate("Mediation", "mcp_smokeball_create_event", **when)
    when["start_time"] = f"{NOWHERE.isoformat()}T10:00:00"
    assert not gate("Mediation", "mcp_smokeball_create_event", **when)


def test_a_date_in_the_quoted_message_below_is_what_the_agent_was_shown(gate):
    """The prompt pastes the body whole, older messages quoted under it included, and a mail tool's read of the same
    email counts all of it. So does this."""
    _email(
        f"Can we still make this?\n\nOn Monday Pat wrote:\n> The hearing is set for {_long(EARLIER)}."
    )
    assert gate(f"She asks whether the hearing on {_long(EARLIER)} still holds.")


def test_after_a_restart_the_kept_words_of_the_email_stand_in_for_its_body(gate):
    _email(f"Please confirm {_long(DAY)} with the reporter.")
    inbound_bodies._reset_for_tests()
    assert gate(f"Confirm {_long(DAY)} with the reporter.")


# -- a matter number and a date on one line, once a record has been read that holds such a pair


def _record(*numbers: str) -> None:
    """One of the firm's tasks for each matter: its number and a date of its own."""
    for number in numbers:
        provenance.record_read(SID, json.dumps({"matterNumber": number, "dueDate": "2026-01-05"}))


@pytest.mark.parametrize("number", ["401377", "4013", CASE])
@pytest.mark.parametrize(
    "subject, body",
    [
        ("Re: {n} - deposition {d}", "Please confirm the reporter."),
        ("Update", "On {n}, please move the deposition to {d}."),
        (
            "Update",
            "Pat,\nOn {n}, move the deposition from 2:30 to {d}; $1,200 is paid.\n(602) 555-0142",
        ),
    ],
)
@pytest.mark.parametrize("tool", [HAND, DRAFT, "mcp_msgraph_mail_send_message"])
def test_a_matter_and_a_date_the_email_holds_go_through_together(gate, tool, number, subject, body):
    """FALSIFIER: the date alone went through, and the same date beside the matter it is for was refused."""
    _record(number)
    day = _long(DAY)
    _email(body.format(n=number, d=day), subject=subject.format(n=number, d=day))
    assert gate(f"On matter {number} they want the deposition moved to {day}.", tool)
    assert not gate(f"On matter {number} the deposition moves to {_long(NOWHERE)}.", tool)


@pytest.mark.parametrize(
    "subject, body",
    [
        ("Re: 401377", "Please move the deposition to {d}."),
        ("Update", "This is on 401377.\nPlease move the deposition to {d}."),
        ("Re: 401377", "The Reyes matter moves to {d}."),
        ("Re: 401377", "Hold this one.\n\nOn Monday Pat wrote:\n> The Reyes matter moves to {d}."),
        ("Update", "Hold 401377.\nMove 4013 to {d}."),
        ("Update", "Hold 401377.\nMove 24-CV-01234 to {d}."),
        ("Update", "Hold 401377.\nMove CV2031-004411 to {d}."),
        ("Update", "Hold 401377.\nMove 401378-A to {d}."),
        ("Update", "Hold 401377.\nMove Reyes-401378 to {d}."),
        ("Update", "Hold 401377 and move 401378 to {d}."),
        ("Update", "Hold 401377 and move 401399 to {d}."),
        ("Update", "Hold 401377 and move 4013 to {d}."),
        ("Update", "Hold 401377 and move 401377-B to {d}."),
        ("Update", "Hold 401377 and move CV2031-004411 to {d}."),
    ],
)
def test_a_date_no_line_ties_to_the_matter_alone_is_not_its_date(gate, subject, body):
    """A second matter may be named by its parties, or by a number no record read here holds."""
    _record("401377", "401378")
    day = _long(DAY)
    _email(body.format(d=day), subject=subject)
    assert gate(f"The date is {day}.")
    assert not gate(f"Matter 401377 is set for {day}.")


def test_a_line_that_moves_two_matters_pairs_neither(gate):
    _record("401377", "401378")
    _email(f"401377 moves to {_long(DAY)} and 401378 to {_long(EARLIER)}.")
    for number in ("401377", "401378"):
        for day in (DAY, EARLIER):
            assert not gate(f"Matter {number} moves to {_long(day)}.")


@pytest.mark.parametrize("shown", ["number", "date"])
def test_half_a_pair_from_the_email_is_not_the_pair(gate, shown):
    """The other half is off a record, and no one source holds the two."""
    _record("401377", "401378")
    provenance.record_read(SID, f"Served {_long(EARLIER)}.")
    if shown == "number":
        _email("Where are we on 401377?")
        assert not gate(f"Matter 401377 was served {_long(EARLIER)}.")
    else:
        _email(f"Please move the deposition in 401377 to {_long(DAY)}.")
        assert not gate(f"Matter 401378: the deposition moves to {_long(DAY)}.")


@pytest.mark.parametrize("restarted", [False, True])
def test_an_email_of_two_matters_pairs_only_what_a_line_of_it_does(gate, restarted):
    """A list of matters is no one record, so a date on one matter's line is not the other's. The words kept over a
    restart keep their lines."""
    _record("401377", "401378")
    _email(f"401377 deposition {_long(DAY)}\n401378 mediation {_long(EARLIER)}")
    if restarted:
        inbound_bodies._reset_for_tests()
    assert gate(f"401377: deposition {_long(DAY)}.\n401378: mediation {_long(EARLIER)}.")
    assert not gate(f"401377: mediation {_long(EARLIER)}.")
    assert not gate(f"401378: deposition {_long(DAY)}.")


def test_a_second_matter_no_record_has_named_keeps_its_own_date(gate):
    """A bare number is known for a matter's only once a record has said so."""
    _record("401378")
    _email(f"Move 401377 to {_long(DAY)}.\nNothing changes on 401378.")
    assert not gate(f"Matter 401378 moves to {_long(DAY)}.")


def test_two_emails_hold_no_pair_between_them(gate):
    """The session opened on one and this turn on the other: each is a source by itself."""
    _record("401377")
    _email("Any news on 401377?")
    _email(f"The hearing is {_long(DAY)}.", mid="msg-2")
    assert gate(f"The hearing is {_long(DAY)}.")
    assert not gate(f"Matter 401377: the hearing is {_long(DAY)}.")


@pytest.mark.parametrize("firm, shown", [(False, True), (True, False)])
def test_a_pair_in_an_outsiders_email_or_one_not_shown_is_refused(gate, firm, shown):
    """Not shown: another session's, or after a restart that kept no record of what opened this one."""
    _record("401377")
    _email(f"Move the deposition in 401377 to {_long(DAY)}.", firm=firm, shown=shown)
    assert not gate(f"Matter 401377: the deposition moves to {_long(DAY)}.")


def test_a_date_worked_out_beside_the_matter_is_refused(gate):
    _record("401377")
    _email("Please have 401377 to me next Friday.")
    assert not gate(f"Matter 401377 is due {_long(DAY)}.")


# -- is still refused


@pytest.mark.parametrize("tool", [HAND, DRAFT, "mcp_msgraph_mail_send_message"])
def test_a_date_found_nowhere_is_refused(gate, tool):
    _email(f"Please move the deposition to {_long(DAY)}.")
    assert not gate(f"The deposition moves to {_long(NOWHERE)}.", tool)
    assert not gate(f"From {_long(DAY)} to {_long(NOWHERE)}.", tool), (
        "one read date carries no other"
    )


@pytest.mark.parametrize("said", ["next Friday", "tomorrow", f"{DAY:%B} {DAY.day}", "in 40 days"])
def test_a_date_worked_out_from_the_email_is_refused(gate, said):
    """The year of a date given without one is worked out too."""
    _email(f"Please have it to me {said}.")
    assert not gate(f"She needs it by {_long(DAY)}.")


def test_an_outsiders_email_vouches_for_nothing(gate):
    _email(f"The deposition is on {_long(DAY)} in {CASE}.", firm=False)
    assert not gate(f"The deposition is on {_long(DAY)}.")
    assert not gate(f"This is about {CASE}.")


def test_an_email_of_the_firms_the_session_was_not_shown_vouches_for_nothing(gate):
    """Another of the firm's emails, in the same thread even."""
    _email(f"The trial is {_long(EARLIER)}.", mid="msg-0", thread="t-1", shown=False)
    _email("Any news?", thread="t-1")
    assert not gate(f"The trial is {_long(EARLIER)}.")


def test_the_email_vouches_for_no_other_kind(gate):
    _email("Her social is 123-45-6789 and her A-number is A123456789.")
    assert not gate("Her social is 123-45-6789.")
    assert not gate("Her A-number is A123456789.")


def test_an_index_that_cannot_be_read_vouches_for_nothing(gate, monkeypatch):
    _email(f"Please confirm {_long(DAY)}.")

    def down(*_a, **_k):
        raise OSError("disk")

    monkeypatch.setattr(request_index, "read_request", down)
    assert not gate(f"Confirm {_long(DAY)}.")
