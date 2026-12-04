"""Non-clinical residual pages known by what they carry, not by a title. $0.

``listing`` lists a residual page by its title (``listing.KINDS``). These
kinds are known by a content signature instead, read in the page's first
SIGNATURE_LINES lines unless said otherwise. Each is non-clinical: a drug or
a labelled clinical value still keeps it in its window (``listing``), and
each kind has its own guard below.

* An insurance claim form: its form name (HEALTH INSURANCE CLAIM FORM,
  CMS-1500, HCFA, UB-04), or anywhere on it both the patient's-signature
  box and the insured's ID box.
* Insurer or Medicare correspondence: a secondary-payer, conditional-payment,
  coordination-of-benefits or subrogation notice, or a claim number beside an
  adjuster or a policy number. Never a letter naming a diagnosis or medical
  necessity.
* A lab accession or specimen list: two of the accession, specimen,
  collected and received headings, and no result (no value, no result,
  reference range, flag or abnormal word).
* An EEG or monitoring figure page: two of its montage words, fewer than
  PROSE_MAX words of prose, and never an impression, interpretation,
  findings, assessment or conclusion.

And last, the general rule (``no_care``): an untitled page of at least
``listing.BLANK_WORDS`` words lists as OTHER when it carries no care at all:
no affirmed body region or sequela word, no line that opens a visit, no
date-of-service or encounter heading, and none of the words of a reading
(``READING``). A negated mention is no care ("no known allergies" on a form).
"""

from __future__ import annotations

import re

from . import affirm as A, regions as RG, signals as S

SIGNATURE_LINES = 10
PROSE_MAX = 60
OTHER = "Other page without care content"
CLAIM_FORM, INSURER, LAB_LIST, EEG_FIGURE = (
    "Insurance claim form",
    "Insurer or Medicare correspondence",
    "Lab accession or specimen list",
    "EEG or monitoring figure page",
)


def _rx(words: str) -> re.Pattern[str]:
    return re.compile(rf"(?i)(?<![a-z0-9])(?:{words})(?![a-z0-9])")


_CLAIM_TITLE = _rx(r"health insurance claim form|cms[- ]?1500|hcfa(?:[- ]?1500)?|ub[- ]?0?4")
_CLAIM_BOXES = (_rx(r"patient'?s or authorized person'?s signature"), _rx(r"insured'?s i\.?d\.?(?: number)?"))
_INSURER = _rx(r"medicare secondary payer|conditional payments?|coordination of benefits|subrogation")
_CLAIM_NO = _rx(r"claim (?:number|no\.?|#)")
_CLAIM_WITH = _rx(r"adjuster|policy (?:number|no\.?|#)|policyholder")
_NOT_LETTER = _rx(r"medical(?:ly)? necess\w*|diagnos\w*")
_LAB_WORDS = ("accession", "specimen", "collected", "received")
_LAB_RESULT = _rx(r"results?|reference (?:range|interval)|ref\.? range|flag|abnormal|normal range|units?")
_EEG = _rx(r"montage|sensitivity|[µu]v(?:/mm)?|mm/s(?:ec)?|channels?|electrodes?|lff|hff|notch|fp[12]|eeg|ekg|"
           r"telemetry|epoch|amplitude|hz")  # fmt: skip
_EEG_NOT = _rx(r"impressions?|interpretation|findings|assessment|conclusions?|summary")
#: The words of a reading, an exam or a plan: a page carrying one is care, whatever it lacks.
READING = _rx(
    r"impressions?|interpretation|findings|assessment|diagnos\w*|plan|history|exam\w*|medical(?:ly)? necess\w*"
)
#: A date-of-service or encounter heading.
ENCOUNTER = _rx(
    r"date of (?:service|visit|encounter|admission)|dos|service date|visit date|admit(?:ted)? date|"
    r"encounter(?: date| no\.?| number| #| id)?"
)
_PROSE_LINE = 6


def _top(text: str) -> str:
    """The first SIGNATURE_LINES inked lines as printed (``signals.clean`` reads a lab's
    "Collected / Received" heading row as a banner and would drop it)."""
    return "\n".join([t for t in (text or "").splitlines() if t.strip()][:SIGNATURE_LINES])


def signature_kind(text: str) -> str | None:
    """The page's kind by its content signature, or None."""
    top, whole = _top(text), S.clean(text)
    if _CLAIM_TITLE.search(top) or all(rx.search(whole) for rx in _CLAIM_BOXES):
        return CLAIM_FORM
    if (_INSURER.search(whole) or (_CLAIM_NO.search(whole) and _CLAIM_WITH.search(whole))) and not _NOT_LETTER.search(
        whole
    ):
        return INSURER
    if sum(1 for w in _LAB_WORDS if re.search(rf"(?i)\b{w}\b", top)) >= 2 and not _has_result(whole):
        return LAB_LIST
    if len({m.group(0).lower() for m in _EEG.finditer(whole)}) >= 2 and _prose(whole) < PROSE_MAX:
        return None if _EEG_NOT.search(whole) else EEG_FIGURE
    return None


def _has_result(text: str) -> bool:
    from ...stages.visit_check_rules import values

    return bool(_LAB_RESULT.search(text)) or bool(values(text))


def _prose(text: str) -> int:
    """Words on lines of at least _PROSE_LINE words: sentences, not a figure's labels."""
    n = 0
    for t in text.splitlines():
        words = re.findall(r"[A-Za-z]{2,}", t)
        if len(words) >= _PROSE_LINE:
            n += len(words)
    return n


def no_care(text: str) -> bool:
    """The page carries no care (the general rule; the caller has already
    refused handwriting, a care heading or sentence, a drug and a labelled value)."""
    t = S.clean(text)
    if READING.search(t) or ENCOUNTER.search(t) or RG.mentions(A.affirmed(t)):
        return False
    lines = [x for x in t.splitlines() if x.strip()]
    return not any(S.opening(x, lines[i - 1] if i else "", top=True) for i, x in enumerate(lines))
