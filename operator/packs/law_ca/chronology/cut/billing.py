"""A billing page: a claim form, or an itemized statement or ledger with no care written on it. $0.

A copy of the old route's ``jobs.medchron.update.billing_page``, except that a page holding care is never
billing (``clinical``): an ambulance report or a therapy daily note prints its charges below the care. A
billing page is never a visit: the cut leaves it residual (``signals.residual_page``) and takes a dated one
back out of the visits (``nonvisits``). When in doubt a page is care.
"""

from __future__ import annotations

import re

_CLAIM_FORM = re.compile(r"(?i)\b(?:cms[- ]?1500|hcfa[- ]?1500|ub[- ]?04|cms[- ]?1450|health insurance claim form)\b")
_LEDGER_WORDS = re.compile(
    r"(?i)\b(?:charges?|payments?|balance|adjustments?|amount due|ledger|itemized|statement|"
    r"insurance paid|patient responsibility|write[- ]?off|total due)\b"
)
_AMOUNT = re.compile(r"\$?\b\d{1,3}(?:,\d{3})*\.\d{2}\b")
_NARRATIVE = re.compile(
    r"(?im)^\s*(?:assessment|plan|subjective|objective|exam(?:ination)?|physical exam(?:ination)?|"
    r"chief complaint|cc|hpi|history of present illness|impression|review of systems|ros|"
    r"progress note|treatment notes?|s|o|a|p)\s*[:\-]|"
    r"\b(?:assessment and plan|chief complaint|history of present illness|review of systems|"
    r"physical examination|plan of care)\b"
)
#: A section of care a note heads with its own words: a narrative, the treatment or procedures given, the
#: patient's response, goals, findings, medical history, medications, vitals. Never a bare "Treatment:" or
#: "Procedures:", which a statement prints as a column.
_CARE_SECTION = re.compile(
    r"(?im)^\s*(?:narrative|treatments?\s+(?:provided|performed|given|rendered)|interventions?|"
    r"procedures?\s+(?:performed|provided|done)|patient\s+response|response\s+to\s+(?:treatment|therapy)|"
    r"goals?|findings|(?:past\s+)?medical\s+history|medications?|allergies|vitals?|vital signs)\s*[:\-]"
)
#: A sentence of care: the patient's state or what was done for the patient.
_CARE_SENTENCE = re.compile(
    r"(?i)\b(?:patient|pt)\s+(?:tolerated|reports?|denies|states|presents?|was\s+(?:seen|found|transported|"
    r"treated|evaluated|assessed))\b|\b(?:tolerated\s+(?:treatment|session|therapy|well)|transported\s+to|"
    r"complain(?:s|ing|ed)?\s+of|on\s+(?:scene|arrival)|alert\s+and\s+oriented)\b"
)


def clinical(text: str) -> bool:
    """The page holds care: a note's own heading or sentence of care (``kinds.CARE``, ``_NARRATIVE``), a
    section of care (``_CARE_SECTION``), a sentence about the patient's care (``_CARE_SENTENCE``), or a
    labelled clinical value (``kinds.LABELLED``: a blood pressure, a pain score), each on a line that prints
    no amount. A drug name alone is not care here: a pharmacy statement itemizes drugs by name."""
    from packs.law_ca.chronology.cut import kinds as K  # kinds reads signals, which reads this module

    # A priced line is a bill's line whatever service it names ("Follow-up visit 99213 $120.00").
    t = "\n".join(ln for ln in (text or "").splitlines() if not _AMOUNT.search(ln))
    found = (_NARRATIVE, _CARE_SECTION, _CARE_SENTENCE, K.CARE, K.LABELLED)
    return any(rx.search(t) for rx in found)


def is_billing(text: str) -> bool:
    """A claim form, or an itemized statement or ledger page, with no care on it (``clinical``)."""
    t = text or ""
    if _NARRATIVE.search(t) or clinical(t):
        return False
    if _CLAIM_FORM.search(t):
        return True
    words = {w.lower() for w in _LEDGER_WORDS.findall(t)}
    return len(words) >= 2 and len(_AMOUNT.findall(t)) >= 3
