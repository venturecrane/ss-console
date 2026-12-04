"""Every matter number a request email names, read by code (2026-12-03).

THE DAY IT WENT WRONG. One attorney email asked for discovery responses in two
matters of the same court case, and a joint demand across both. The model
resolved ONE matter, started drafting there, and told the attorney "Please send
the request for matter <second> in its own email" and that "a demand is
prepared on one matter at a time". The Captain's rule: one email that names
several matters starts one job per matter, for each kind asked, and the firm
is never asked to resend or split anything.

Which matters an email names is therefore code's, never the model's choice of
one: :func:`numbers` lists every matter number written after the word
"matter" or "matters" in the sender's own words, as a list ("matters 900201
and 900202", "matter #900201, 900202 & 900203", "matter 900201 and matter
900202"). A bare digit run anywhere else in the email is not read: dates,
amounts, page counts and court case numbers share that shape, so only the
firm's own word for a matter anchors a number.

The demand lane uses it to route a request naming several matters to the
joint demand's door (``hermes-smd-lanes/demand.py``), never a demand on the
first matter alone.

Never raises; an unreadable text names nothing.
"""

from __future__ import annotations

import re

#: The firm's word for a matter, optionally "no." / "number(s)" / "#", then the list.
_ANCHOR = re.compile(r"\bmatters?\b(?:\s+(?:nos?\.?|numbers?))?\s*[:#]?\s*", re.IGNORECASE)
#: One matter number: starts with a digit, or a short letter prefix and a dash
#: ("PI-2026-0001"); at least three characters.
_NUMBER = re.compile(r"#?\s*((?:[A-Za-z]{1,6}-)?\d[\w-]{2,40})")
#: What may sit between two numbers of one list.
_SEPARATOR = re.compile(
    r"\s*(?:,|;|/|&|\band\b|\bor\b)\s*(?:(?:and|or|&)\s+)?(?:matters?\b(?:\s+(?:nos?\.?|numbers?))?\s*[:#]?\s*)?",
    re.IGNORECASE,
)
#: Most numbers one email is read for; past this it is not a request list.
MAX_NUMBERS = 12


def _clean(token: str) -> str:
    token = token.strip().rstrip(".-_")
    return token[:-2] if token.lower().endswith("'s") else token


def numbers(text: object) -> tuple[str, ...]:
    """Every distinct matter number the text names after "matter(s)", in the
    order first written. ``()`` for anything that is not text."""
    if not isinstance(text, str) or not text:
        return ()
    found: list[str] = []
    for anchor in _ANCHOR.finditer(text):
        at = anchor.end()
        while len(found) < MAX_NUMBERS:
            hit = _NUMBER.match(text, at)
            if hit is None:
                break
            number = _clean(hit.group(1))
            if number and number not in found:
                found.append(number)
            sep = _SEPARATOR.match(text, hit.end())
            if sep is None or sep.end() == hit.end():
                break
            at = sep.end()
    return tuple(found)


def norm(number: object) -> str:
    """A matter number as compared: whitespace collapsed, case folded."""
    return " ".join(str(number or "").split()).casefold()


__all__ = ["MAX_NUMBERS", "norm", "numbers"]
