"""What the workspace's lead reads of a link in an email (mail_links.py): its words, then where it goes."""

from __future__ import annotations

import urllib.parse
from typing import Any

import pytest

from workspace_broker import mail_links, mail_text

SHARED = "https://files.example/s/abc?e=1&copy=2"
WRAPPED = "https://scan.example/?url=" + urllib.parse.quote(SHARED, safe="") + "&data=05%7Cxyz&reserved=0"


def _html(content: str) -> dict[str, Any]:
    return {"contentType": "html", "content": content}


def _a(address: str, words: str) -> str:
    return f'<a class="x" href="{address.replace("&", "&amp;")}">{words}</a>'


@pytest.mark.parametrize("address", [SHARED, WRAPPED])
def test_a_shared_file_is_its_words_and_the_address_it_opens_at(address: str) -> None:
    """FALSIFIER: read the words alone and "Signed copy.pdf" looks attached, with nothing to open."""
    got = mail_links.text_of(_html(f"<p>Please add this: {_a(address, '<b>Signed copy.pdf</b>')}.</p><p>Thanks</p>"))
    assert got == f"Please add this: Signed copy.pdf <{SHARED}>.\nThanks"


def test_an_address_the_words_already_say_is_not_said_twice() -> None:
    assert mail_links.text_of(_html(_a(WRAPPED, SHARED.replace("&", "&amp;")))) == SHARED
    assert mail_links.text_of(_html(_a("https://firm.example/", "https://firm.example"))) == "https://firm.example"


def test_a_link_around_a_picture_or_never_closed_still_shows_its_address() -> None:
    assert mail_links.text_of(_html(_a(SHARED, '<img src="cid:icon">'))) == f"<{SHARED}>"
    assert mail_links.text_of(_html('<a href="https://a.example/1">one <a href="https://a.example/2">two')) == (
        "one  <https://a.example/1>two <https://a.example/2>"
    )


@pytest.mark.parametrize("href", ["mailto:a.partner@firm.example", "tel:+15550100", "#top", "", "javascript:x()"])
def test_an_email_address_a_phone_number_or_a_place_in_the_page_is_not_a_link_to_open(href: str) -> None:
    assert mail_links.text_of(_html(f'<a href="{href}">A. Partner</a>')) == "A. Partner"


def test_a_plain_text_email_has_its_wrapped_addresses_reduced_and_nothing_else_changed() -> None:
    body = {"contentType": "text", "content": f"See {WRAPPED}\n\nand https://a.example/x?url=notes"}
    assert mail_links.text_of(body) == f"See {SHARED}\n\nand https://a.example/x?url=notes"
    assert mail_links.text_of(None) == mail_links.text_of({}) == ""
    assert mail_links.text_of({"contentType": "text", "content": "See https://[broken"}) == "See https://[broken"


def test_an_email_without_links_reads_as_every_other_reader_reads_it() -> None:
    page = "<style>p{}</style><div>Dear all,<br> please file &amp; serve </div><ul><li>one<li>two</ul>"
    assert mail_links.text_of(_html(page)) == mail_text.html_to_text(page)
