"""``tasks.negotiation.messages``: a document split into its messages, each with
its own sender, addressee and date. Fixtures are made up
(``fixtures/negotiation_messages/README.md``)."""

from __future__ import annotations

from pathlib import Path

from tasks.negotiation import messages as msgs

FIX = Path(__file__).parent / "fixtures" / "negotiation_messages"


def _split(name: str) -> list[msgs.Message]:
    ext = ".msg" if ".msg." in name else ".eml" if ".eml." in name else ".pdf"
    return msgs.split((FIX / name).read_text(encoding="utf-8"), ext)


def test_an_email_is_its_own_head_and_body() -> None:
    (m,) = _split("carrier_offer.eml.txt")
    assert (m.form, m.sent) == (msgs.EMAIL, "2026-10-05")
    assert "samplemutual.example" in m.sender and "firmlaw.example" in m.to
    assert m.body.startswith("Pat,") and "offers $15,000.00" in m.body


def test_an_outlook_original_message_is_a_message_of_its_own() -> None:
    top, quoted = _split("carrier_acceptance.eml.txt")
    assert top.sent == "2026-10-22" and "accepts your demand" in top.body
    # The reply's body stops at the quoted head: the firm's demand is not the carrier's text.
    assert "demands the policy limits" not in top.body
    assert (quoted.form, quoted.sent) == (msgs.REPLY, "2026-10-01")
    assert "firmlaw.example" in quoted.sender and "demands the policy limits" in quoted.body


def test_an_on_wrote_quote_is_its_own_message_and_its_quote_marks_go() -> None:
    top, quoted = _split("firm_chain_quotes_offer.eml.txt")
    assert "firmlaw.example" in top.sender and top.sent == "2026-10-14"
    assert (quoted.form, quoted.sent) == (msgs.ON_WROTE, "2026-10-13")
    assert "samplemutual.example" in quoted.sender
    assert quoted.body.startswith("Pat, Sample Mutual increases its offer to $22,500")
    assert ">" not in quoted.body
    # A quoted message has no To line: it was written to whoever quotes it.
    assert quoted.to == top.sender


def test_a_wrapped_on_wrote_line_is_one_head() -> None:
    text = (
        "From: a@firmlaw.example\nTo: b@samplemutual.example\nDate: Tue, 13 Oct 2026 09:00:00 -0700\n\nNoted.\n\n"
        "On Mon, Oct 12, 2026 at 4:05 PM Ann Adjuster\n<ann@samplemutual.example> wrote:\n> We offer $9,000.\n"
    )
    top, quoted = msgs.split(text, ".eml")
    assert top.body == "Noted."
    assert (quoted.form, quoted.sent, quoted.body) == (msgs.ON_WROTE, "2026-10-12", "We offer $9,000.")


def test_prose_starting_with_on_is_not_a_head() -> None:
    text = "From: a@firmlaw.example\nTo: b@x.example\nDate: 2026-10-01\n\nOn behalf of our client, who wrote:\nhello"
    (m,) = msgs.split(text, ".eml")
    assert "On behalf" in m.body


def test_a_forwarded_block_is_a_message_of_its_own() -> None:
    text = (
        "From: Pat <pat@firmlaw.example>\nTo: Lee <lee@firmlaw.example>\nDate: 2026-10-27 09:30:00-07:00\n\nFYI\n\n"
        "---------- Forwarded message ---------\nFrom: Ann <ann@samplemutual.example>\n"
        "Date: Mon, Oct 26, 2026 at 5:10 PM\nSubject: Claim\nTo: Pat <pat@firmlaw.example>\n\nWe offer $30,000.\n"
    )
    top, fwd = msgs.split(text, ".eml")
    assert top.body == "FYI"
    assert (fwd.form, fwd.sent, fwd.body) == (msgs.FORWARDED, "2026-10-26", "We offer $30,000.")
    assert "firmlaw.example" in fwd.to


def test_a_letter_names_no_sender_addressee_or_date_of_its_own_the_readers_quote_them() -> None:
    (m,) = _split("firm_demand_letter.txt")
    assert (m.form, m.sender, m.to, m.sent) == (msgs.LETTER, "", "", None)
    assert "EXAMPLE LAW GROUP" in m.body and "September 1, 2026" in m.body  # its head is words like any other
    assert "page 1" not in m.body and "demands $100,000" in m.body


def test_an_attachment_is_a_letter_of_its_own_and_one_with_no_text_says_so() -> None:
    letter = (FIX / "acceptance_letter.txt").read_text(encoding="utf-8")
    text = "From: ann@samplemutual.example\nTo: pat@firmlaw.example\nDate: 2026-10-23\n\nSee attached.\n\n"
    top, att = msgs.split(text + "[ATTACHMENT] Acceptance.pdf\n" + letter, ".eml")
    assert top.body == "See attached." and not att.unread
    assert (att.form, att.sent) == (msgs.ATTACHMENT, None) and "SAMPLE MUTUAL" in att.body
    for nothing in ("", "===== page 1 =====\n", "[attachment could not be read: ValueError]\n"):
        _top, att = msgs.split(f"{text}[ATTACHMENT] Letter.pdf\n{nothing}", ".eml")
        assert att.unread and "no readable text" in msgs.render([_top, att])


def test_a_head_with_an_empty_sent_line_has_no_date() -> None:
    _top, quoted = _split("undated_quote.eml.txt")
    assert quoted.sent is None and "offers $27,000" in quoted.body


def test_dates_are_read_in_every_header_form() -> None:
    assert msgs.parse_date("Mon, 05 Oct 2026 23:12:00 -0700") == "2026-10-05"  # the sender's own day
    assert msgs.parse_date("2026-10-27 09:30:00-07:00") == "2026-10-27"
    assert msgs.parse_date("Monday, October 26, 2026 5:10 PM") == "2026-10-26"
    assert msgs.parse_date("Tue, Oct 13, 2026 at 4:05 PM Ann") == "2026-10-13"
    assert msgs.parse_date("") is None and msgs.parse_date("soon") is None


def test_render_numbers_each_message_for_the_reader() -> None:
    out = msgs.render(_split("carrier_acceptance.eml.txt"))
    assert "=== MESSAGE 0 | email |" in out and "=== MESSAGE 1 | reply |" in out
    assert "dated: 2026-10-01" in out


def test_a_wrapped_to_line_is_part_of_the_head() -> None:
    text = (
        "From: Pat <pat@firmlaw.example>\nTo: Lee <lee@firmlaw.example>\nDate: 2026-10-27\n\nFYI\n\n"
        "-----Original Message-----\nFrom: Ann <ann@samplemutual.example>\nSent: Monday, October 26, 2026 5:10 PM\n"
        "To: Bo <bo@other.example>;\n Pat <pat@firmlaw.example>\nSubject: Claim\n\nWe offer $30,000.\n"
    )
    _top, quoted = msgs.split(text, ".eml")
    assert "pat@firmlaw.example" in quoted.to and quoted.body == "We offer $30,000."


def test_a_head_starts_at_its_from_line() -> None:
    letter = "SAMPLE MUTUAL\nOctober 12, 2026\nDate: of loss 1/2/2026\nFrom: the scene\nDear Pat:\nWe offer $9,000."
    (m,) = msgs.split(letter, ".pdf")
    assert m.form == msgs.LETTER and "We offer $9,000." in m.body
