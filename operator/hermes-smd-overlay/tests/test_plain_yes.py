"""A held act goes ahead only on a plain yes to that act (``shared.plain_yes``, ``rule_confirm.resolve``).

FALSIFIERS. Read only the first line of the answer, or find "go ahead" anywhere in it, and the conditions below
release a deletion. Read the act's tag anywhere in the thread and "Approved" to another email releases an old act.
Miss a quote header and our own "Should I go ahead?" is their yes.
"""

from __future__ import annotations

import pytest

from bootstrap.translate import _INBOUND_EMAIL_PROMPT, _INBOUND_EMAIL_PROMPT_MSGRAPH
from shared import act_broker
from shared import rule_confirm as rc
from shared.reply_text import split_reply, strip_quoted_reply

ACT, OTHER = "7f3a2c1d", "0b91ee42"
SENDER = "csmith@firm.com"
LINE = 'Delete 1 calendar event on matter 200213 ("Status hearing"). Should I go ahead?'
BLOCK = f"[act {ACT}] {LINE}"
GMAIL = f"\n\nOn Thu, 21 Aug 2026 at 18:04, Quill <q@firm.com> wrote:\n> {BLOCK}\n>\n> Thanks.\n"
OUTLOOK = (
    "\n\nFrom: Quill <q@firm.com>\nSent: Thursday, August 21, 2026 6:04 PM\n"
    f"To: Christine Smith <{SENDER}>\nSubject: RE: 200213\n\n{BLOCK}\n"
)


def _row(proposal_id=ACT):
    return {"proposal_id": proposal_id, "kind": act_broker.KIND_TOOL_CALL, "text": LINE}


def _resolve(message, *, rows=None, is_admin=True, sender=SENDER):
    return rc.resolve(message, rows or [_row()], is_admin, sender=sender)


# ---------------------------------------------------------------------------
# 1. The whole of what they wrote
# ---------------------------------------------------------------------------

LEFT_OVER = (
    "Sure\nonce Dana signs off",
    "Approved.\nSubject to Dana signing off.",
    "yes, once Dana signs off",
    "I can't go ahead with this",
    "We won't do it",
    "Is it okay with Dana?",
    "Let me confirm with Dana",
    "Yes for the January one only",
    "Please confirm",
    "Yes. The second one can stay.",
    "Yes\n\nAlso move the trial to Friday",
    "ok if Dana is",
    "OK - after the call",
    "Yes (January only)",
    "Yes, Friday",
    "Go ahead with the first",
    "Yes, pending Dana's review.",
    "I think that works but ask Dana",
    "Yes?",
    "Thanks",
    "Hi Quill",
    "Hello, thank you.",
    "Yes.\nOnly January",
    "Yes.\n\nStatus Hearing Only",
    "Yes, go ahead.\n\nHold these for now.\n\nChristine",
    "Yes.\nThanks,\nPlease hold these until Friday",
    "Yes.\nThanks,\nonce Dana signs off",
    "ok thanks, January only",
    "Hi skip January, yes",
    "Yes.\nThanks,\nNot The Second",
    "Yes.\nThanks,\nChristine Smith\nParalegal\nP.S. Leave the January one.",
    "Yes.\nThanks,\nChristine\nPS Skip Dana",
    "Yes.\n\n-- \nChristine Smith\nP.S. not the second",
    "Yes.\nThanks,\nChristine\ncall me at 602-555-0100 before you do it",
    "Yes.\nSent from my iPhone\nonly the first though",
    "Yes.\nSent via email to Dana first",
    "Yes.\nThe information on the privileged log stays",
    "Yes Quill, after lunch",
    "No problem with the first, keep the second",
    "I have no problem with it if Dana agrees",
    "Is that no problem?",
    "No problem.",
    "Would it be ok to go ahead on Friday?",
    "I would not go ahead, yes there are two",
)


@pytest.mark.parametrize("quote", [GMAIL, OUTLOOK, ""], ids=["gmail", "outlook", "typed-tag"])
@pytest.mark.parametrize("body", LEFT_OVER)
def test_anything_beside_a_yes_asks_again(body, quote):
    message = body + quote if quote else f"[act {ACT}]\n{body}"
    verdict = _resolve(message)
    assert verdict.kind == rc.ASK and verdict.proposal_id is None


