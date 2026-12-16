"""An email's body as the workspace reads it: the text with each link's address after its words, in ``<...>``.

WHY. ``mail_text.html_to_text`` keeps a link's words and drops its address, so a file shared as a link ("Signed
copy.pdf") reached the workspace's lead as a bare name, with nothing to open. ``mail_text`` is a copy shared with the
Operator's own reading of mail and with the sender's signature block, so it stays as it is: only the workspace's two
reads (``handover_mail``, and ``firm_answer``'s ``text_with_links``) use this one.

A mail scanner's wrapper is reduced to the address inside it, known by its shape (an address whose ``url=`` holds a
whole address), never by a list of scanners. A wrapper of another shape is shown whole, and still opens.
"""

from __future__ import annotations

import re
import urllib.parse
from typing import Any

from . import mail_text

_ADDRESS = re.compile(r"(?:https?|ftp|file)://[^\s<>\"]+", re.IGNORECASE)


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
            self._parts.append(f" <{address}>")


def _unwrapped(text: str) -> str:
    return _ADDRESS.sub(lambda m: _inside(m.group()), text)


def text_of(body: Any) -> str:
    """An email body part (Graph's ``{content, contentType}``) as text with its links' addresses; "" for none."""
    if not isinstance(body, dict):
        return ""
    content = str(body.get("content") or "")
    if str(body.get("contentType") or "").lower() != "html":
        return _unwrapped(content).strip()
    reader = _WithLinks()
    reader.feed(content)
    reader.close()
    reader._close()
    lines = [ln.strip() for ln in _unwrapped(reader.get_text()).splitlines()]
    return "\n".join(ln for ln in lines if ln)


__all__ = ["text_of"]
