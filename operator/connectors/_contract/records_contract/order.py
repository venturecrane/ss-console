"""The two fixed lines a delivery's reply says about who the made sets cover, checked before a seat relays them.

``checked_reply_lines`` admits only the lines code can write (who is covered; who is left out, with one of
``REASONS``' fixed words): the seat's delivery record step reads a record's ``coverage`` through it
(runners/tasks/tasks/drafting/deliver_by_smd.py). ``on_page``, the one quote check, is records_contract.order_facts'.
Stdlib only.
"""

from __future__ import annotations

import re
from typing import Any

from records_contract.order_facts import on_page

#: Why a party is left out, and the fixed words the reply says for it.
REASONS = {
    "dismissed": "the court file shows a dismissal for them",
    "dismissal_unfiled": "a dismissal of them has been signed and is not yet filed",
    "dismissal_filing_unknown": "a request for dismissal of them appears in the file",
    "our_client": "they are our client",
    "not_requested": "your request does not ask for them",
    "not_a_defendant": "they are not a defendant in the complaint",
}


# -- the order and its reply ---------------------------------------------------------------------------------


#: The reply's two fixed lines, as a delivery record carries them to the seat (``reply_lines``' words).
_COVERS = re.compile(r"This covers: \d+\. [^;\n]+(?:; \d+\. [^;\n]+)*\.")
_NOT_COVERED = re.compile(r"Not covered: [^\n]+, because (?P<why>[^\n]+)\.")
#: The most reply lines one delivery record may carry: the covered line and every party left out.
MAX_REPLY_LINES = 40
#: The longest one reply line may be.
MAX_REPLY_LINE = 600


def checked_reply_lines(lines: Any) -> list[str]:
    """Reply lines a delivery record carries, each one ``reply_lines`` can write: one "This covers" line first,
    then "Not covered" lines whose reason is one of ``REASONS``' fixed words. ValueError on anything else, so
    a seat never relays words code did not write."""
    if not isinstance(lines, list) or not lines or len(lines) > MAX_REPLY_LINES:
        raise ValueError("reply lines: a list of 1 to 40 lines")
    if any(not isinstance(x, str) or len(x) > MAX_REPLY_LINE for x in lines):
        raise ValueError("reply lines: each a line of at most 600 characters")
    if not _COVERS.fullmatch(lines[0]):
        raise ValueError("reply lines: the first says what the work covers")
    for line in lines[1:]:
        m = _NOT_COVERED.fullmatch(line)
        if m is None or m.group("why") not in REASONS.values():
            raise ValueError("reply lines: each after the first names a party left out, with a fixed reason")
    return list(lines)


__all__ = ["REASONS", "checked_reply_lines", "on_page"]