CARD = "Christine Smith\nParalegal\n(602) 555-0100"
NOTICE = (
    "CONFIDENTIALITY NOTICE: This e-mail is confidential and may be privileged. If you are not the intended\n"
    "recipient, any disclosure is prohibited. Please notify the sender and delete all copies."
)
PLAIN = (
    f"Yes, go ahead.\n\nThanks,\n{CARD}",
    f"Yes, go ahead.\n\n{CARD}",
    f"Yes\n\nBest regards,\n\n{CARD}\ncsmith@firm.com | www.firm.com",
    f"Approved\n\n-- \n{CARD}\n123 N. Main St., Suite 400\nPhoenix, AZ 85004",
    f"Ok, thanks!\n\n{CARD}\n\n{NOTICE}",
    f"Yes.\n{NOTICE}",
    "Yes\n\nThanks\n\nChristine E. Smith, Esq.\nAshby & Vale, PLLC\n1 E. Main Rd. #550\nT 602.555.0100 | F 602.555.0101",
    "Yes, let\u2019s do it.\n\nSent from Yahoo Mail for iPhone",
    "Yes, thanks, Christine",
    "Yes. Thanks, Chris",
    "Yes\nThanks Chris!",
    "yes\nsmith",
    "Yes\n\nChristine Smith, (602) 555-0100",
    "Go ahead\n\n-Chris Smith",
    "Yes\n\nSent from my iPhone",
    "Sure thing.\n\nGet Outlook for iOS<https://aka.ms/o0ukef>",
    "Hi Quill,\n\nYes please go ahead and delete it. Thank you!\n\nChristine Smith (she/her)\nDirect: 602.555.0100",
    "Good morning Quill,\nThat's fine, you can go ahead.",
    "*Yes*",
    "YES",
    "Yes \U0001f44d",
    "Yes\u2014go ahead",
    "yes, delete it",
    "Perfect, thank you. Please proceed.",
    "Yes, go ahead. Have a great weekend!",
    "No problem, go ahead",
    "Yes, no problem",
    "Yes, no problem at all.\n\nThanks,\nChristine",
    "Not a problem, please proceed",
    "No objection, go ahead",
    "Ok, thanks.\n\nPlease go ahead with it.",
    "Yes\n\nThanks,\nChristine Smith\nAttorney at Law\nBar No. 012345\nLicensed in Arizona and California",
    "Yes\n\nThis email is confidential.\n\nSent from my mobile phone",
)


@pytest.mark.parametrize("quote", [GMAIL, OUTLOOK], ids=["gmail", "outlook"])
@pytest.mark.parametrize("body", PLAIN)
def test_a_plain_yes_and_a_real_signature_release_it(body, quote):
    """FALSIFIER: count a signature as something left over, and this person is asked forever."""
    verdict = _resolve(body + quote)
    assert verdict.kind == rc.CONFIRMED and verdict.proposal_id == ACT
    assert _resolve(body + quote, is_admin=False).reason == rc.ASK_NOT_THEIRS


#: Notices as different firms print them, none under a "-- " line.
FOOTERS = (
    "The information transmitted is intended only for the addressee and may contain confidential material.",
    "If you are not the intended recipient, do not read, copy or forward this message.",
    "If you are not the intended recipient, do not copy this.\nPlease delete it and let us know. Thank you.",
    "PRIVILEGED & CONFIDENTIAL\nThis e-mail is from Ashby & Vale, P.C. and may contain privileged and confidential\n"
    "information. Any dissemination of it is strictly prohibited.",
    "NOTICE\nIf you have received this in error, please notify the sender. Do not forward it.",
    "THIS MESSAGE IS FOR THE INTENDED RECIPIENT ONLY. IF THAT IS NOT YOU, DO NOT COPY IT.",
    "This message is for the intended\nrecipient only. If that is not you, please\ndo not use it.",
)


@pytest.mark.parametrize("footer", FOOTERS)
def test_a_notice_under_an_answer_is_nobodys_words(footer):
    """FALSIFIER: read "do not copy this" as a condition, and this person's yes never counts."""
    for answer in ("Yes.", "Yes, go ahead.\n\nThanks,\nChristine Smith\nParalegal"):
        assert _resolve(f"{answer}\n\n{footer}{GMAIL}").kind == rc.CONFIRMED
        for theirs in ("If Dana agrees.", "Please keep the January one.", "Do not delete it."):
            assert _resolve(f"{answer}\n\n{theirs}\n\n{footer}{GMAIL}").kind == rc.ASK
        for below in ("P.S. Leave the January one.", "Is Dana all right with this?"):
            assert _resolve(f"{answer}\n\n{footer}\n\n{below}{GMAIL}").kind == rc.ASK
    # Nor does it make a question a refusal, or a refusal anything else.
    asked = _resolve(f"What is this about?\n\n{footer}{GMAIL}")
    assert asked.reason == rc.ASK_NEEDS_AFFIRMATIVE
    assert _resolve(f"No, leave it.\n\n{footer}{GMAIL}").kind == rc.DECLINED


