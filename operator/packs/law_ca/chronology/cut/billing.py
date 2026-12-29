"""A billing page: a claim form, or an itemized statement or ledger with no clinical narrative. $0.

A copy of the old route's ``tasks.medchron.update.billing_page``. A billing page is never a visit: the cut
leaves it residual (``signals.residual_page``) and takes a dated one back out of the visits
(``nonvisits``). When in doubt a page is care.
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


def is_billing(text: str) -> bool:
    """A claim form, or an itemized statement or ledger page, with no clinical narrative on it."""
    t = text or ""
    if _NARRATIVE.search(t):
        return False
    if _CLAIM_FORM.search(t):
        return True
    words = {w.lower() for w in _LEDGER_WORDS.findall(t)}
    return len(words) >= 2 and len(_AMOUNT.findall(t)) >= 3
