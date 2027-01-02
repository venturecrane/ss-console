"""A propounded set's requests, read and renumbered by code (design B, B1).

A request is its label line ("SPECIAL INTERROGATORY NO. 4", "**REQUEST FOR
ADMISSION NO. 4:**") and its text: the paragraphs up to the next label, or, for
the last request, the one paragraph after its label. A label that carries its
text on the same line ("REQUEST FOR ADMISSION NO. 4: Admit that ...") is that
request alone. The paragraph that follows a set's last request with no label
and no heading (a production set's time-and-place paragraph) is the set's own,
never the request's: nothing here removes or numbers it.

A line that only begins with a request's words is not a label: "Special
Interrogatory No. 41 asked the date" is a sentence, and a label's words are
followed by nothing, or by a colon or period before its text.

``renumber`` numbers the labels of one kind from the set's first label, in
order, and rewrites the set's own references to its requests ("Request for
Admission No. 7") to match. A number two labels shared is not rewritten in a
reference: the reference is named instead, never guessed.
"""

from __future__ import annotations

import re

#: Each variant's label words (``sets.VARIANTS`` keys).
WORDS = {
    "special_interrogatories": r"SPECIAL\s+INTERROGATORY",
    "requests_for_admission": r"REQUEST\s+FOR\s+ADMISSION",
    "requests_for_production": r"REQUEST\s+FOR\s+PRODUCTION(?:\s+OF\s+DOCUMENTS)?",
}


def _label(variant: str) -> re.Pattern[str]:
    return re.compile(rf"(?im)^([^\w\n]*)({WORDS[variant]})(\s+NO\.?\s*)(\d+)(.*)$")


#: What may follow a label's number on its own line: closing marks, then text
#: only after a colon or period.
_ALONE = re.compile(r"^[\s*_)\]]*[:.]?[\s*_]*$")
#: A bold label's closing marks ("**SPECIAL INTERROGATORY NO. 4:**") are not
#: text: before 2026-11-25 the second "*" read as the request's words, so a
#: set's last request ended at its label and a top-up went between the two.
_INLINE = re.compile(r"^[\s*_)\]]*[:.][\s*_]*[^\s*_]")


def _labels(doc: str, variant: str) -> list[re.Match[str]]:
    return [m for m in _label(variant).finditer(doc) if _ALONE.match(m.group(5)) or _INLINE.match(m.group(5))]


def count(doc: str, variant: str) -> int:
    """How many requests of ``variant`` the set carries: its label lines."""
    return len(_labels(doc, variant))


def variant_of(doc: str) -> str | None:
    """The one variant whose labels the set carries; None for none or several."""
    found = [v for v in WORDS if _labels(doc, v)]
    return found[0] if len(found) == 1 else None