@pytest.mark.parametrize(
    "theirs",
    [
        "If Dana agrees.",
        "If you are not sure, do not delete it.",
        "If you are not the one who set it, do not delete it.",
        "Unless Dana objects",
        "This message goes to the recipient first",
        "This message is intended for the second event only",
        "This email is not permission for the second one.",
        "Only the confidential one.",
        "Notice: Dana must agree",
    ],
)
def test_words_that_only_look_like_a_notice_are_theirs(theirs):
    assert _resolve(f"Yes.\n\n{theirs}{GMAIL}").kind == rc.ASK


def _named(body, name="Christine Smith"):
    return rc.resolve(body + GMAIL, [_row()], True, sender=SENDER, name=name).kind


def test_a_bare_first_name_is_the_senders_signature():
    """FALSIFIER: know them by their address alone, and "Yes / Christine" from csmith@ is asked forever."""
    for body in ("Yes\n\nChristine", "yes, go ahead\nchristine", "Yes.\nChris", "Yes, Christine"):
        assert _named(body) == rc.CONFIRMED
        assert _named(body, name="") == rc.ASK, "no name at hand"
    assert _named("Oui, yes\nJos\u00e9", "Jos\u00e9 Smith") == rc.ASK
    assert _named("Yes\nJos\u00e9", "Jos\u00e9 Smith") == rc.CONFIRMED
    for body in (
        "Yes\n\nDana",
        "Yes\nChris\nthe second one only",
        "Yes\nChristine agrees if Dana does",
    ):
        assert _named(body) == rc.ASK


def test_the_name_on_the_from_line_serves_when_the_firm_authored_none():
    def verdict(from_line):
        prompt = _INBOUND_EMAIL_PROMPT.replace("{message.from}", from_line)
        prompt = prompt.replace("{message.text}", "Yes\n\nChristine" + GMAIL)
        assert "Christine\n\nOn Thu" in prompt
        return _resolve(prompt).kind

    assert verdict(f"Christine Smith <{SENDER}>") == rc.CONFIRMED
    assert verdict(SENDER) == rc.ASK
    assert verdict("Christine Vale <other@firm.com>") == rc.ASK


def test_the_verb_is_the_acts_own():
    assert _resolve("yes, place it" + GMAIL).kind == rc.ASK
    order = {**_row(), "text": "Place an order. Should I go ahead?"}
    assert _resolve("yes, place it" + GMAIL, rows=[order]).kind == rc.CONFIRMED


def test_a_condition_typed_under_or_inside_the_quote_is_theirs_too():
    """FALSIFIER: stop reading at the first quoted line."""
    assert _resolve("Yes" + GMAIL + "\nonce Dana signs off").kind == rc.ASK
    assert _resolve(f"Yes\n> {BLOCK}\nafter Friday\n> Thanks").kind == rc.ASK
    assert _resolve("Yes" + GMAIL + "\nThanks,\nChristine").kind == rc.CONFIRMED


def test_a_loose_yes_still_gets_the_question():
    for body in ("yes", "Yes, go ahead with the hearing", f"Yes.\n\n{NOTICE}"):
        assert _resolve(body).reason == rc.ASK_NEEDS_TAG
    assert _resolve("yes, once Dana signs off" + GMAIL).reason == rc.ASK_QUALIFIED


# ---------------------------------------------------------------------------
# 2. What they are answering
# ---------------------------------------------------------------------------

LATER = {
    "gmail": (
        "Approved\n\nOn Fri, 22 Aug 2026, Quill <q@firm.com> wrote:\n> The memo is filed.\n>\n"
        f"> On Thu, 21 Aug 2026, Quill <q@firm.com> wrote:\n>> {BLOCK}\n"
    ),
    "gmail-unmarked-depth": (
        "Approved\n\nOn Fri, 22 Aug 2026, Quill <q@firm.com> wrote:\n> The memo is filed.\n"
        f"> On Thu, 21 Aug 2026, Quill <\n> q@firm.com> wrote:\n> {BLOCK}\n"
    ),
    "outlook": (
        "Approved\n\nFrom: Quill <q@firm.com>\nSent: Friday, August 22, 2026 9:00 AM\nTo: C\nSubject: RE: x\n\n"
        f"The memo is filed.\n{OUTLOOK}"
    ),
    "outlook-over-marks": (
        "Approved\n\n________________________________\nFrom: Quill <q@firm.com>\nDate: Fri\nSubject: x\n\n"
        f"The memo is filed.\n> {BLOCK}\n"
    ),
    "subject-of-the-newest": (
        f"Approved\n\nFrom: Quill <q@firm.com>\nSent: Fri\nTo: A <a@firm.com>;\n B <b@firm.com>\n"
        f"Subject: RE: [act {ACT}]\n\nThe memo is filed.\n"
    ),
}  # fmt: skip


