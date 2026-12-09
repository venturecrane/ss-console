"""Whether a record's words NAME a file whole, ask for a part of one, or carry every word of a file's name.

Moved here from the records lane's ``jobs/records/rank.py`` (2026-12-09) so the lane and the work runner's
``matter_documents`` kind read one copy: ``jobs.records.rank`` imports these back. A record here is the
lane's ``{"asked": <the request's own words>, "hints": {...}}``; the work runner's kind passes ``asked`` alone.
Code, never a model.
"""

from __future__ import annotations

import re
from typing import Any

from records_contract.internal import names_folder
from records_contract.relate import CREDENTIALS, STOP, _words, tokens

#: Kinds of document: filler for scoring (:data:`STOP`), but "the MRI report"
#: is not "the MRI records", so a name must carry them to BE the document.
KIND = frozenset("records record notes note report reports visit visits".split())
#: Words a request can carry beside a file's own name and still mean the whole file.
WHOLE_EXTRA = frozenset("whole entire full complete copy attached attach pdf page pages pp folder".split())
PAGE_RANGE = re.compile(r"\bpages?\s+\d", re.I)
#: Words that frame a file's name without narrowing it (2026-11-24, live: "the
#: file named <name>.pdf on matter 900417" was cut to 4 pages because "named"
#: and the matter number read as extra words).
FRAMING = frozenset("file named called titled entitled document folder pdf msg matter".split())
#: "on matter 900417", "in matter no. 2026-PI-101", "matter #900417": the matter
#: the request is about, never a part of the file.
MATTER_REF = re.compile(r"\bmatter\s+(?:no\.?\s*|number\s+|#\s*)?[\w./-]*\d[\w./-]*", re.I)
PAGE_COUNT = re.compile(r"\b(\d+)[\s-]pages?\b", re.I)


def stem(token: str) -> str:
    """A word without a plural ``s``, so "statements" meets "statement"."""
    return token[:-1] if len(token) > 3 and token.endswith("s") and not token.endswith("ss") else token


def narrowed(rec: dict[str, Any]) -> bool:
    """Does the record ask for a PART of a document: a date of service or a
    page range in its hints, or a page range in its own words ("page 3 of",
    "pages 12-14")? Only then is a found document cut to pages."""
    hints = rec.get("hints") or {}
    if hints.get("dates") or hints.get("date") or hints.get("pages"):
        return True
    return PAGE_RANGE.search(str(rec.get("asked") or "")) is not None


def names_whole(rec: dict[str, Any], label: Any, folder: Any = "") -> bool:
    """Does the record NAME the file called ``label`` (a file's name, or its
    folder's), asking for the whole of it? Code, never a model: every word of
    the label (stop words aside) is in the record's words, and the record asks
    for nothing narrower: no date or page range in its hints, and no word
    beyond the label's but stop words, "whole", "copy", "attached" and the
    like, and a page count ("the 17-page declaration"). "the ER visit of 3/2
    from the hospital records" names a part of a file, never the file.
    Framing around the name is not narrowing: "the file named X.pdf on matter
    900417", "the document called X", "file X.pdf from the Y folder" (the
    file's own ``folder``)."""
    if narrowed(rec):
        return False
    raw = str(rec.get("asked") or "")
    counts = set(PAGE_COUNT.findall(raw))  # "the 17-page declaration"
    # Kinds of document count ("report" is not "records", 2026-12-03): "the
    # MRI report" never names "MRI Records.pdf", nor "MRI.pdf" whole.
    stop = STOP - KIND
    asked = {stem(t) for t in tokens(MATTER_REF.sub(" ", raw)) - stop - CREDENTIALS}
    want = {stem(t) for t in tokens(label) - stop - CREDENTIALS - {"pdf"}}
    if not want - {stem(k) for k in KIND} or not want <= asked:  # a kind alone names nothing
        return False
    framed = {stem(t) for t in tokens(folder) - stop - CREDENTIALS} if names_folder(rec, folder) else set()
    extra = asked - want - WHOLE_EXTRA - FRAMING - framed
    if extra and (extra - {t for t in extra if t.isdigit() and t in counts} or not asked & {"page", "pages"}):
        return False
    return True


def text_matches(text: Any, rec: dict[str, Any]) -> int:
    """How many of the record's words a text carries (an email's subject and
    body, or a file's name), when it carries every one of them (plurals aside),
    else 0. Code, no model: the candidates the page finder is then paid to read."""
    provider, asked, dates = _words(rec)
    want = {stem(t) for t in provider | asked}
    have = {stem(t) for t in tokens(text)}
    if not want or not want <= have:
        return 0
    return len(want) + len(dates & tokens(text))


__all__ = [
    "FRAMING",
    "KIND",
    "MATTER_REF",
    "PAGE_COUNT",
    "PAGE_RANGE",
    "WHOLE_EXTRA",
    "names_whole",
    "narrowed",
    "stem",
    "text_matches",
]
