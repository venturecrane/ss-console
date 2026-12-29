"""A page that is not care: its kind, by its title or its content. $0, no model.

A copy of the part of the old route's listing rules (``tasks.medchron.visits.listing`` and
``tasks.medchron.visits.page_kinds``) that decides whether a dated page is a visit at all
(``nonvisits.page_class``), unchanged in what it decides. The old listing also named kinds that never
change that decision (a consent, an intake form, a lab accession list, an EEG figure page, a blank page,
an untitled page without care); here they are no non-visit kind, exactly as they were none there.

* ``CARE``: a note's own headings or a sentence of care. Such a page is care whatever its title says.
* ``blocks``: a drug name or a labelled clinical value keeps a non-clinical page with its visit.
* ``title_kind``: the firm's non-record classes, or a title of a closed kind (``KINDS``) among the page's
  first TITLE_LINES inked lines; a page naming diagnoses with page numbers is an index of diagnoses.
* ``signature``: a claim form (its form name, or both its patient-signature and insured-ID boxes), or
  insurer or Medicare correspondence (a secondary-payer, conditional-payment, coordination-of-benefits or
  subrogation notice, or a claim number beside an adjuster or a policy number, never a letter naming a
  diagnosis or medical necessity). Past the claim form, a page with the words of a reading or an affirmed
  region or sequela is care.
* ``itemization``: amounts beside procedure codes, or two amounts with two ICD-10 codes or a
  date-of-service column.
"""

from __future__ import annotations

import re
from typing import Any

from packs.law_ca.chronology.cut import regions as RG, signals as S
from packs.law_ca.chronology.cut.drugs import DRUGS