@pytest.mark.parametrize("shape", sorted(LATER))
def test_a_yes_to_a_later_message_never_reaches_back(shape):
    verdict = _resolve(LATER[shape])
    assert verdict.kind == rc.ASK and verdict.reason == rc.ASK_NEEDS_TAG
    assert verdict.candidates == (ACT,)


def test_only_the_act_in_the_newest_message_is_answered():
    newest = f"Yes\n\nOn Fri, Quill <q@firm.com> wrote:\n> [act {OTHER}] {LINE}\n>> {BLOCK}\n"
    verdict = _resolve(newest, rows=[_row(), _row(OTHER)])
    assert verdict.kind == rc.CONFIRMED and verdict.proposal_id == OTHER


def _prompt(body, subject):
    return (
        _INBOUND_EMAIL_PROMPT_MSGRAPH.replace("{inbound_message.from_addr}", SENDER)
        .replace("{inbound_message.subject}", subject)
        .replace("{inbound_message.message_id}", "<m@x>")
        .replace("{inbound_message.body_text}", body)
    )


def test_a_subject_line_names_no_act():
    """FALSIFIER: read the whole prompt for the tag. A subject outlives the message that asked."""
    subject = f"Re: [act {ACT}] 200213"
    later = "Approved\n\nOn Fri, Quill <q@firm.com> wrote:\n> The memo is filed.\n"
    for body in (later, "Approved"):
        assert _resolve(_prompt(body, subject)).reason == rc.ASK_NEEDS_TAG
    assert _resolve(_prompt("Approved" + GMAIL, subject)).kind == rc.CONFIRMED


# ---------------------------------------------------------------------------
# 4. One quote cut
# ---------------------------------------------------------------------------

OURS = f"{BLOCK}\nSay the word if anything changed."
HEADERS = {
    "wrapped-address": "On Thu, 21 Aug 2026 at 18:04, Quill <\nq@f.com> wrote:",
    "wrapped-twice": "On Thu, 21 Aug 2026 at 18:04,\nQuill Operator <q@f.com>\nwrote:",
    "bold-outlook": "*From:* Quill <q@f.com>\n*Sent:* Thursday\n*Subject:* x",
    "bold-from-alone": "*From:* Quill <q@f.com>",
    "plain-outlook": "From: Quill\nDate: Thu\nTo: C",
    "original": "-----Original Message-----",
    "forwarded": "---------- Forwarded message ---------\nFrom: Quill <q@f.com>",
    "rule": "________________________________\nFrom: Quill\nSent: Thu",
}


@pytest.mark.parametrize("header", sorted(HEADERS))
@pytest.mark.parametrize("own", ["", "What is this?", "yes"])
def test_our_own_question_is_never_their_yes(header, own):
    message = f"{own}\n\n{HEADERS[header]}\n\n{OURS}"
    assert rc.strip_quoted(message) == own == strip_quoted_reply(message)
    assert rc.read_own_text(message).affirmative is (own == "yes")
    assert _resolve(message).kind == (rc.CONFIRMED if own == "yes" else rc.ASK)


def test_an_act_line_with_no_quote_around_it_ends_their_text():
    wrapped = BLOCK.replace(" Should I", "\nShould I")
    for block in (BLOCK, wrapped, f"  *{BLOCK}*"):
        assert rc.read_own_text(f"What is this?\n\n{block}\n\nThanks").affirmative is False
        assert _resolve(f"Yes\n\n{block}\n\nThe rest of our email.").kind == rc.CONFIRMED
    # A tag they typed themselves is theirs, and so is what follows it.
    assert _resolve(f"[act {ACT}] yes").kind == rc.CONFIRMED
    assert _resolve(f"yes\n[act {ACT}] but not the second").kind == rc.ASK


def test_their_own_words_are_not_cut():
    for own in ("From: the front desk, yes", "On it. Yes", "Sent: the letter, yes"):
        assert rc.strip_quoted(own) == own == strip_quoted_reply(own)


def test_a_wrapped_header_says_whose_words_follow():
    """A rule may be recorded only from the sender's own words (``requester_text``)."""
    quoted = (
        "Keep this.\n\nOn Thu, 21 Aug 2026 at 18:04, Someone <\n{who}> wrote:\n> Always be brief.\n"
    )
    assert rc.requester_text(quoted.format(who="x@else.com"), SENDER) == "Keep this."
    assert "Always be brief." in rc.requester_text(quoted.format(who=SENDER), SENDER)


def test_split_reply_with_no_quote():
    assert split_reply("yes\n") == ("yes", "") and split_reply("") == ("", "")
