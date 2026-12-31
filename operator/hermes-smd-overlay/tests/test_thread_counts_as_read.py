"""What we already said in the thread a turn answers was read, and a figure the firm's person wrote was (2026-12-31).

A note about delivered work was refused twice, for a dollar figure and then for a date, both standing in the
delivery's own email in that thread. The attorney was told the firm's record system would not take them.

FALSIFIER: on the parent commit every case under "is read" here is refused. Every value is invented.
"""

from __future__ import annotations

import pytest

from shared import inbound, inbound_bodies, outbound_gate, request_index, thread_recent
from tests.conftest import load_plugin
from tests.email_turn import email_arrived, turn_for
from tests.test_email_counts_as_read import (
    CASE,
    DAY,
    DRAFT,
    EARLIER,
    HAND,
    MID,
    NOTE,
    NOWHERE,
    SENDER,
    SID,
    _long,
    _record,
    gate,  # noqa: F401 - the fixture
)

SEND = "mcp_msgraph_mail_send_message"
DELIVERED = (
    f"The demand for matter 401377 is filed.\nSpecials come to $41,515.00, through {_long(DAY)}."
)


class _Broker:
    """The workspace broker's one read of a thread; ``said`` is what its own record says it sent."""

    def __init__(self, *said: str, down: bool = False) -> None:
        self.said, self.down = said, down

    def thread_recent(self, _graph_id: str) -> dict:
        if self.down:
            raise OSError("socket")
        rows = [
            {"at": "", "to": [SENDER], "text": "Filed.", "files": [], "said": s} for s in self.said
        ]
        return {"ok": True, "accepted": True, "sent": rows, "filed": []}


def _turn(
    body: str = "Is there a memo?", *said: str, firm: bool = True, mid: str = MID, **broker
) -> str:
    """An email opens this session's turn, and the turn reads its thread, as the plugins have it. The block shown."""
    email_arrived(inbound.InboundOrigin(SENDER, mid, subject="Re: demand", conversation_id="C-1"))
    inbound_bodies.note(mid, body)
    if firm:
        request_index.record_inbound(
            vendor_message_id=mid, sender=SENDER, subject="Re: demand", body=body, thread_ref="C-1"
        )
    prompt = f"message_id: {mid}\n{inbound.UNTRUSTED_EMAIL_DELIMITER}\n{body}"
    with turn_for(prompt):
        return thread_recent.context_for(SID, prompt, client=_Broker(*said, **broker))


def _note(gate, text: str, tool: str = NOTE) -> bool:  # noqa: F811
    return gate(text, tool)


# -- is read


@pytest.mark.parametrize("tool", [NOTE, HAND, DRAFT, SEND])
def test_a_figure_and_a_date_we_already_sent_in_the_thread_go_through(gate, tool):  # noqa: F811
    _record("401377")
    block = _turn("Is there a memo?", DELIVERED)
    assert "41,515" not in block, "the model is shown the start of it, never this copy"
    assert _note(gate, f"Specials of $41,515 run through {_long(DAY)}.", tool)
    assert _note(gate, f"Matter 401377: specials run through {_long(DAY)}.", tool)


def test_a_figure_the_firms_person_wrote_goes_through(gate):  # noqa: F811
    _turn("Please put the lien at $12,400.50 in a note.\n\nDana")
    assert _note(gate, "Dana puts the lien at $12,400.50.")


def test_the_reply_channel_asks_the_same_rule(gate):  # noqa: F811
    _turn("Is there a memo?", DELIVERED)
    checks = load_plugin("hermes-smd-reply").relay_checks
    money = checks._provenance(SID, inbound.InboundOrigin(SENDER, MID))[1]
    assert outbound_gate.evaluate(
        "It came to $41,515.", None, "law-firm", allowed_money=money
    ).allowed
    assert not outbound_gate.evaluate(
        "It came to $41,516.", None, "law-firm", allowed_money=money
    ).allowed


# -- is still refused


def test_a_message_with_no_record_of_its_send_vouches_for_nothing(gate):  # noqa: F811
    _turn("Is there a memo?", "")
    assert not _note(gate, "Specials of $41,515.")
    assert not _note(gate, f"They run through {_long(DAY)}.")


