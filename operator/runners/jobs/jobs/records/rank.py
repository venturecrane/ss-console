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

from records_contract.internal import names_folder
from records_contract.relate import _MONTHS, CREDENTIALS, STOP, _words, date_tokens, score, tokens
from records_contract.whole import KIND as _KIND
from records_contract.whole import names_whole, narrowed, text_matches
from records_contract.whole import stem as _stem

#: Files kept for a record before the tie-break (the job then keeps the best 3).
TOP = 8
_WORD = re.compile(r"[a-z0-9]+")


def is_pdf(row: dict[str, Any]) -> bool:
    return str(row.get("fileExtension") or "").strip().lower().lstrip(".") == "pdf"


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


#: The kinds of matter file a record can be found in: a PDF, and an Outlook
#: email, which the job turns into a PDF of its own (``emails.py``, 2026-11-24:
#: an attorney's parent statements sat in 262 emails on the matter).
EXTENSIONS = frozenset({"pdf", "msg"})


def extension(row: dict[str, Any]) -> str:
    return str(row.get("fileExtension") or "").strip().lower().lstrip(".")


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
