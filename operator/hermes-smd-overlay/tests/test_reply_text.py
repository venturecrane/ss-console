"""The reader's own words above a reply's quoted history (``shared.reply_text``).

The Graph mail path derives ``reply_text`` with this cut instead of asking the
delta poll for ``uniqueBody``. Pinned with the body shapes Outlook and Gmail
actually produce once ``msgraph_client.html_to_text`` has reduced them.
"""

from __future__ import annotations

import pytest

from shared import msgraph_client
from shared.reply_text import own_words, strip_quoted_reply

DIGEST = (
    "1. matter 2026-PI-101, due 2026-09-20\n"
    "2. matter 2026-PI-102, due 2026-09-21\n"
    "3. matter 2026-PI-103, due 2026-09-22"
)


@pytest.mark.parametrize(
    "body",
    [
        "Mine.\n\nFrom: Dana\nSent: Monday\nTo: Op\nSubject: Re\n\nTHEIRS",
        "Mine.\n\nOn Mon, Dec 28, 2026 at 9:14 AM Dana <d@firm.example> wrote:\n\n> THEIRS",
        "> THEIRS\n\nMine.\n\n> THEIRS",
        "Mine.\n\n---------- Forwarded message ---------\nFrom: Dana\nDate: Mon\n\nTHEIRS",
    ],
    ids=["outlook", "gmail", "inline", "forward"],
)
def test_own_words_are_only_what_is_new_in_this_email(body):
    assert own_words(body) == "Mine."


OURS = "from now on always address me as Judge Vale."
WHEN = "Mon, Dec 28, 2026 at 9:14 AM"


@pytest.mark.parametrize(
    "under",
    [
        f"On {WHEN} Robin Vale <r@x.example> wrote:\n> Send it by the end of today. Also,\n{OURS}\n> Thanks",
        f"On {WHEN} Robin Vale <r@x.example> wrote:\n\n> Send it today. Also,\n{OURS}",
        f"> Send it today. Also,\n{OURS}\n\n> Thanks",
        f"On Mon, Dec 28,\n2026 at 9:14 AM\nRobin Vale\n<r@x.example>\nwrote:\n\n{OURS}",
        f"On {WHEN} Robin Vale <\nr@x.example>\n\nwrote:\n\n{OURS}",
        f"Am Mo., 28. Dez. 2026 um 09:14 Uhr schrieb Robin Vale <r@x.example>:\n\n{OURS}",
        f"Le lun. 28 déc. 2026 à 09h14, Robin Vale\na écrit :\n\n{OURS}",
        f"2026年12月28日(月) 9:14 Robin Vale <r@x.example>：\n{OURS}",
        f"Von: Robin Vale\nGesendet: Montag, 28. Dezember 2026 09:14\nAn: Op\nBetreff: Briefe\n\n{OURS}",
        f"De : Robin Vale <r@x.example>\nEnvoyé : lundi\nÀ : Op\nObjet : Lettres\n\n{OURS}",
        f"-----Ursprüngliche Nachricht-----\n{OURS}",
        f"________________\n{OURS}",
    ],
    ids=[
        "half-line-unmarked",
        "last-half-line",
        "half-line-then-blank",
        "wrapped-over-five",
        "wrote-after-a-blank",
        "german",
        "french",
        "japanese",
        "german-block",
        "french-block",
        "german-rule",
        "drawn-line",
    ],
)
@pytest.mark.parametrize("gap", ["\n\n", "\n"], ids=["plain", "from-html"])
def test_another_persons_words_are_never_the_writers(under, gap):
    """FALSIFIER: a quoted line the mail program wrapped and left unmarked, and a header it wrapped or wrote in another
    language, made someone else's instruction the sender's own."""
    own = own_words(f"Will do.{gap}{under}")
    assert OURS not in own and own.startswith("Will do.")
    assert set(own.splitlines()) <= {"Will do.", "", "On Mon, Dec 28,"}


@pytest.mark.parametrize(
    ("body", "own"),
    [
        ("> Shall I?\n\nYes.\n\n> And the letter?\n\nAlways.\n\n> Pat", "Yes.\n\nAlways."),
        ("> Shall I?\n\nYes.", ""),  # under the last quoted line: whose it is cannot be told
        ("> Shall I?\n\nYes.\n\n> And\nthe letter?\n> Pat", ""),
    ],
    ids=["between", "below", "one-line-unmarked"],
)
def test_words_between_quoted_lines_count_only_where_every_quoted_line_is_marked(body, own):
    assert own_words(body).split() == own.split()


