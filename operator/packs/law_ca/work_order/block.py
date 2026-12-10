"""The complaint's defendant block, admitted by code from two reads of page 1 (planner design v2, F3).

A model never returns a list of names. A complaint's text is read with ``pdftotext -layout``
(workrunner_adapters/chron_records.py ``page_texts``), so page 1 prints pleading line numbers down the left,
a ")" column beside the caption and the case number and title to its right. Code first cuts page 1 to its
caption column (``caption_column``: line numbers, the ")" column and the right column dropped), and that
column is what the reads see and what a span is confirmed on. Two independent reads each return one span:
from the "v." or "vs." mark to the role word that closes the defendants ("Defendants", "Defendant",
"Cross-Defendants"). Code admits the span only when:

* both reads returned the same span (whitespace aside);
* the span is in the caption column as printed (the text the job kept, its sha256 pinned);
* it starts at a "v." / "vs." mark and ends at a role word, with no other role word, mark or "et al." inside;
* no party line follows its role word (a caption printing "Defendant" after each party is never read as one
  party);
* page 1 carries a court caption's marks (``CAPTION_MARKS``: two at least).

The names are then cut from the block by the shared party rules (records_contract.parties ``split`` and
``resolve``: DOES and descriptions dropped by pattern), never by the reads. The law pack's vocabulary is
here too: the mark, the role words, the caption marks, and the pleading names code lists the matter's
files by.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

#: The mark that opens the other side on a caption.
V_MARK = re.compile(r"(?i)^(?:v\.|vs\.?|versus)(?=\s)")
#: The role word that closes the defendants: the span's last words.
ROLE_WORD = re.compile(
    r"(?i)(?:\bcross[\s-]*)?\bdefendants?(?:\s+and\s+(?:cross[\s-]*)?(?:complainants?|respondents?))?\s*[.,]?$"
)
#: A role word, a mark or "et al." anywhere: the block between the mark and the role word holds none.
_INSIDE = re.compile(r"(?i)\bdefendants?\b|(?<![A-Za-z])(?:v\.|vs\.)(?=\s)|\bet\.?\s+al\b")
#: A line of page 1 that is a role word and nothing else ("Defendant.", "Cross-Defendants,").
_ROLE_LINE = re.compile(r"(?i)^\s*(?:cross[\s-]*)?defendants?\s*[.,;]?\s*$")
#: How many caption-column lines past a span's role word are searched for another party's role line.
FOLLOW_LINES = 12
#: What a court caption's first page prints; two at least must be on page 1.
CAPTION_MARKS = (
    re.compile(r"(?i)\bsuperior\s+court\b"),
    re.compile(r"(?i)\bcase\s+(?:no|number)\b"),
    re.compile(r"(?i)\bcomplaint\b"),
    re.compile(r"(?i)\bplaintiffs?\b"),
    re.compile(r"(?i)\bcounty\s+of\b"),
)
MIN_MARKS = 2
#: The longest span code admits (a caption's defendant block, never a page).
MAX_SPAN = 2000

# -- the caption column of a layout page --------------------------------------------------------------------

#: A pleading line number at a line's left edge, alone or before the line's text.
_LINE_NUMBER = re.compile(r"^\s{0,8}\d{1,2}(?=\s{2,}|\s*$)")
#: The ")" column beside a caption: a ")" after a space, or closing the line.
_PAREN_COLUMN = re.compile(r"\s\)|^\)|\)\s*$")
#: A wide gap between two columns of text.
_GAP = re.compile(r"(?<=\S)\s{6,}(?=\S)")
#: How far into a line (after its number) the caption column runs at least: a ")" or a gap nearer the left
#: edge is inside the caption's own text ("(a corporation)"), never the column's edge.
MIN_COLUMN = 25


def caption_column(page: str) -> str:
    """Page 1 with its pleading line numbers, its ")" column and everything to the right of either dropped,
    line by line: the caption's own column as printed."""
    out = []
    for line in (page or "").splitlines():
        line = _LINE_NUMBER.sub("", line, count=1)
        cuts = [m.start() for p in (_PAREN_COLUMN, _GAP) for m in p.finditer(line) if m.start() >= MIN_COLUMN]
        out.append((line[: min(cuts)] if cuts else line).rstrip())
    return "\n".join(out)


# -- the matter's pleadings, by file name -------------------------------------------------------------------

CROSS = re.compile(r"(?i)\bcross[\s-]*complaint\b")
COMPLAINT = re.compile(r"(?i)\bcomplaint\b|\b(?:fac|sac|tac)\b")
#: A Doe amendment (Judicial Council CIV-105): it names a true defendant for a fictitious one.
DOE_AMENDMENT = re.compile(r"(?i)\bamendment\s+to\s+(?:the\s+)?complaint\b|\bdoe\s+amendment\b|\bfictitious\b")
#: Papers whose names say "complaint" and that are not the complaint itself.
_NOT_THE_COMPLAINT = re.compile(
    r"(?i)\b(?:answer|summons|demurrer|motion|opposition|reply|notice|proof|civil\s+case\s+cover|applications?"
    r"|stipulat\w*|orders?|declarations?|exhibits?|proposed)\b"
)
PLEADING_KINDS = (
    ("dismissal", re.compile(r"(?i)\bdismiss(?:al|ed)?\b|\brequest\s+for\s+dismissal\b")),
    ("answer", re.compile(r"(?i)\banswer\b")),
    ("cross_complaint", CROSS),
    ("doe_amendment", DOE_AMENDMENT),
)
#: The folder a matter keeps its own pleadings in; a folder of exemplars, forms or a library never counts.
PLEADINGS_FOLDER = re.compile(r"(?i)\bpleadings?\b")
NOT_THE_MATTERS = re.compile(r"(?i)\b(?:exemplars?|examples?|library|templates?|samples?|forms?|precedents?)\b")
_ORDINALS = "first second third fourth fifth sixth seventh eighth ninth tenth".split()
_AMENDED = re.compile(
    r"(?i)\b(?P<o>" + "|".join(_ORDINALS) + r"|\d{1,2}(?:st|nd|rd|th))\s+amended\b|\b(?P<a>fac|sac|tac)\b|\bamended\b"
)

