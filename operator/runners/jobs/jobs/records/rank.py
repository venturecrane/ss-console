"""Which of the matter's files a record is likely in: ranked by its words, never filtered.

WHY (2026-11-03, measured at $0 on the A&P matter's 100 PDFs). The search
required EVERY word of the record to appear in a file name, so five of six
records matched nothing by their own words; one borrowed another record's
files, one landed on a 2,313-page set with no index while the file that held
it was a 56 KB exhibit, and one provider's eight files were cut to three in
LISTING order, dropping the one the 11-02 delivery used.

Now every PDF on the matter is SCORED against the record (code, no model):

* the words are casefolded and split on anything that is not a letter or a
  digit; stop words and credentials (``md``, ``m.d.``, ``psyd``, ``faaos``...)
  are dropped, so "Dr. Jane Roe, M.D." matches a file named "Roe records";
* 2 per provider word in the file name, 1 per other word the record asked
  with, 1 per date token (year, month name, day) of ``hints.dates``;
* a file scoring 0 is never a candidate. A record no file scores for has no
  candidate, and the job holds that record rather than reading a guess.

The caller takes the best :data:`TOP` and breaks ties on its own (a complete
page index first, then fewer pages), which needs the downloaded file.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

# The internal-paper test lives in the records contract, which the work runner's matter_records kind reads
# too: one copy (records_contract.internal). Every name is used here or re-exported for the lane.
from records_contract.internal import NO_MARKS, Marks, internal, names_folder, phrase
from records_contract.internal import _INTERNAL  # noqa: F401 - the lane's tests pin the shared default by this name

# How a file's name relates to the record's words lives there too (records_contract.relate), so the kind
# and this ranking relate a file to a request alike.
from records_contract.relate import _MONTHS, CREDENTIALS, STOP, _words, date_tokens, score, tokens

#: Files kept for a record before the tie-break (the job then keeps the best 3).
TOP = 8
#: Words a request can carry beside a file's own name and still mean the whole file.
_WHOLE_EXTRA = frozenset("whole entire full complete copy attached attach pdf page pages pp folder".split())


def is_pdf(row: dict[str, Any]) -> bool:
    return str(row.get("fileExtension") or "").strip().lower().lstrip(".") == "pdf"


_PAGE_RANGE = re.compile(r"\bpages?\s+\d", re.I)
#: Words that frame a file's name without narrowing it (2026-11-24, live: "the
#: file named <name>.pdf on matter 900417" was cut to 4 pages because "named"
#: and the matter number read as extra words).
_FRAMING = frozenset("file named called titled entitled document folder pdf msg matter".split())
#: "on matter 900417", "in matter no. 2026-PI-101", "matter #900417": the matter
#: the request is about, never a part of the file.
_MATTER_REF = re.compile(r"\bmatter\s+(?:no\.?\s*|number\s+|#\s*)?[\w./-]*\d[\w./-]*", re.I)
_PAGE_COUNT = re.compile(r"\b(\d+)[\s-]pages?\b", re.I)


def narrowed(rec: dict[str, Any]) -> bool:
    """Does the record ask for a PART of a document: a date of service or a
    page range in its hints, or a page range in its own words ("page 3 of",
    "pages 12-14")? Only then is a found document cut to pages."""
    hints = rec.get("hints") or {}
    if hints.get("dates") or hints.get("date") or hints.get("pages"):
        return True
    return _PAGE_RANGE.search(str(rec.get("asked") or "")) is not None


def marks_of(run: Any) -> Marks:
    """The marks of the firm a job runs for (``run.firm``), or :data:`NO_MARKS`."""
    firm = getattr(run, "firm", None)
    return firm.internal_marks() if firm is not None else NO_MARKS


#: Kinds of document: filler for scoring (:data:`STOP`), but "the MRI report"
#: is not "the MRI records", so a name must carry them to BE the document.
_KIND = frozenset("records record notes note report reports visit visits".split())
#: Words a document's own name may carry beside the record's: a copy's state,
#: the file type, articles.
_AS_FILED = frozenset("copy final signed executed conformed scanned pdf msg a an the of".split())


def _document_words(rec: dict[str, Any]) -> set[str]:
    provider, _asked, _dates = _words(rec)
    asked = tokens(rec.get("asked")) - (STOP - _KIND) - CREDENTIALS
    return {_stem(t) for t in provider | asked}


def extra_words(rec: dict[str, Any], name: Any) -> int:
    """Words of the file's name beyond the record's own, its provider's, a
    date's and :data:`_AS_FILED`: "MRI report request letter" has 2 over "the
    MRI report", "Valley Imaging MRI report 2025-03-04" none for a record whose
    provider is Valley Imaging."""
    provider, _asked, _dates = _words(rec)
    allowed = {_stem(t) for t in provider} | _document_words(rec) | _AS_FILED
    allowed |= set(_MONTHS) | {m[:3] for m in _MONTHS}
    return sum(1 for t in tokens(name) if not t.isdigit() and _stem(t) not in allowed)


def names_the_document(rec: dict[str, Any], name: Any, marks: Marks = NO_MARKS) -> bool:
    """Is the file called ``name`` named for the document the record asks
    for: one whole document (not narrowed, not every document of a kind), the
    name carrying every word of the record, its provider's included
    (:func:`text_matches`), and not an internal paper (:func:`internal`).
    Such files are tried first, fewest :func:`extra_words` first
    (``search.order``). The name may say more ("MRI records 2024-2026", "MRI
    report request letter"), so this alone never sends a file whole
    (:func:`is_the_document`).

    2026-11-24: two jobs on one request sent pages 2-5 of a file the page
    finder matched by its text, and SMD rejected both; the document asked for
    was another file, 17 pages, sent whole by the next job."""
    return not rec.get("every") and not narrowed(rec) and text_matches(name, rec) > 0 and not internal(name, rec, marks)


def is_the_document(rec: dict[str, Any], name: Any, marks: Marks = NO_MARKS) -> bool:
    """Is the file the document itself, by its name: :func:`names_the_document`,
    the name carrying every word of the record, its kind included ("report",
    "bills"), and nothing else but the provider, dates and :data:`_AS_FILED`."""
    have = {_stem(t) for t in tokens(name)}
    return names_the_document(rec, name, marks) and _document_words(rec) <= have and extra_words(rec, name) == 0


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
    counts = set(_PAGE_COUNT.findall(raw))  # "the 17-page declaration"
    # Kinds of document count ("report" is not "records", 2026-12-03): "the
    # MRI report" never names "MRI Records.pdf", nor "MRI.pdf" whole.
    stop = STOP - _KIND
    asked = {_stem(t) for t in tokens(_MATTER_REF.sub(" ", raw)) - stop - CREDENTIALS}
    want = {_stem(t) for t in tokens(label) - stop - CREDENTIALS - {"pdf"}}
    if not want - {_stem(k) for k in _KIND} or not want <= asked:  # a kind alone names nothing
        return False
    framed = {_stem(t) for t in tokens(folder) - stop - CREDENTIALS} if names_folder(rec, folder) else set()
    extra = asked - want - _WHOLE_EXTRA - _FRAMING - framed
    if extra and (extra - {t for t in extra if t.isdigit() and t in counts} or not asked & {"page", "pages"}):
        return False
    return True


#: The kinds of matter file a record can be found in: a PDF, and an Outlook
#: email, which the job turns into a PDF of its own (``emails.py``, 2026-11-24:
#: an attorney's parent statements sat in 262 emails on the matter).
EXTENSIONS = frozenset({"pdf", "msg"})


def extension(row: dict[str, Any]) -> str:
    return str(row.get("fileExtension") or "").strip().lower().lstrip(".")


def _stem(token: str) -> str:
    """A word without a plural ``s``, so "statements" meets "statement"."""
    return token[:-1] if len(token) > 3 and token.endswith("s") and not token.endswith("ss") else token


def text_matches(text: Any, rec: dict[str, Any]) -> int:
    """How many of the record's words a text carries (an email's subject and
    body, or a file's name), when it carries every one of them (plurals aside),
    else 0. Code, no model: the candidates the page finder is then paid to read."""
    provider, asked, dates = _words(rec)
    want = {_stem(t) for t in provider | asked}
    have = {_stem(t) for t in tokens(text)}
    if not want or not want <= have:
        return 0
    return len(want) + len(dates & tokens(text))


def rank(
    rows: list[dict[str, Any]],
    rec: dict[str, Any],
    top: int = TOP,
    marks: Marks = NO_MARKS,
    folder_of: Callable[[dict[str, Any]], str] | None = None,
) -> list[tuple[str, int]]:
    """``[(file_id, score)]`` for the matter's PDFs and emails that score above
    0, best first (smaller file, then id, breaking a tie), at most ``top``. An
    internal file (:func:`internal`: its name, and given ``folder_of`` its
    folder's path) is never one."""
    scored = []
    for row in rows:
        if extension(row) not in EXTENSIONS or not row.get("id"):
            continue
        if internal(row.get("name"), rec, marks, folder_of(row) if folder_of else ""):
            continue
        s = score(row.get("name"), rec)
        if s > 0:
            scored.append((-s, int(row.get("sizeBytes") or 0), str(row["id"])))
    return [(fid, -neg) for neg, _size, fid in sorted(scored)[:top]]


__all__ = [
    "CREDENTIALS",
    "EXTENSIONS",
    "NO_MARKS",
    "Marks",
    "STOP",
    "TOP",
    "date_tokens",
    "extension",
    "extra_words",
    "internal",
    "is_pdf",
    "is_the_document",
    "marks_of",
    "names_folder",
    "names_the_document",
    "names_whole",
    "phrase",
    "narrowed",
    "rank",
    "score",
    "text_matches",
    "tokens",
]