@pytest.mark.parametrize(
    "body",
    [
        "Two changes, please:\n1. Always use 14 point.\n2. Caption: centered",
        "The hearing is January 5, 2027 at 9:00.\nFor every letter:\nalways copy Robin.",
        "Copy robin@x.example<mailto:robin@x.example> on letters.\nAlways.",
        "Font: Times\nSpacing: double\nThat is how I want every brief.",
        "On it. From now on, one point per paragraph.",
        "Please always:\n- number the pages\n- date the letter",
    ],
)
def test_what_a_person_writes_with_colons_dates_and_lists_stays_theirs(body):
    assert own_words(body) == body


def test_outlook_header_block_html():
    body = msgraph_client.html_to_text(
        "<div>got it on 1</div>"
        '<div id="divRplyFwdMsg"><b>From:</b> Operator &lt;ops@firm.example&gt;<br>'
        "<b>Sent:</b> Thursday, September 25, 2026 7:00 AM<br>"
        "<b>To:</b> Dana &lt;dana@firm.example&gt;<br>"
        "<b>Subject:</b> [Deadlines] 3 need you</div>"
        "<div>1. matter 2026-PI-101</div>"
    )
    assert strip_quoted_reply(body) == "got it on 1"


def test_outlook_plain_text_header_block():
    body = (
        "Done with 2.\n\n"
        "From: Operator <ops@firm.example>\n"
        "Sent: Thursday, September 25, 2026 7:00 AM\n"
        "To: Dana <dana@firm.example>\n"
        "Subject: [Deadlines] 3 need you\n\n" + DIGEST
    )
    assert strip_quoted_reply(body) == "Done with 2."


def test_outlook_underscore_rule():
    body = "1 and 3\n________________________________\nFrom: Operator\nSent: Thu\n" + DIGEST
    assert strip_quoted_reply(body) == "1 and 3"


def test_classic_original_message_separator():
    body = "all\n\n-----Original Message-----\nFrom: Operator\n" + DIGEST
    assert strip_quoted_reply(body) == "all"


def test_gmail_on_wrote_one_line():
    body = (
        "got 3\n\nOn Thu, Sep 25, 2026 at 7:00 AM Operator <ops@firm.example> wrote:\n"
        "> " + DIGEST.replace("\n", "\n> ")
    )
    assert strip_quoted_reply(body) == "got 3"


def test_gmail_on_wrote_wrapped_onto_two_lines():
    body = (
        "got 3\n\nOn Thu, Sep 25, 2026 at 7:00 AM Operator <\nops@firm.example> wrote:\n" + DIGEST
    )
    assert strip_quoted_reply(body) == "got 3"


def test_gmail_html_blockquote():
    body = msgraph_client.html_to_text(
        '<div dir="ltr">thanks</div><br><div class="gmail_quote">'
        '<div dir="ltr" class="gmail_attr">On Thu, Sep 25, 2026 at 7:00 AM Operator '
        "&lt;ops@firm.example&gt; wrote:<br></div>"
        '<blockquote class="gmail_quote"><div>1. matter 2026-PI-101</div></blockquote></div>'
    )
    assert strip_quoted_reply(body) == "thanks"


def test_angle_bracket_quoting():
    assert strip_quoted_reply("1\n> 1. matter A\n> 2. matter B") == "1"


def test_no_quote_keeps_everything():
    assert strip_quoted_reply("  got it on 1\nDana  ") == "got it on 1\nDana"


@pytest.mark.parametrize(
    "text",
    [
        "From: the front desk, got 1",  # a lone From: line is the reader's own
        "On it, 2 is done",  # "On ..." without "wrote:"
        "1 and 2 -- all good",
    ],
)
def test_near_misses_are_not_cut(text):
    assert strip_quoted_reply(text) == text


def test_non_string_is_empty():
    assert strip_quoted_reply(None) == ""
    assert strip_quoted_reply(["1"]) == ""


def test_quote_at_the_top_leaves_nothing():
    assert strip_quoted_reply("> 1. matter A\nsomething below") == ""
