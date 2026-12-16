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


def _read(body: Any) -> str:
    return mail_links.text_of(body, 20000)


def _a(address: str, words: str) -> str:
    return f'<a class="x" href="{address.replace("&", "&amp;")}">{words}</a>'


@pytest.mark.parametrize("address", [SHARED, WRAPPED])
def test_a_shared_file_is_its_words_and_the_address_it_opens_at(address: str) -> None:
    """FALSIFIER: read the words alone and "Signed copy.pdf" looks attached, with nothing to open."""
    got = _read(_html(f"<p>Please add this: {_a(address, '<b>Signed copy.pdf</b>')}.</p><p>Thanks</p>"))
    assert got == f"Please add this: Signed copy.pdf <{SHARED}>.\nThanks"


def test_an_address_the_words_already_say_is_not_said_twice() -> None:
    assert _read(_html(_a(WRAPPED, SHARED.replace("&", "&amp;")))) == SHARED
    assert _read(_html(_a("https://firm.example/", "https://firm.example"))) == "https://firm.example"


def test_a_link_around_a_picture_or_never_closed_still_shows_its_address() -> None:
    assert _read(_html(_a(SHARED, '<img src="cid:icon">'))) == f"<{SHARED}>"
    assert _read(_html('<a href="https://a.example/1">one <a href="https://a.example/2">two')) == (
        "one  <https://a.example/1>two <https://a.example/2>"
    )


@pytest.mark.parametrize("href", ["mailto:a.partner@firm.example", "tel:+15550100", "#top", "", "javascript:x()"])
def test_an_email_address_a_phone_number_or_a_place_in_the_page_is_not_a_link_to_open(href: str) -> None:
    assert _read(_html(f'<a href="{href}">A. Partner</a>')) == "A. Partner"


def test_a_plain_text_email_has_its_wrapped_addresses_reduced_and_nothing_else_changed() -> None:
    body = {"contentType": "text", "content": f"See {WRAPPED}\n\nand https://a.example/x?url=notes"}
    assert _read(body) == f"See {SHARED}\n\nand https://a.example/x?url=notes"
    assert _read(None) == _read({}) == ""
    assert _read({"contentType": "text", "content": "See https://[broken"}) == "See https://[broken"


def test_an_email_without_links_reads_as_every_other_reader_reads_it() -> None:
    page = "<style>p{}</style><div>Dear all,<br> please file &amp; serve </div><ul><li>one<li>two</ul>"
    assert _read(_html(page)) == mail_text.html_to_text(page)


def test_addresses_never_cost_a_long_email_its_end() -> None:
    """FALSIFIER: cut after the addresses are in and the last line, often the ask itself, is gone."""
    page = "".join(f"<p>{_a(SHARED, 'paper')}</p>" for _ in range(50)) + "<p>Please file them all.</p>"
    words = mail_text.html_to_text(page)
    got = mail_links.text_of(_html(page), len(words))
    assert got.endswith("Please file them all.") and got.count(f"<{SHARED}>") == 50
    assert mail_links.text_of(_html(page), 12) == f"paper <{SHARED}>\npaper <{SHARED}>\n"[:-1]
    assert mail_links.text_of(_html(_a(SHARED, "a" * 30)), 10) == "a" * 10


def test_nothing_is_sent_beside_an_email_that_holds_no_link() -> None:
    for body in (_html("<p>Thanks &amp;amp; regards</p>"), {"contentType": "text", "content": "Thanks"}, None):
        text = mail_text.html_to_text(body["content"]) if body else ""
        assert mail_links.beside(body, text, 8000) == {}


def test_the_words_alone_hold_no_address() -> None:
    said = f"Ann Roe: use Copy.pdf <{SHARED}>, see https://a.example/2031-0007\nThanks"
    assert mail_links.words(said) == "Ann Roe: use Copy.pdf , see \nThanks"
