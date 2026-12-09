"""Which matter a records request names: read by code from the email's own new words, never a model's.

The seat calls :func:`named` on the request (PR 2 of the work runner's ``matter_documents`` kind): its subject
and the new text of its body (:func:`new_text`, the quoted history of earlier messages cut off), against the
firm's open matter numbers. A request whose new words name no matter is answered "no matter number"; one
that names more than one, "one matter per email"; one whose number is not an open matter, "not among the
firm's open matters" (records_contract.replies). A matter number a model typed and the email lacks is
never one the email names.

What counts. A candidate is an open number standing as a whole token (``24-0417`` is not named by
``124-04178`` or ``24-0417-B``), or a token after the word "matter" ("matter #99-0001", "Matter: 23-0100",
"Matter No: 23-0100"), so a closed or unknown number is still seen and answered as not open. A candidate in
a matter number's shape (:func:`shaped`: letters or digits joined by "-", "/" or ".") always counts. A plain
run of digits (a year after "the Vale matter 2024", a claim number that happens to equal an open number)
counts only when no shaped candidate does, so it never turns a request into "one matter per email". The firm's
own number format (shaped or plain digits) is confirmed on its real requests in the rehearsal.
"""

from __future__ import annotations

import re
from collections.abc import Iterable

#: Where an email's quoted history starts: a reply header, a forward header, Outlook's separator line or its
#: "From:" block, or a line quoted with ">".
_QUOTED = re.compile(
    r"^\s*(?:On\b.{0,200}\bwrote:\s*$|-{2,}\s*(?:Original Message|Forwarded message)\s*-{2,}|_{10,}\s*$"
    r"|From:\s.+$|>)",
    re.I | re.M,
)
#: A token after the word "matter": "matter 24-0417", "matter no. 2026-PI-101", "matter #900417",
#: "Matter: 23-0100", "Matter No: 23-0100", "matter number 23-0100".
_AFTER_MATTER = re.compile(r"\bmatter\s*[:#]?\s*(?:(?:no\.?|number)\s*[:#]?\s*)?([A-Za-z0-9][\w./-]*\d[\w./-]*)", re.I)
#: A matter number's shape: letters or digits joined by a separator ("24-0417", "2026-PI-101", "23/0100").
_SHAPE = re.compile(r"^[A-Za-z0-9]+(?:[-/.][A-Za-z0-9]+)+$")
#: What may not touch a matter number on either side for it to stand as a whole token.
_EDGE = r"[\w/.-]"


def new_text(body: str) -> str:
    """The body's own new words: everything before the first line that starts quoted history."""
    text = str(body or "")
    found = _QUOTED.search(text)
    return text[: found.start()] if found else text


def shaped(number: str) -> bool:
    """Is ``number`` in a matter number's shape, not a bare run of digits or letters?"""
    return _SHAPE.match(number) is not None


def _whole(number: str, text: str) -> re.Match[str] | None:
    # Not touched by a letter, a digit or a joiner before it; after it, a joiner may end a sentence ("24-0417.")
    # but not join on to more of a token ("24-0417-B").
    return re.search(rf"(?<!{_EDGE}){re.escape(number)}(?!\w|[/.-]\w)", text, re.I)


def named(subject: str, body: str, known: Iterable[str]) -> list[str]:
    """The distinct matter numbers the request's subject and new body text name, in the order first named
    (this module's docstring says which count). Compared case aside; an open number is returned as the firm
    writes it."""
    text = f"{subject or ''}\n{new_text(body)}"
    found: dict[str, tuple[int, str]] = {}
    for number in known:
        number = str(number or "").strip()
        at = _whole(number, text) if number else None
        if at is not None:
            found.setdefault(number.casefold(), (at.start(), number))
    for m in _AFTER_MATTER.finditer(text):
        number = m.group(1).rstrip(".-/")
        found.setdefault(number.casefold(), (m.start(1), number))
    strong = [v for v in found.values() if shaped(v[1])]
    return [number for _at, number in sorted(strong or found.values())]


__all__ = ["named", "new_text", "shaped"]
