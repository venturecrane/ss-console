"""An email's body as the workspace reads it: the text with each link's address after its words, in ``<...>``.

WHY. ``mail_text.html_to_text`` keeps a link's words and drops its address, so a file shared as a link ("Signed
copy.pdf") reached the workspace's lead as a bare name, with nothing to open.

THE WORDS STAY THE WORDS. ``text`` is what code reads to decide whose format a document takes, what a request said
and what answers a question, and an address can hold a person's name or a number. So each read sends the version with
addresses beside it (``text_with_links``), for the lead's eyes only (``row_tools thread``).

A mail scanner's wrapper is reduced to the address inside it, known by its shape (an address whose ``url=`` holds a
whole address), never by a list of scanners. A wrapper of another shape is shown whole, and still opens.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from . import mail_text

_ADDRESS = re.compile(r"(?:https?|ftp|file)://[^\s<>\"\x00]+", re.IGNORECASE)
_SAID = re.compile(rf" ?<?{_ADDRESS.pattern}>?", re.IGNORECASE)
#: Around an address until the words are cut: no email's text holds it.
_MARK = "\x00"


def _inside(address: str) -> str:
    """The address a scanner's link carries in its ``url=``, or the address itself."""
    try:
        held = urllib.parse.parse_qs(urllib.parse.urlsplit(address).query).get("url", [""])[0]
    except ValueError:  # not an address urllib can split: shown as it is
        return address
    return held if _ADDRESS.fullmatch(held) else address


class _WithLinks(mail_text._TextExtractor):
    def __init__(self) -> None:
        super().__init__()
        self._link: tuple[str, int] | None = None

    def handle_starttag(self, tag: str, attrs: Any) -> None:
        super().handle_starttag(tag, attrs)
        if tag == "a":
            self._close()
            self._link = (str(dict(attrs).get("href") or "").strip(), len(self._parts))

    def handle_endtag(self, tag: str) -> None:
        if tag == "a":
            self._close()
        super().handle_endtag(tag)

    def _close(self) -> None:
        """The open link's address after its words, unless the words already say it. An email address, a phone number
        or a place in the same page is not one."""
        (href, start), self._link = self._link or ("", 0), None
        address = _inside(href)
        if _ADDRESS.match(address) and address.rstrip("/") not in _unwrapped("".join(self._parts[start:])):
            self._parts.append(f"{_MARK}{address}{_MARK}")


def _unwrapped(text: str) -> str:
    return _ADDRESS.sub(lambda m: _inside(m.group()), text)


def _cut(text: str, most: int) -> str:
    """The first ``most`` characters of the words, with every address among them whole: an address never costs an
    email its own end."""
    out: list[str] = []
    for n, part in enumerate(text.split(_MARK)):  # words, address, words, ...
        if n % 2:
            out.append(f" <{part}>")
        elif len(part) >= most:
            return "".join([*out, part[:most]])
        else:
            out.append(part)
            most -= len(part)
    return "".join(out)


def text_of(body: Any, most: int) -> str:
    """An email body part (Graph's ``{content, contentType}``) as text with its links' addresses, its words cut at
    ``most``; "" for none."""
    if not isinstance(body, dict):
        return ""
    content = str(body.get("content") or "").replace(_MARK, "")
    if str(body.get("contentType") or "").lower() != "html":
        return _unwrapped(content).strip()[:most]
    reader = _WithLinks()
    reader.feed(content)
    reader.close()
    reader._close()
    lines = [ln.strip() for ln in _unwrapped(reader.get_text()).splitlines()]
    return "\n".join(ln.strip() for ln in _cut("\n".join(ln for ln in lines if ln), most).splitlines())


def beside(body: Any, text: str, most: int) -> dict[str, str]:
    """``text_with_links`` to send beside ``text``, when the body holds a link; ``text`` itself never changes."""
    linked = text_of(body, most)
    return {"text_with_links": linked} if linked != text and _ADDRESS.search(linked) else {}


def words(text: str) -> str:
    """``text`` without its web addresses, for whatever reads an email to decide who or what it is about: a name or a
    number inside an address is not something the writer said."""
    return _SAID.sub(" ", text)


__all__ = ["beside", "text_of", "words"]
