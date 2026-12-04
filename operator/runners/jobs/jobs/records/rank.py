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
from dataclasses import dataclass
import unicodedata
from typing import Any

#: Files kept for a record before the tie-break (the job then keeps the best 3).
TOP = 8
STOP = frozenset(
    "a an and any all as at by for from in into me my of on or our please send the their this to with records record "
    "copy copies file files documents document notes note report reports visit visits every each attached attach "
    "email emails".split()
)
CREDENTIALS = frozenset("md m d do psyd phd abpp atr bc faaos faoa dr np pa rn".split())
_MONTHS = "january february march april may june july august september october november december".split()
_WORD = re.compile(r"[a-z0-9]+")
_MDY = re.compile(r"\b(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})\b")


def _norm(token: str) -> str:
    return token.lstrip("0") or "0" if token.isdigit() else token


def tokens(text: Any) -> set[str]:
    """Casefolded letter-or-digit runs, numbers without leading zeros."""
    return {_norm(t) for t in _WORD.findall(str(text or "").casefold())}


def date_tokens(dates: Any) -> set[str]:
    """Each date's year, month (number, name, 3-letter name) and day."""
    out: set[str] = set()
    for d in dates if isinstance(dates, list) else [dates] if dates else []:
        out |= tokens(d) - CREDENTIALS
        for m, day, year in _MDY.findall(str(d)):
            if 1 <= int(m) <= 12:
                name = _MONTHS[int(m) - 1]
                out |= {name, name[:3], _norm(m), _norm(day), year[-2:] if len(year) == 2 else year}
    for name in list(out):
        if name in _MONTHS:
            out.add(name[:3])
    return out


def _words(rec: dict[str, Any]) -> tuple[set[str], set[str], set[str]]:
    hints = rec.get("hints") or {}
    provider = tokens(hints.get("provider")) - STOP - CREDENTIALS
    dates = date_tokens(hints.get("dates") or hints.get("date"))
    asked = tokens(rec.get("asked")) - STOP - CREDENTIALS - provider - dates
    return provider, asked, dates


def score(name: Any, rec: dict[str, Any]) -> int:
    have = tokens(name)
    provider, asked, dates = _words(rec)
    return 2 * len(provider & have) + len(asked & have) + len(dates & have)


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


def names_folder(rec: dict[str, Any], folder: Any) -> bool:
    """Do the record's words name ``folder`` as a folder: its name followed by
    the word "folder" ("from the Discovery folder")? Only then do the folder's
    words frame a file's name (re-review of #4210: "the Banner ER records" is
    the ER part of Banner.pdf, never Banner.pdf because it sits in a folder ER)."""
    name = " ".join(_WORD.findall(str(folder or "").casefold()))
    if not name:
        return False
    asked = " ".join(_WORD.findall(str(rec.get("asked") or "").casefold()))
    return re.search(rf"\b{re.escape(name)} folder\b", asked) is not None


def narrowed(rec: dict[str, Any]) -> bool:
    """Does the record ask for a PART of a document: a date of service or a
    page range in its hints, or a page range in its own words ("page 3 of",
    "pages 12-14")? Only then is a found document cut to pages."""
    hints = rec.get("hints") or {}
    if hints.get("dates") or hints.get("date") or hints.get("pages"):
        return True
    return _PAGE_RANGE.search(str(rec.get("asked") or "")) is not None


#: Our own and the firm's internal papers: never a record sent out, unless the
#: request names one ("the attorney notes re the MRI"). The shared default every
#: firm keeps: a firm's ``records-firm.yaml`` ADDS words and folders
#: (:class:`Marks`), and can never remove one of these.
_SEP = r"[\s_-]+"
_INTERNAL = re.compile(
    rf"\b(?:attorney{_SEP}notes?|notes?\s+re(?=[\s.:,;)]|$)|privileged|work{_SEP}product"
    rf"|internal(?!{_SEP}med)|smd|memo{_SEP}to{_SEP}file|drafts?)\b"
)


@dataclass(frozen=True)
class Marks:
    """One firm's own internal-paper marks, beside :data:`_INTERNAL`: words a
    file's name carries (``internal_name_words``) and whole folder names
    (``internal_folder_names``), from ``records-firm.yaml`` (``firm.py``)."""

    words: tuple[str, ...] = ()
    folders: tuple[str, ...] = ()


#: No firm marks: the shared default alone.
NO_MARKS = Marks()


#: A letter or digit run in any script (``_`` is a separator, not a letter).
_ALNUM = re.compile(r"[^\W_]+")


def phrase(text: Any) -> str:
    """A firm mark's matching form, and a file name's or folder's: accents
    folded ("Privilégié" is "privilegie"), casefolded, every run of letters or
    digits joined by one space, so any other character (an apostrophe, a dot,
    "&", "_", "-") separates words: "Attorney's Eyes Only" is "attorney s
    eyes only" and "case.memo" is "case memo". Empty when the text has no
    letter or digit (``firm.py`` refuses such an entry)."""
    folded = "".join(
        c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c)
    ).casefold()
    return " ".join(_ALNUM.findall(folded))


def _has(text: str, mark: str) -> bool:
    """Does the :func:`phrase` ``text`` carry the phrase ``mark`` as whole words?"""
    return bool(mark) and f" {mark} " in f" {text} "


def marks_of(run: Any) -> Marks:
    """The marks of the firm a job runs for (``run.firm``), or :data:`NO_MARKS`."""
    firm = getattr(run, "firm", None)
    return firm.internal_marks() if firm is not None else NO_MARKS


def _internal_folder(rec: dict[str, Any], folder: Any, folders: tuple[str, ...]) -> bool:
    """Is any folder of the path ``folder`` ("Medical/Attorney Work") one of the
    firm's internal folder names, whole and case-insensitive, and not a folder
    the record itself names (:func:`names_folder`)?"""
    wanted = {phrase(f) for f in folders} - {""}
    return any(
        phrase(seg) in wanted and not names_folder(rec, seg) for seg in str(folder or "").split("/") if phrase(seg)
    )


def internal(name: Any, rec: dict[str, Any], marks: Marks = NO_MARKS, folder: Any = "") -> bool:
    """Does the file's name mark it internal (:data:`_INTERNAL`, and the firm's
    own ``marks.words``) in words the record does not itself ask with, or does
    it sit in one of the firm's internal folders (``marks.folders``, by its
    ``folder`` path)? Such a file is never a records candidate. Read on the
    name as written, so "Notes Re-Evaluation" (a hyphen) and "Internal Med"
    are a clinic's words, not ours. A firm's words are matched on the
    :func:`phrase` of the name, the request's words on its phrase too."""
    text = str(name or "").casefold()
    found = {" ".join(_WORD.findall(m.group(0))) for m in _INTERNAL.finditer(text)}
    asked = " ".join(_WORD.findall(str(rec.get("asked") or "").casefold()))
    if any(re.search(rf"\b{re.escape(m)}\b", asked) is None for m in found):
        return True
    named, asked_phrase = phrase(name), phrase(rec.get("asked"))
    if any(_has(named, w) and not _has(asked_phrase, w) for w in {phrase(w) for w in marks.words}):
        return True
    return bool(marks.folders) and _internal_folder(rec, folder, tuple(marks.folders))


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
