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
  PROSE_MAX words on the WHOLE page as printed, and never a reading word
  (finding, impression, interpretation, abnormal, elevated, reduced, z-score,
  percentile, assessment, conclusion) nor a brain region or band with a
  value ("frontal alpha 12.4", "theta 3.1"): a QEEG report is care.

And last, the general rule (``no_care``): an untitled page of at least
``listing.BLANK_WORDS`` words lists as OTHER when it carries no care at all:
no affirmed body region or sequela word, no line that opens a visit, no
date-of-service or encounter heading, and none of the words of a reading
(``READING``), and no result (``RESULT``: a score, percentile, result,
value or normal range, or RESULT_ROWS lines of numbers with units). A
negated mention is no care ("no known allergies" on a form).

``itemization``: a page of itemized medical services (amounts beside
procedure codes or ICD-10 codes, or a date-of-service column with amounts)
and no care heading is billing; ``listing`` marks it so and never lists it.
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
_EEG_NOT = _rx(
    r"impressions?|interpretations?|findings?|assessment|conclusions?|summary|abnormal\w*|elevat\w*|"
    r"reduc\w*|z[- ]?scores?|percentiles?"
)
#: A brain region or a frequency band with a value near it (a QEEG report's findings).
_EEG_VALUE = re.compile(r"(?i)\b(?:frontal|temporal|parietal|occipital|alpha|beta|theta|delta)\b[^\n\d]{0,30}\d")
_RAW_WORDS = re.compile(r"[A-Za-z0-9']+")
#: A 10-20 system electrode or a pair of them ("Fp1-F3", "C3", "Cz").
_ELECTRODES = re.compile(r"(?i)\b(?:fp|f|c|p|o|t|a)[1-9z](?:\s*-\s*(?:fp|f|c|p|o|t|a)[1-9z])?\b")
#: The words of a reading, an exam or a plan: a page carrying one is care, whatever it lacks.
READING = _rx(
    r"impressions?|interpretation|findings|assessment|diagnos\w*|plan|history|exam\w*|medical(?:ly)? necess\w*|"
    r"opinions?|causation|apportion\w*|impairment|maximum medical improvement|mmi"
)
#: A date-of-service or encounter heading.
ENCOUNTER = _rx(
    r"date of (?:service|visit|encounter|admission)|dos|service date|visit date|admit(?:ted)? date|"
    r"encounter(?: date| no\.?| number| #| id)?"
)
#: A result: a page carrying one is care (a test's scores, a lab's values).
RESULT = _rx(r"scores?|percentiles?|results?|values?|normal range|reference (?:range|interval)")
_UNIT_ROW = re.compile(r"(?i)\d+(?:\.\d+)?\s*(?:%|mg|mcg|ms|hz|[µu]v|mm|cm|kg|lbs?|sec|ml|mmhg|bpm|points?)(?![a-z])")
#: This many lines carrying a number with a unit make a table of results.
RESULT_ROWS = 3
_AMOUNT = re.compile(r"\$?\b\d{1,3}(?:,\d{3})*\.\d{2}\b")
_CPT = re.compile(r"(?<![\d.$,])\d{5}(?:-[A-Z0-9]{2})?(?![\d.,])")
_ICD10 = re.compile(r"\b[A-TV-Z]\d{2}\.[0-9A-Z]{1,4}\b")
_DOS = _rx(r"date of service|dates of service|dos|service date")


def _top(text: str) -> str:
    """The first SIGNATURE_LINES inked lines as printed (``signals.clean`` reads a lab's
    "Collected / Received" heading row as a banner and would drop it)."""
    return "\n".join([t for t in (text or "").splitlines() if t.strip()][:SIGNATURE_LINES])


def signature_kind(text: str) -> str | None:
    """The page's kind by its content signature, or None. Past the claim form
    (whose boxes print "DIAGNOSIS" and codes), a page with reading words
    (``READING``: "FINAL DIAGNOSIS", an opinion's "history") or an affirmed
    region or sequela is care, whatever header it carries (a surgical pathology
    report's accession block, an IME's claim number and adjuster)."""
    top, whole = _top(text), S.clean(text)
    if _CLAIM_TITLE.search(top) or all(rx.search(whole) for rx in _CLAIM_BOXES):
        return CLAIM_FORM
    # An EEG page's electrode pairs ("C3-P3", "T3-T5") are no spinal levels.
    body = _ELECTRODES.sub(" ", whole) if len({m.group(0).lower() for m in _EEG.finditer(whole)}) >= 2 else whole
    if READING.search(whole) or RG.region_hits(body) or RG.sequela_hits(body):
        return None
    if (_INSURER.search(whole) or (_CLAIM_NO.search(whole) and _CLAIM_WITH.search(whole))) and not _NOT_LETTER.search(
        whole
    ):
        return INSURER
    if sum(1 for w in _LAB_WORDS if re.search(rf"(?i)\b{w}\b", top)) >= 2 and not _has_result(whole):
        return LAB_LIST
    if len({m.group(0).lower() for m in _EEG.finditer(whole)}) >= 2:
        figure = len(_RAW_WORDS.findall(text or "")) < PROSE_MAX
        return EEG_FIGURE if figure and not _EEG_NOT.search(whole) and not _EEG_VALUE.search(text or "") else None
    return None


def _has_result(text: str) -> bool:
    from ...stages.visit_check_rules import values

    return bool(_LAB_RESULT.search(text)) or bool(values(text))


def no_care(text: str) -> bool:
    """The page carries no care (the general rule; the caller has already
    refused handwriting, a care heading or sentence, a drug and a labelled value)."""
    t = S.clean(text)
    if READING.search(t) or ENCOUNTER.search(t) or RESULT.search(t) or RG.mentions(A.affirmed(t)):
        return False
    if sum(1 for x in t.splitlines() if _UNIT_ROW.search(x)) >= RESULT_ROWS:
        return False
    lines = [x for x in t.splitlines() if x.strip()]
    return not any(S.opening(x, lines[i - 1] if i else "", top=True) for i, x in enumerate(lines))


def itemization(text: str) -> bool:
    """Itemized medical services: two lines with an amount beside a procedure code,
    or two amounts with two ICD-10 codes or a date-of-service column (the caller
    refuses a page with a care heading or sentence first)."""
    lines = (text or "").splitlines()
    priced = [x for x in lines if _AMOUNT.search(x)]
    if len(priced) < 2:
        return False
    if sum(1 for x in priced if _CPT.search(_AMOUNT.sub(" ", x))) >= 2:
        return True
    return len(_ICD10.findall(text or "")) >= 2 or bool(_DOS.search(text or ""))