#: The true name a Doe amendment gives, as the Judicial Council form prints it.
_DOE_TRUE_NAME = re.compile(
    r"(?is)true\s+name\s+of\s+(?:the\s+)?defendant\s+to\s+be\s*:?\s*(?P<n>.+?)\s*(?:,?\s*and\s+)?amends\b"
)

#: Why a span was not admitted.
READS_DIFFER = "reads_differ"
NO_SPAN = "no_span"
NOT_ON_PAGE = "not_on_page"
NO_V_MARK = "no_v_mark"
NO_ROLE_WORD = "no_role_word"
INSIDE = "role_or_mark_inside"
PARTIES_FOLLOW = "parties_follow_role_word"
NO_CAPTION = "no_caption_marks"
TOO_LONG = "span_too_long"
REFUSALS = (
    READS_DIFFER, NO_SPAN, NOT_ON_PAGE, NO_V_MARK, NO_ROLE_WORD, INSIDE, PARTIES_FOLLOW, NO_CAPTION, TOO_LONG,
)  # fmt: skip


def _flat(text: str) -> str:
    return " ".join(str(text or "").split())


@dataclass(frozen=True)
class Block:
    block: str  # the names' text, between the mark and the role word
    role: str  # the role word as printed
    quote: str  # the whole span as printed, whitespace collapsed


def _after(span: str, column: str) -> list[str]:
    """The caption column's lines after the span's end, as printed."""
    words = [re.escape(w) for w in span.split()]
    found = re.search(r"\s+".join(words), column)
    return [] if found is None else column[found.end() :].splitlines()[1:]


def _parties_follow(span: str, column: str) -> bool:
    """Whether another party's role line follows the span's role word in the next lines of the column."""
    lines = [ln for ln in _after(span, column) if ln.strip()][:FOLLOW_LINES]
    return any(_ROLE_LINE.match(ln) for ln in lines)


def admit(span_a: str | None, span_b: str | None, column: str, page: str | None = None) -> Block | str:
    """The block both reads point at, confirmed in page 1's caption column (``caption_column``); else the
    refusal code (``REFUSALS``). ``page``: page 1 whole, where the caption marks are counted (they print in
    the right column); the column itself when not given."""
    a, b = _flat(span_a or ""), _flat(span_b or "")
    if not a or not b:
        return NO_SPAN
    if a != b:
        return READS_DIFFER
    if len(a) > MAX_SPAN:
        return TOO_LONG
    if a not in _flat(column):
        return NOT_ON_PAGE
    mark = V_MARK.match(a)
    if mark is None:
        return NO_V_MARK
    role = ROLE_WORD.search(a)
    if role is None or role.start() <= mark.end():
        return NO_ROLE_WORD
    block = a[mark.end() : role.start()].strip(" ,;")
    if not block or _INSIDE.search(block):
        return INSIDE
    if _parties_follow(a, column):
        return PARTIES_FOLLOW
    if sum(1 for m in CAPTION_MARKS if m.search(page if page is not None else column)) < MIN_MARKS:
        return NO_CAPTION
    return Block(block=block, role=role.group(0).strip(" .,"), quote=a)


def own_pleading(row: dict[str, str]) -> bool:
    """Whether a listed file is in the matter's own pleadings folder (never an exemplar, form or library)."""
    folder = str(row.get("folder") or "")
    return bool(PLEADINGS_FOLDER.search(folder)) and not NOT_THE_MATTERS.search(folder)


def pleading_kind(name: str) -> str | None:
    """Which pleading a file's name says it is ("complaint", "dismissal", "answer", "cross_complaint",
    "doe_amendment"), or None for any other file."""
    for kind, pattern in PLEADING_KINDS:
        if pattern.search(name):
            return kind
    if COMPLAINT.search(name) and not _NOT_THE_COMPLAINT.search(name):
        return "complaint"
    return None


def amendment(name: str) -> int:
    """The amendment a complaint's file name states (0: the original; "amended" alone: the first)."""
    m = _AMENDED.search(name)
    if m is None:
        return 0
    if m.group("a"):
        return {"fac": 1, "sac": 2, "tac": 3}[m.group("a").lower()]
    o = (m.group("o") or "").lower()
    if not o:
        return 1
    return _ORDINALS.index(o) + 1 if o in _ORDINALS else int(re.sub(r"\D", "", o))


def operative(complaints: list[dict[str, str]]) -> dict[str, str] | None:
    """The operative complaint: the one file whose name states the highest amendment. None when there is no
    complaint, or two files share the highest rank (code does not choose between them)."""
    if not complaints:
        return None
    top = max(amendment(c["name"]) for c in complaints)
    at_top = [c for c in complaints if amendment(c["name"]) == top]
    return at_top[0] if len(at_top) == 1 else None


def doe_name(text: str) -> str | None:
    """The true name a Doe amendment's text gives a fictitious defendant, as printed; None when code cannot
    find it in the form's own words."""
    m = _DOE_TRUE_NAME.search(text or "")
    name = _flat(m.group("n")).strip(" ,;:") if m else ""
    return name if name and len(name) <= 200 else None


__all__ = [
    "Block",
    "CAPTION_MARKS",
    "REFUSALS",
    "admit",
    "amendment",
    "caption_column",
    "doe_name",
    "operative",
    "own_pleading",
    "pleading_kind",
]
