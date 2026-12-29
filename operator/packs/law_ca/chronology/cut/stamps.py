"""The print, fax and export stamps two prints of one page differ in, set aside before pages are compared. $0.

A copy of the old route's stamp rules (``tasks.medchron.update.select``); the cut's readers
(``signals.clean``) take a page's words without them. A stamp is known only by an anchored pattern, never
a clinical date line:

* an export or print STAMP opens its line ("Run date", "Report Date/Time", "Requested by", "Exported",
  "Generated on", "Printed");
* a page-number line alone on its line ("Page 3", "Page 3 of 9", "3 of 9");
* a line that is only a date and a time of day, among the first or last EDGE inked lines of the page
  (an EMR's print header or footer), never in the body;
* ``without_furniture`` also drops every fax, print and page-count line.
"""

from __future__ import annotations

import re

_STAMP_HEAD = (
    r"(?:run|report|print(?:ed)?|export(?:ed)?|generated|requested|created|retrieved)[ \t]*"
    r"(?:date[ \t]*/[ \t]*time|date|time|on|by|at)\b"
    r"|export(?:ed)?\b|requested[ \t]+by\b|generated[ \t]+on\b|printed\b"
)
STAMP = re.compile(rf"(?im)^[ \t]*(?:{_STAMP_HEAD})[^\n]*$")
_FURNITURE = re.compile(
    rf"(?im)^.*\b(?:fax|printed|print date|generated on|page \d+ of \d+|sent|received)\b.*$|^[ \t]*(?:{_STAMP_HEAD})[^\n]*$"
)
BARE_STAMP = re.compile(
    r"(?i)^[ \t]*\d{1,2}/\d{1,2}/(?:\d{2}|\d{4}),?[ \t]+\d{1,2}:\d{2}(?::\d{2})?(?:[ \t]*[ap]\.?m\.?)?"
    r"(?:[ \t]*\(?[a-z]{2,4}\)?)?[ \t]*$"
)
PAGE_LINE = re.compile(r"(?i)^[ \t]*(?:page[ \t]*\d+(?:[ \t]*(?:of|/)[ \t]*\d+)?|\d+[ \t]+of[ \t]+\d+)[ \t]*$")
EDGE = 2


def stamp_lines(text: str) -> list[tuple[str, bool]]:
    """Every line of `text` with whether ``strip_stamps`` sets it aside."""
    lines = (text or "").split("\n")
    inked = [i for i, ln in enumerate(lines) if ln.strip()]
    edge = set(inked[:EDGE] + inked[-EDGE:])
    return [
        (ln, bool(STAMP.match(ln) or PAGE_LINE.match(ln) or (i in edge and BARE_STAMP.match(ln))))
        for i, ln in enumerate(lines)
    ]


def strip_stamps(text: str) -> str:
    """`text` without its export and print stamp lines, its page-number lines, and a bare date-time line
    among its first or last EDGE inked lines. Nothing else is removed."""
    return "\n".join(ln for ln, stamp in stamp_lines(text) if not stamp)


def without_furniture(text: str) -> str:
    """`text` with every fax, print and page-count line removed, and its stamps."""
    return _FURNITURE.sub("", strip_stamps(text))
