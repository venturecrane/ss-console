"""The ICD codes a chronology's Diagnostic Highlights gives a row: only codes the records state AS diagnoses.

WHY (2026-12-16). The compose step took every token of an ICD code's shape (a letter and two digits) from every
fact row and entry, so "B12 deficiency", "T12 compression", "q12h" and the like came back as codes B12, T12, Q12,
and the writer was made to give each a Diagnostic Highlights row: a real 363-page chronology carried 92 such rows.
A vitamin, a vertebra or a dosing interval has a code's shape; what makes a code a diagnosis is where it is
printed.

THE RULE. A token is a diagnosis code when both hold:

1. It is printed as a diagnosis: in a fact row the reader filed as an impression (its diagnosis and assessment
   category), in an entry paragraph under a diagnosis heading, or after a diagnosis label on its own line
   (Dx, Diagnosis, Diagnoses, Impression, Assessment, ICD, ICD-10, ICD-10-CM).
2. It is written as ICD-10-CM writes a code (a letter other than U, two digits, then a dot and one to four
   letters or digits): a code with its dot stands; a three-character category without one stands only when it is
   set off as a code (after the label, an opening bracket or a list separator, and followed by nothing, a
   bracket, a list separator, a dash, or its description: "Dx: I10 Essential hypertension"), never when a
   lower-case word runs on from it ("B12 deficiency", "T12 compression"): a description starts with a capital.

No ICD-10-CM table is shipped in this repository (the old route's CMS tables are fetched into a seat's vault), so
the code's structure and its diagnosis context are the check; nothing here names a code, a word or a matter.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

#: A label that says what follows it is a diagnosis.
LABEL = re.compile(r"(?i)\b(?:dx|diagnos[ie]s|impressions?|assessments?|icd(?:[- ]?10)?(?:[- ]?cm)?)\b")
#: A token written as ICD-10-CM writes a code: letter (not U), two digits, then a dot and 1-4 more.
CODE = re.compile(r"(?<![A-Za-z0-9.])([A-TV-Z]\d{2})(\.[0-9A-Z]{1,4})?(?![A-Za-z0-9])")
#: What may stand before and after a code that has no dot, for it to be set off as a code.
_BEFORE = re.compile(r"(?:^|[(\[,;:#/]|\bcodes?|\b(?:dx|diagnos[ie]s|impressions?|assessments?|icd(?:[- ]?10)?(?:[- ]?cm)?))\s*$", re.I)  # fmt: skip
_AFTER = re.compile(r"^\s*(?:$|[)\],;/]|[-–—]\s|[-–—]$|\.\s*$|\.\s)|^ +[A-Z][a-z]")
#: The fact-row category the reader files diagnoses and assessments under (facts/reading.py SYNONYMS).
IMPRESSION = "impression"


def codes_in(text: str) -> list[str]:
    """The codes ``text`` states as codes, ``text`` being wholly a diagnosis (rule 2 only), in order, once each."""
    out: list[str] = []
    for m in CODE.finditer(text or ""):
        code = m.group(0)
        if m.group(2) is None and not (_BEFORE.search(text[: m.start()]) and _AFTER.match(text[m.end() :])):
            continue
        if code not in out:
            out.append(code)
    return out


def labelled(text: str) -> list[str]:
    """The codes stated after a diagnosis label, each line read from its label on."""
    out: list[str] = []
    for line in (text or "").splitlines():
        found = LABEL.search(line)
        if found is not None:
            out += [c for c in codes_in(line[found.start() :]) if c not in out]
    return out


def is_heading(heading: str) -> bool:
    """Whether an entry heading names diagnoses (Assessment, Impression, Diagnosis...)."""
    return LABEL.search(heading or "") is not None


def from_rows(rows: dict[str, list[dict[str, Any]]]) -> set[str]:
    """The codes the visits' fact rows state as diagnoses: an impression row's words, any row's label."""
    out: set[str] = set()
    for visit_rows in rows.values():
        for r in visit_rows:
            words = " ".join(str(r.get(k) or "") for k in ("fact", "value"))
            out |= set(codes_in(words) if r.get("cat") == IMPRESSION else labelled(words))
    return out


def from_paragraphs(paragraphs: Iterable[tuple[str, str]]) -> set[str]:
    """The codes the entries state as diagnoses: a paragraph under a diagnosis heading, or after a label."""
    out: set[str] = set()
    for heading, text in paragraphs:
        out |= set(codes_in(text) if is_heading(heading) else labelled(text))
    return out


__all__ = ["CODE", "IMPRESSION", "LABEL", "codes_in", "from_paragraphs", "from_rows", "is_heading", "labelled"]
