"""A billing page: a claim form, or an itemized statement or ledger with no care written on it. $0.

A copy of the old route's ``jobs.medchron.update.billing_page``, except in what counts as care
(``clinical``). An ambulance report or a therapy daily note prints its charges below the care, so care on a
page outweighs its charges; but a statement, a pharmacy bill or a lien letter prints one line that looks
like care ("Plan: Blue Shield PPO", "Medications:", "Patient was seen and treated"), so a bare plan,
diagnosis, medication or allergy header is no sign of care, and a weak sign (a lien letter's "seen and
treated", a ledger's "Follow-up appointment") does not outweigh a bill's layout. One strong sign (a care
heading, SOAP headings, a pain score or other labelled value, a sentence of what was done) keeps a page as
care whatever charges it prints. A billing page is never a visit: the cut leaves it residual
(``signals.residual_page``) and takes a dated one back out of the visits (``nonvisits``).
"""

from __future__ import annotations

import re

_CLAIM_FORM = re.compile(r"(?i)\b(?:cms[- ]?1500|hcfa[- ]?1500|ub[- ]?04|cms[- ]?1450|health insurance claim form)\b")
_LEDGER_WORDS = re.compile(
    r"(?i)\b(?:charges?|payments?|balance|adjustments?|amount due|ledger|itemized|statement|"
    r"insurance paid|patient responsibility|write[- ]?off|total due)\b"
)
_AMOUNT = re.compile(r"\$?\b\d{1,3}(?:,\d{3})*\.\d{2}\b")
#: A heading of a note's own: each line carrying one is one sign of care. Never a bare "Plan:",
#: "Diagnosis:", "Medications:" or "Allergies:", which a statement, a claim or a pharmacy bill prints too,
#: nor a bare "Treatment:" or "Procedures:", which a statement prints as a column.
_HEADING = re.compile(
    r"(?i)^\s*(?:assessment(?:\s+and\s+plan)?|subjective|objective|(?:physical\s+)?exam(?:ination)?|"
    r"chief\s+complaint|cc|hpi|history\s+of\s+present\s+illness|impressions?|review\s+of\s+systems|ros|"
    r"progress\s+note|treatment\s+notes?|plan\s+of\s+care|findings|reason\s+for\s+(?:visit|referral)|"
    r"vital\s+signs|vitals|narrative|treatments?\s+(?:provided|performed|given|rendered)|interventions?|"
    r"procedures?\s+(?:performed|provided|done)|patient\s+response|response\s+to\s+(?:treatment|therapy)|"
    r"goals?|(?:past\s+)?medical\s+history)\s*(?:[:\-]|$)"
)
#: A SOAP note's one-letter headings: two or more different ones on the page are one sign of care.
_SOAP = re.compile(r"(?i)^\s*([soap])\s*[:\-]")
#: A sentence of care that says what was found or done in the visit: a strong sign, like a heading.
_SENTENCE = re.compile(
    r"(?i)\b(?:tolerated\s+(?:the\s+)?(?:treatment|session|therapy|procedure|well)|patient\s+tolerated|"
    r"transported\s+to|complain(?:s|ing|ed)?\s+of|presents?\s+with|presented\s+with|"
    r"on\s+(?:physical\s+)?exam(?:ination)?|tenderness|range\s+of\s+motion|seen\s+(?:today|in\s+clinic)|"
    r"on\s+(?:scene|arrival)|alert\s+and\s+oriented)\b"
)
#: Words that sound like care but are also how a bill, a lien letter or a ledger speaks ("Patient was seen
#: and treated", "the patient reports", "Follow-up appointment 06/10/2024"): a weak sign, which needs a
#: second sign on a page laid out as a bill.
_WEAK = re.compile(
    r"(?i)\b(?:(?:patient|pt)\s+(?:reports?|denies|states|was\s+(?:seen|found|treated|evaluated|assessed))|"
    r"follow[- ]?up\s*(?::|in\b|visit|appointment)|return\s+(?:to\s+(?:clinic|the\s+office)\s+)?in\s+\d+|rtc)\b"
)


def care_signs(text: str) -> tuple[int, bool]:
    """(strong, weak): the page's signs of care, read on its lines that print no amount (a priced line is a
    bill's line, whatever service it names). Strong: each line with a note's own heading, a SOAP note's
    headings, a labelled clinical value (``kinds.LABELLED``: a blood pressure, a pain score), a sentence of
    what was found or done (``_SENTENCE``). Weak: words a bill or a lien letter also uses (``_WEAK``). A
    drug name is no sign: a pharmacy statement itemizes drugs by name."""
    from packs.law_ca.chronology.cut import kinds as K  # kinds reads signals, which reads this module

    lines = [ln for ln in (text or "").splitlines() if not _AMOUNT.search(ln)]
    heads = sum(1 for ln in lines if _HEADING.search(ln))
    soap = len({m.group(1).lower() for ln in lines if (m := _SOAP.match(ln))}) >= 2
    t = "\n".join(lines)
    strong = heads + soap + bool(K.LABELLED.search(t)) + bool(_SENTENCE.search(t))
    return strong, bool(_WEAK.search(t))


def bill_layout(text: str) -> bool:
    """The page is laid out as a bill: a claim form, two ledger words, two amounts, or a title of a
    non-clinical kind (a statement, a lien notice: ``kinds.title_kind``)."""
    from packs.law_ca.chronology.cut import kinds as K

    t = text or ""
    if _CLAIM_FORM.search(t) or len({w.lower() for w in _LEDGER_WORDS.findall(t)}) >= 2:
        return True
    titled = K.title_kind(t, ())
    return len(_AMOUNT.findall(t)) >= 2 or (titled is not None and not titled[1])


def clinical(text: str) -> bool:
    """The page holds care (``care_signs``): one strong sign, whatever its layout; a weak sign only on a page
    not laid out as a bill (``bill_layout``)."""
    strong, weak = care_signs(text)
    return strong >= 1 or (weak and not bill_layout(text))


def is_billing(text: str) -> bool:
    """A claim form, or an itemized statement or ledger page, with no care on it (``clinical``, a record's)."""
    t = text or ""
    if clinical(t):
        return False
    if _CLAIM_FORM.search(t):
        return True
    words = {w.lower() for w in _LEDGER_WORDS.findall(t)}
    return len(words) >= 2 and len(_AMOUNT.findall(t)) >= 3
