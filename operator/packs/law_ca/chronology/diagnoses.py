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
   A description holds no digit ("Dx: H12 Hospital 12" is a name, not a code). Only after an explicit ICD label
   does a code without its dot stand whatever the case of its description ("ICD-10: R51 headache"), and with
   its extension run on ("ICD-10: M5412" is M54.12): a Dx or Diagnosis label vouches no more than the capital
   rule, because "Dx: B12 deficiency" and "Dx: T12 compression fracture" are written the same way as a code.
   A spinal level (C1-C7, T1-T12, L1-L5) followed by a word of the spine or body is never a code ("Dx: T12
   Compression Fracture"). Codes are read in either case and written upper-case ("s13.4xxa" is S13.4XXA).
   When a rule is unsure, the token is not taken: a missing Diagnostic Highlights row is safer than a false one.

No ICD-10-CM table is shipped in this repository (the old route's CMS tables are fetched into a seat's vault), so
the code's structure and its diagnosis context are the check; nothing here names a code, a word or a matter.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

_ICD = r"icd(?:[- ]?10)?(?:[- ]?cm)?"
#: A label that says what follows it is a diagnosis.
LABEL = re.compile(rf"(?i)\b(?:dx|diagnos[ie]s|impressions?|assessments?|{_ICD})\b")
#: An explicit diagnosis label: after it a code stands whatever the case of the word that follows.
STRONG = re.compile(rf"(?i)\b(?:dx|diagnos[ie]s|{_ICD})\b")
#: An explicit ICD label: after it a code written without its dot ("M5412") stands too.
ICD_LABEL = re.compile(rf"(?i)\b{_ICD}\b")
#: A token written as ICD-10-CM writes a code, in either case: a letter, two digits, then its extension with a
#: dot, or (group 4) without one. U is not an ICD-10-CM chapter letter.
CODE = re.compile(r"(?i)(?<![A-Za-z0-9.])([A-TV-Z]\d{2})(?:(\.)([0-9A-Z]{1,4})|([0-9A-Z]{1,4}))?(?![A-Za-z0-9])")
#: What may stand before and after a code that has no dot, for it to be set off as a code.
_BEFORE = re.compile(rf"(?:^|[(\[,;:#/]|\bcodes?|\b(?:dx|diagnos[ie]s|impressions?|assessments?|{_ICD}))\s*$", re.I)  # fmt: skip
_AFTER = re.compile(r"^\s*(?:$|[)\],;/]|[-–—]\s|[-–—]$|\.\s*$|\.\s)|^ +[A-Z][a-z]")
_WORD = re.compile(r"^ +[A-Za-z]")
#: A capitalised description, up to the next list separator, bracket or the end: it must hold no digit.
_DESCRIPTION = re.compile(r"^ +([^,;()\[\]]*)")
#: A spinal level a record names as a vertebra, and the words that follow a level and never a code.
_LEVEL = re.compile(r"(?i)^(?:C0?[1-7]|T(?:0?[1-9]|1[0-2])|L0?[1-5])$")
_SPINE = re.compile(
    r"(?i)^ +(?:vertebra\w*|body|bodies|spine|spinal|spinous|disc|disk|level|compression|fracture|"
    r"burst|wedge\w*|endplate|facet|pedicle|lamina|process|segment|transverse)\b"
)
#: The fact-row category the reader files diagnoses and assessments under (facts/reading.py SYNONYMS).
IMPRESSION = "impression"
#: How strongly a label vouches for what follows it: none, a diagnosis label, an explicit Dx/Diagnosis, ICD.
WEAK, STRONG_KIND, ICD_KIND = 1, 2, 3


def kind_of(label: str) -> int:
    """How strongly ``label`` (a heading, or the label before a code) vouches for a code."""
    if ICD_LABEL.search(label or ""):
        return ICD_KIND
    if STRONG.search(label or ""):
        return STRONG_KIND
    return WEAK if LABEL.search(label or "") else 0


def _kind_before(text: str, at: int, default: int) -> int:
    """The strongest vouching of the last label before ``at`` on its line, or ``default``."""
    line = text[text.rfind("\n", 0, at) + 1 : at]
    found = list(LABEL.finditer(line))
    return max(default, kind_of(found[-1].group(0))) if found else default


def _code(text: str, m: re.Match[str], kind: int) -> str | None:
    """The code a match is, upper-cased, or None for a code's shape that is not one where it stands."""
    base, before, after = m.group(1).upper(), text[: m.start()], text[m.end() :]
    if m.group(2):
        return f"{base}.{m.group(3).upper()}"
    if not _BEFORE.search(before):
        return None
    if _LEVEL.match(base) and _SPINE.match(after):
        return None  # a vertebra ("T12 compression fracture"), whatever the label
    ends = _ends(after, kind)
    if m.group(4):  # no dot: only an ICD label vouches for it ("ICD-10: M5412")
        return f"{base}.{m.group(4).upper()}" if kind == ICD_KIND and ends else None
    return base if ends else None


def _ends(after: str, kind: int) -> bool:
    """Whether a code without its dot ends as a code: nothing, a separator or a dash after it, its capitalised
    description holding no digit, or, after an ICD label only, any word."""
    if kind == ICD_KIND and _WORD.match(after):
        return True
    if not _AFTER.match(after):
        return False
    said = _DESCRIPTION.match(after)
    return said is None or not any(ch.isdigit() for ch in said.group(1))


def codes_in(text: str, kind: int = WEAK) -> list[str]:
    """The codes ``text`` states as codes, ``text`` being wholly a diagnosis (rule 2 only), in order, once each.
    ``kind``: how strongly its context vouches (a diagnosis heading's or row's), raised by a label before a code."""
    out: list[str] = []
    for m in CODE.finditer(text or ""):
        code = _code(text, m, _kind_before(text, m.start(), kind))
        if code is not None and code not in out:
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
        out |= set(codes_in(text, kind_of(heading)) if is_heading(heading) else labelled(text))
    return out


__all__ = [
    "CODE",
    "IMPRESSION",
    "LABEL",
    "codes_in",
    "kind_of",
    "from_paragraphs",
    "from_rows",
    "is_heading",
    "labelled",
]