#: The kinds a page title names, in the order they are tried: (kind, title words, clinical).
KINDS: tuple[tuple[str, str, bool], ...] = (
    ("Privacy notice", r"notice of privacy practices|privacy notice|privacy practices", False),
    (
        "Records custodian certification",
        r"custodian of records|records custodian|affidavit of (?:records|custodian)|"
        r"certifi(?:cation|cate) of (?:records|custodian|authenticity)|business records (?:affidavit|declaration)|"
        r"records? cover sheet|declaration of custodian",
        False,
    ),
    (
        "Court or legal filing",
        r"^\W*(?:verified |first amended |second amended |amended )?complaint(?: for [a-z ,]+)?\W*$|"
        r"summons|motion (?:to|for|in limine)|notice of (?:motion|hearing|deposition|taking deposition|appearance|"
        r"related case|ruling|entry of|records deposition)|subpoena|proof of service|^\W*declaration of|"
        r"deposition (?:of|subpoena|transcript|notice)|superior court|district court|court of appeal",
        False,
    ),
    ("Lien or payoff notice", r"lien|payoff|pay-off|reduction request", False),
    (
        "Person search or DMV report",
        r"person search|people search|background (?:report|check)|comprehensive report|"
        r"\bdmv\b|department of motor vehicles|driver'?s? (?:license )?(?:record|history|abstract)|motor vehicle record",
        False,
    ),
    (
        "Property or public record",
        r"property (?:record|report|detail|profile)|assessor|parcel|grant deed|warranty deed|"
        r"public records? (?:search|report)|county recorder",
        False,
    ),
    ("Records index", r"records index|index of records|table of contents|document index|bates index", False),
    (
        "Insurance or financial statement",
        r"explanation of benefits|\beob\b|financial statement|patient statement|"
        r"statement of account|account (?:ledger|statement|history)|ledger|itemized statement|billing statement|"
        r"remittance",
        False,
    ),
    (
        "Financial or insurance form",
        r"financial (?:policy|responsibility|agreement)|insurance (?:information|card|"
        r"verification|form)|assignment of benefits|payment (?:policy|agreement)",
        False,
    ),
    ("Authorization or release", r"authori[sz]ation|hipaa|release of (?:medical )?(?:information|records)", False),
    ("Fax cover", r"fax cover|facsimile|fax transmittal|cover sheet|transmittal", False),
    ("Blank page", r"intentionally left blank|blank page", False),
    ("Consent form", r"consent", True),
    (
        "Intake form",
        r"patient intake|intake form|new patient (?:questionnaire|form|information|registration)|"
        r"registration form|health history (?:form|questionnaire)",
        True,
    ),
    ("Medication list", r"medication list|current medications|medication reconciliation", True),
    (
        "Patient education",
        r"patient education|education(?:al)? (?:material|handout|sheet)|after[- ]visit summary|"
        r"patient instructions|care instructions",
        True,
    ),
)
_KIND_RX = [(k, re.compile(rf"(?i)(?<![a-z])(?:{w})(?![a-z])"), clin) for k, w, clin in KINDS]
TITLE_LINES, TITLE_MAX = 5, 80
NONRECORD = "Non-record page"
STATEMENT = "Insurance or financial statement"
INDEX_OF_DIAGNOSES = "Index of diagnoses"
CLAIM_FORM, INSURER = "Insurance claim form", "Insurer or Medicare correspondence"
#: A clinical value with its label (a bare number, a page count, a fax stamp never is one).
LABELLED = re.compile(
    r"(?i)\b(?:bp|blood pressure)\b\D{0,12}?\d{2,3}\s*/\s*\d{2,3}"
    r"|\b(?:pulse|heart rate|temp(?:erature)?|spo2|o2 sat\w*|glucose|a1c|hgb|hemoglobin|wbc|platelets?|creatinine|"
    r"inr|sodium|potassium)\b[^\d\n]{0,15}?\d"
    r"|\bpain\b[^\d\n]{0,20}?\d{1,2}\s*/\s*10\b|\b\d{1,2}\s*/\s*10\s+pain\b"
)
#: A note's own headings or a sentence of care: such a page is a record of care whatever its title says.
CARE = re.compile(
    r"(?im)^\s*(?:chief complaint|cc|hpi|history of present illness|subjective|objective|assessment(?: and plan)?|"
    r"impressions?|findings|diagnos[ie]s|physical exam(?:ination)?|exam|review of systems|ros|vital signs|vitals|"
    r"plan(?: of care)?|reason for (?:visit|referral)|referral reason)\s*(?::|$)"
    r"|\b(?:presents? with|presented with|complains? of|on (?:physical )?"
    r"exam(?:ination)?|tenderness|range of motion|seen (?:today|in clinic))\b"
    # A follow-up interval is a line of care ("Follow up in 2 weeks", "RTC 6 weeks").
    r"|\bfollow[- ]?up\s*(?::|in\b|visit|appointment)|\breturn (?:to (?:clinic|the office) )?in \d+\s*"
    r"(?:days?|weeks?|months?|wks?)\b|\brtc\b"
)
_DX_ENTRY = re.compile(
    r"(?i)(?:\b[A-TV-Z]\d{2}(?:\.[0-9A-Z]{1,4})?\b|\b(?:diagnos[ie]s|dx)\b).*?(?:\bp(?:age|g)?s?\.?\s*\d{1,4}\b|"
    r"\.{3,}\s*\d{1,4}\s*$|\s\d{1,4}\s*$)"
)
DX_INDEX_LINES = 3
#: A transcription of handwriting opens with this mark: it is never listed by its kind.
HANDWRITTEN = "[handwritten]"


def _rx(words: str) -> re.Pattern[str]:
    return re.compile(rf"(?i)(?<![a-z0-9])(?:{words})(?![a-z0-9])")


SIGNATURE_LINES = 10
_CLAIM_TITLE = _rx(r"health insurance claim form|cms[- ]?1500|hcfa(?:[- ]?1500)?|ub[- ]?0?4")
_CLAIM_BOXES = (_rx(r"patient'?s or authorized person'?s signature"), _rx(r"insured'?s i\.?d\.?(?: number)?"))
_INSURER = _rx(r"medicare secondary payer|conditional payments?|coordination of benefits|subrogation")
_CLAIM_NO = _rx(r"claim (?:number|no\.?|#)")
_CLAIM_WITH = _rx(r"adjuster|policy (?:number|no\.?|#)|policyholder")
_NOT_LETTER = _rx(r"medical(?:ly)? necess\w*|diagnos\w*")
_EEG = _rx(r"montage|sensitivity|[µu]v(?:/mm)?|mm/s(?:ec)?|channels?|electrodes?|lff|hff|notch|fp[12]|eeg|ekg|"
           r"telemetry|epoch|amplitude|hz")  # fmt: skip
