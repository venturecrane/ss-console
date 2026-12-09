"""The complaint's defendant block, admitted by code from two reads of page 1 (planner design v2, F3).

A model never returns a list of names. Two independent reads each return one span of page 1 as printed: from
the "v." or "vs." mark to the role word that closes the defendants ("Defendants", "Defendant",
"Cross-Defendants"). Code admits the span only when:

* both reads returned the same span (whitespace aside);
* the span is on page 1's text as printed (the text the job kept, its sha256 pinned);
* it starts at a "v." / "vs." mark and ends at a role word, with no other role word or mark inside;
* page 1 carries a court caption's marks (``CAPTION_MARKS``: two at least).

The names are then cut from the block by the shared party rules (records_contract.parties ``split`` and
``resolve``: DOES and descriptions dropped by pattern), never by the reads.

The law pack's vocabulary is here: the mark, the role words, the caption marks and the pleading names code
lists the matter's files by.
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
#: A role word or a mark anywhere: the block between them must hold neither.
_ROLE_ANYWHERE = re.compile(r"(?i)\bdefendants?\b")
_V_ANYWHERE = re.compile(r"(?i)(?<![A-Za-z])(?:v\.|vs\.)(?=\s)")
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

#: The pleadings code lists a matter's files by (file name, lower case): the complaint and its amendments
#: first, then what can change who is in the action.
CROSS = re.compile(r"(?i)\bcross[\s-]*complaint\b")
COMPLAINT = re.compile(r"(?i)\bcomplaint\b|\b(?:fac|sac|tac)\b")
_NOT_THE_COMPLAINT = re.compile(
    r"(?i)\b(?:answer|summons|demurrer|motion|opposition|reply|notice|proof|civil\s+case\s+cover)\b"
)
PLEADING_KINDS = (
    ("dismissal", re.compile(r"(?i)\bdismiss(?:al|ed)?\b|\brequest\s+for\s+dismissal\b")),
    ("answer", re.compile(r"(?i)\banswer\b")),
    ("cross_complaint", CROSS),
)
#: The amendment a complaint's name carries, as a rank: the highest is the operative one.
_AMENDED = (
    (re.compile(r"(?i)\b(?:fourth\s+amended|4th\s+amended)\b"), 4),
    (re.compile(r"(?i)\b(?:third\s+amended|3rd\s+amended|tac)\b"), 3),
    (re.compile(r"(?i)\b(?:second\s+amended|2nd\s+amended|sac)\b"), 2),
    (re.compile(r"(?i)\b(?:first\s+amended|1st\s+amended|amended|fac)\b"), 1),
)

#: Why a span was not admitted.
READS_DIFFER = "reads_differ"
NO_SPAN = "no_span"
NOT_ON_PAGE = "not_on_page"
NO_V_MARK = "no_v_mark"
NO_ROLE_WORD = "no_role_word"
INSIDE = "role_or_mark_inside"
NO_CAPTION = "no_caption_marks"
TOO_LONG = "span_too_long"
REFUSALS = (READS_DIFFER, NO_SPAN, NOT_ON_PAGE, NO_V_MARK, NO_ROLE_WORD, INSIDE, NO_CAPTION, TOO_LONG)


def _flat(text: str) -> str:
    return " ".join(str(text or "").split())


@dataclass(frozen=True)
class Block:
    block: str  # the names' text, between the mark and the role word
    role: str  # the role word as printed
    quote: str  # the whole span as printed, whitespace collapsed


def admit(span_a: str | None, span_b: str | None, page1: str) -> Block | str:
    """The block both reads point at, confirmed on page 1; else the refusal code (``REFUSALS``)."""
    a, b = _flat(span_a or ""), _flat(span_b or "")
    if not a or not b:
        return NO_SPAN
    if a != b:
        return READS_DIFFER
    if len(a) > MAX_SPAN:
        return TOO_LONG
    if a not in _flat(page1):
        return NOT_ON_PAGE
    mark = V_MARK.match(a)
    if mark is None:
        return NO_V_MARK
    role = ROLE_WORD.search(a)
    if role is None or role.start() <= mark.end():
        return NO_ROLE_WORD
    block = a[mark.end() : role.start()].strip(" ,;")
    if not block or _ROLE_ANYWHERE.search(block) or _V_ANYWHERE.search(block):
        return INSIDE
    if sum(1 for m in CAPTION_MARKS if m.search(page1)) < MIN_MARKS:
        return NO_CAPTION
    return Block(block=block, role=role.group(0).strip(" .,"), quote=a)


def pleading_kind(name: str) -> str | None:
    """Which pleading a file's name says it is ("complaint", "dismissal", "answer", "cross_complaint"), or
    None for any other file."""
    for kind, pattern in PLEADING_KINDS:
        if pattern.search(name):
            return kind
    if COMPLAINT.search(name) and not _NOT_THE_COMPLAINT.search(name):
        return "complaint"
    return None


def amendment(name: str) -> int:
    """The amendment a complaint's file name states (0: the original)."""
    return next((rank for pattern, rank in _AMENDED if pattern.search(name)), 0)


def operative(complaints: list[dict[str, str]]) -> dict[str, str] | None:
    """The operative complaint: the one file whose name states the highest amendment. None when there is no
    complaint, or two files share the highest rank (code does not choose between them)."""
    if not complaints:
        return None
    top = max(amendment(c["name"]) for c in complaints)
    at_top = [c for c in complaints if amendment(c["name"]) == top]
    return at_top[0] if len(at_top) == 1 else None


__all__ = [
    "Block",
    "CAPTION_MARKS",
    "REFUSALS",
    "admit",
    "amendment",
    "operative",
    "pleading_kind",
]
