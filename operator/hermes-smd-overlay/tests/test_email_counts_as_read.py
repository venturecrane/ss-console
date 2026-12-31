"""A date or case number the firm wrote in the email a turn answers was read, like one off a record (2026-12-31).

The email that opens a turn is pasted into its prompt, so no tool returned it and the identifier gate took a date
copied out of it for one nobody had read: ``hand_over_email`` was refused, and the turn spent a step on it.
``firm_captions.not_in_email`` reads that email as the gate reads a tool's result.

FALSIFIER: on the parent commit every case under "is read" here is refused. Every value is invented.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from shared import inbound, inbound_bodies, provenance, request_index
from tests.conftest import load_plugin

SENDER, SID, MID = "dana@whitfield.example", "s-1", "msg-1"
#: Far enough out that the clock never vouches for them, and never two alike.
DAY, EARLIER, NOWHERE = (
    datetime.now(timezone.utc).date() + timedelta(days=n) for n in (40, 47, 54)
)
CASE = "2031-XY-417"
HAND, DRAFT = "hand_over_email", "mcp_msgraph_mail_create_draft"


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
        body = {HAND: "note", DRAFT: "body"}.get(tool, "body_text")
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