#: A 10-20 system electrode or a pair of them ("Fp1-F3", "C3", "Cz").
_ELECTRODES = re.compile(r"(?i)\b(?:fp|f|c|p|o|t|a)[1-9z](?:\s*-\s*(?:fp|f|c|p|o|t|a)[1-9z])?\b")
#: The words of a reading, an exam or a plan: a page carrying one is care, whatever it lacks.
READING = _rx(
    r"impressions?|interpretation|findings|assessment|diagnos\w*|plan|history|exam\w*|medical(?:ly)? necess\w*|"
    r"opinions?|causation|apportion\w*|impairment|maximum medical improvement|mmi"
)
_AMOUNT = re.compile(r"\$?\b\d{1,3}(?:,\d{3})*\.\d{2}\b")
_CPT = re.compile(r"(?<![\d.$,])\d{5}(?:-[A-Z0-9]{2})?(?![\d.,])")
_ICD10 = re.compile(r"\b[A-TV-Z]\d{2}\.[0-9A-Z]{1,4}\b")
_DOS = _rx(r"date of service|dates of service|dos|service date")


def blocks(text: str) -> bool:
    """A drug name or a labelled clinical value: what keeps a non-clinical page with its visit."""
    t = S.clean(text)
    low = t.lower()
    return bool(LABELLED.search(t)) or any(re.search(rf"(?<![a-z]){re.escape(d)}(?![a-z])", low) for d in DRUGS)


def _firm_kind(text: str, classes: Any) -> str:
    for c in classes or []:
        if any(re.search(str(p), text or "") for p in c.get("patterns") or []):
            name = str(c.get("name") or "").strip()
            return f"{NONRECORD} ({name.lower()})" if name else NONRECORD
    return NONRECORD


def title_kind(text: str, classes: Any) -> tuple[str, bool] | None:
    """(kind, clinical) by the firm's non-record classes or a title in the top lines, or None."""
    if S.nonrecord(text, classes):
        return _firm_kind(text, classes), False
    # A fax header ("... RELEASE OF INFORMATION P. 002/365") is no title: furniture out first.
    top = [t.strip() for t in S.clean(text).splitlines() if t.strip()][:TITLE_LINES]
    for kind, rx, clin in _KIND_RX:
        if any(len(t) <= TITLE_MAX and rx.search(t) for t in top):
            return kind, clin
    return None


def dx_index(text: str) -> bool:
    """The page names diagnoses with the pages they are on (a diagnosis index)."""
    return sum(1 for t in (text or "").splitlines() if _DX_ENTRY.search(t)) >= DX_INDEX_LINES


def signature(text: str) -> str | None:
    """CLAIM_FORM or INSURER by the page's content (the module's rules), else None."""
    top = "\n".join([t for t in (text or "").splitlines() if t.strip()][:SIGNATURE_LINES])
    whole = S.clean(text)
    if _CLAIM_TITLE.search(top) or all(rx.search(whole) for rx in _CLAIM_BOXES):
        return CLAIM_FORM
    # An EEG page's electrode pairs ("C3-P3", "T3-T5") are no spinal levels.
    body = _ELECTRODES.sub(" ", whole) if len({m.group(0).lower() for m in _EEG.finditer(whole)}) >= 2 else whole
    if READING.search(whole) or RG.region_hits(body) or RG.sequela_hits(body):
        return None
    insurer = _INSURER.search(whole) or (_CLAIM_NO.search(whole) and _CLAIM_WITH.search(whole))
    return INSURER if insurer and not _NOT_LETTER.search(whole) else None


def kind_of(text: str, classes: Any, titled: bool = True, signed: bool = True) -> str | None:
    """The page's non-visit kind, or None. `titled` and `signed` are the switches of the title and
    content rules (``switches``): off, that rule names no kind."""
    if (text or "").lstrip().lower().startswith(HANDWRITTEN) or CARE.search(text or ""):
        return None
    got = title_kind(text, classes) if titled else None
    if got is None:
        sig = signature(text) if signed else None
        return None if sig is None or blocks(text) else sig
    kind, clinical = got
    if clinical or blocks(text):
        return None
    return INDEX_OF_DIAGNOSES if dx_index(text) else kind


def itemization(text: str) -> bool:
    """Itemized medical services: two lines with an amount beside a procedure code, or two amounts with two
    ICD-10 codes or a date-of-service column."""
    lines = (text or "").splitlines()
    priced = [x for x in lines if _AMOUNT.search(x)]
    if len(priced) < 2:
        return False
    if sum(1 for x in priced if _CPT.search(_AMOUNT.sub(" ", x))) >= 2:
        return True
    return len(_ICD10.findall(text or "")) >= 2 or bool(_DOS.search(text or ""))
