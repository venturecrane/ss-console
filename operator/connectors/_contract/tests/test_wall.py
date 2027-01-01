"""The privilege wall by addresses alone (records_contract/wall.py): the rules the demand kind's tests hold
pull.py to (runners/tasks/tests/test_demand.py), here on the contract's own signature. Made-up addresses."""

from __future__ import annotations

import pytest

from records_contract import wall

FIRM = ("firm.example",)
CONSUMER = ("mail.example",)
CLIENT = {"client@mail.example"}


@pytest.mark.parametrize(
    ("sender", "recipients", "want"),
    [
        ("atty@firm.example", ["client@mail.example"], "between the firm and the client or a personal mailbox"),
        ("atty@firm.example", ["para@firm.example"], "firm internal"),
        ("", ["para@firm.example"], "firm internal"),
        ("atty@firm.example", ["client@mail.example", "adjuster@carrier.example"], None),
        ("adjuster@carrier.example", ["atty@firm.example"], None),
        ("", [], "sender and recipients unreadable"),
    ],
)
def test_the_wall_reads_only_the_parties(sender: str, recipients: list[str], want: str | None) -> None:
    assert wall.wall_reason(sender, recipients, FIRM, CLIENT, CONSUMER) == want


def _printed(sender: str, to: str, *, sent: bool = True) -> str:
    lines = [f"From: Example Person <{sender}>", *(["Sent: Monday"] if sent else []), f"To: {to}", "Subject: Hi"]
    return "\n".join([*lines, "", "Body words."])


def test_a_printed_email_between_firm_and_client_is_walled() -> None:
    text = _printed("atty@firm.example", "client@mail.example")
    assert (
        wall.printed_email_wall(text, FIRM, CONSUMER, CLIENT) == "between the firm and the client or a personal mailbox"
    )


def test_a_printed_email_without_all_four_header_lines_is_not_an_email() -> None:
    text = _printed("atty@firm.example", "client@mail.example", sent=False)
    assert wall.printed_email_wall(text, FIRM, CONSUMER, CLIENT) is None


def test_a_printed_email_with_no_address_on_from_or_to_is_not_walled() -> None:
    text = "From: Example Person\nSent: Monday\nTo: Another Person\nSubject: Hi\n\nBody."
    assert wall.printed_email_wall(text, FIRM, CONSUMER, CLIENT) is None


def test_a_printed_email_with_a_carrier_on_it_is_kept() -> None:
    text = _printed("adjuster@carrier.example", "atty@firm.example")
    assert wall.printed_email_wall(text, FIRM, CONSUMER, CLIENT) is None