def test_another_threads_message_vouches_for_nothing(gate):  # noqa: F811
    """What we said in a thread is kept by the email whose turn read it, and is that email's alone."""
    _turn("Is there a memo?", DELIVERED, mid="msg-other")
    inbound.SESSION_INBOUND_ORIGIN._reset_for_tests()
    _turn("Is there a memo?")
    assert not _note(gate, "Specials of $41,515.")
    assert not _note(gate, f"They run through {_long(DAY)}.")


@pytest.mark.parametrize(
    "quoted",
    [
        "On Mon, Nov 23, 2026 at 1:26 PM Adjuster <a@carrier.example> wrote:\n> We offer $9,750.00.",
        "From: Adjuster <a@carrier.example>\nSent: Monday, November 23, 2026 1:26 PM\nTo: Dana\n"
        "Subject: Offer\n\nWe offer $9,750.00.",
        "---------- Forwarded message ---------\nFrom: Adjuster <a@carrier.example>\n\nWe offer $9,750.00.",
        "-----Original Message-----\nFrom: Adjuster\n\nWe offer $9,750.00.",
    ],
)
def test_an_outsiders_figure_quoted_below_the_firms_words_is_refused(gate, quoted):  # noqa: F811
    _turn(f"Please log this offer.\n\n{quoted}")
    assert not _note(gate, "The carrier offers $9,750.00.")


def test_a_figure_or_date_worked_out_is_refused(gate):  # noqa: F811
    _turn("Is there a memo?", "Specials: $41,515.00 and $2,000.00.")
    assert _note(gate, "Specials of $41,515 and $2,000.")
    assert not _note(gate, "Specials of $43,515.")
    assert not _note(gate, "Specials of $41,515, or $43,515 in all."), (
        "one read figure carries no other"
    )
    assert not _note(gate, f"Due {_long(NOWHERE)}.")


def test_no_pair_across_two_messages_of_the_thread(gate):  # noqa: F811
    _record("401377")
    _turn("Any news on 401377?", f"The hearing is {_long(EARLIER)}.")
    assert _note(gate, f"The hearing is {_long(EARLIER)}.")
    assert not _note(gate, f"Matter 401377: the hearing is {_long(EARLIER)}.")


def test_the_thread_vouches_for_no_other_kind(gate):  # noqa: F811
    _turn(
        "Is there a memo?", "Her social is 123-45-6789, receipt EAC1234567890, A-number A123456789."
    )
    for value in ("123-45-6789", "EAC1234567890", "A123456789"):
        assert not _note(gate, f"It is {value}.")


def test_an_outsiders_email_opens_no_thread(gate):  # noqa: F811
    _turn("I owe $41,515.", DELIVERED, firm=False)
    assert not _note(gate, "Specials of $41,515.")
    assert not _note(gate, f"They run through {_long(DAY)}.")


def test_a_thread_that_cannot_be_read_vouches_for_nothing_and_the_email_still_does(gate):  # noqa: F811
    """What an earlier read of it kept goes too."""
    _turn(f"Move {CASE} to {_long(DAY)}.", "Specials: $41,515.")
    _turn(f"Move {CASE} to {_long(DAY)}.", down=True)
    assert not _note(gate, "Specials of $41,515.")
    assert _note(gate, f"Moves to {_long(DAY)}.")


# -- what a refusal carries


def test_a_refusal_names_what_it_could_not_find_but_never_a_persons_number(gate):  # noqa: F811
    """The first 200 characters of a refusal leave the seat on its heartbeat, so no value may stand in them."""
    _turn()
    trust = load_plugin("hermes-smd-trust").outbound
    day = _long(NOWHERE)
    for text, shown in (
        (f"Due {day}. Her social is 123-45-6789.", day),
        ("Pay $88,000.", "$88,000"),
    ):
        said = trust.check_outbound_draft(tool_name=HAND, args={"note": text}, session_id=SID)[
            "message"
        ]
        assert shown in said and shown not in said[:200] and "123-45-6789" not in said
