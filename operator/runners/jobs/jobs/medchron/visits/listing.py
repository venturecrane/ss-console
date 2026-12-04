"""Residual pages listed one line per run instead of written in a window. $0, no model.

A residual page (``cut.Cut.residual``; billing pages aside) is listed only
when ALL of these hold, else it stays in its window:

* it is typed text, not a transcription of handwriting (``update/handwritten``),
  and carries no note heading or sentence of care (``CARE``: "Assessment:",
  "presents with", "tenderness"), whatever its title says;
* it is one of the firm's non-record page classes (``signals.nonrecord``), or
  a line among its first TITLE_LINES inked lines is a title of a closed kind
  (``KINDS``), or it is an untitled page of fewer than BLANK_WORDS words that
  names no care at all (a blank page);
* a NON-CLINICAL kind (a court or legal filing, a lien, a custodian's
  certification, a person search, a property record, a records index, an
  insurance or financial statement or form, an authorization, a fax cover, a
  privacy notice) names no drug and no LABELLED clinical value: a negation in
  boilerplate or a bare number never keeps it, and it lists at any length;
* a CLINICAL kind (a consent, an intake form, a medication list, a leaflet)
  has at least MIN_WORDS words, no drug, and none of the items ``visit_check``
  holds an entry to (``visit_check_rules.items_of``), a sentence of
  instructions aside ("Do not drive after ...").

A run of pages of one kind in one file is one line, written by code:
"<kind> (FILE: <file>, p. <a>-<b>)".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..update import handwritten as H
from . import regions as RG, signals as S

if TYPE_CHECKING:
    from .cut import Cut

#: The kinds a page title names, in the order they are tried: (kind, title
#: words, clinical). A CLINICAL kind (a leaflet, a consent, an intake form, a
#: medication list) can carry care: it lists only with MIN_WORDS words and none
#: of the items ``visit_check`` holds an entry to. Any other kind lists unless
#: it names a drug or a labelled clinical value (``LABELLED``).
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
#: A title is among the page's first TITLE_LINES inked lines and is short.
TITLE_LINES, TITLE_MAX = 5, 80
#: A clinical kind lists only with this many words; an untitled page of fewer
#: than BLANK_WORDS words and no care in it lists as a blank page.
MIN_WORDS, BLANK_WORDS = 40, 15
NONRECORD = "Non-record page"
BLANK = "Blank page"
#: A clinical value with its label (the only values that keep a non-clinical
#: page in its window; a bare number, a page count, a fax stamp, an account
#: number never do).
LABELLED = re.compile(
    r"(?i)\b(?:bp|blood pressure)\b\D{0,12}?\d{2,3}\s*/\s*\d{2,3}"
    r"|\b(?:pulse|heart rate|temp(?:erature)?|spo2|o2 sat\w*|glucose|a1c|hgb|hemoglobin|wbc|platelets?|creatinine|"
    r"inr|sodium|potassium)\b[^\d\n]{0,15}?\d"
    r"|\bpain\b[^\d\n]{0,20}?\d{1,2}\s*/\s*10\b|\b\d{1,2}\s*/\s*10\s+pain\b"
)
#: A note's own headings or a sentence of care: such a page is a record of
#: care whatever its title says ("LEDGER" over a progress note), and never lists.
CARE = re.compile(
    r"(?im)^\s*(?:chief complaint|cc|hpi|history of present illness|subjective|objective|assessment(?: and plan)?|"
    r"impressions?|diagnos[ie]s|physical exam(?:ination)?|exam|review of systems|ros|vital signs|vitals|"
    r"plan(?: of care)?|reason for visit)\s*:|\b(?:presents? with|presented with|complains? of|on (?:physical )?"
    r"exam(?:ination)?|tenderness|range of motion|seen (?:today|in clinic))\b"
)
_WORDS = re.compile(r"[A-Za-z0-9']+")


@dataclass
class Listed:
    kind: str
    file_id: str
    file: str
    pages: list[int]

    @property
    def line(self) -> str:
        a, b = self.pages[0], self.pages[-1]
        return f"{self.kind} (FILE: {self.file}, p. {a}{f'-{b}' if b != a else ''})"

    def words(self) -> int:
        return len(self.line.split())


def title_kind(text: str, cfg: Any) -> tuple[str, bool] | None:
    """(kind, clinical) by the firm's non-record classes or a title in the top lines, or None."""
    if S.nonrecord(text, cfg):
        return _firm_kind(text, cfg), False
    # A fax header ("... KP RELEASE OF INFORMATION P. 002/365") is no title: furniture out first.
    top = [t.strip() for t in S.clean(text).splitlines() if t.strip()][:TITLE_LINES]
    for kind, rx, clin in _KIND_RX:
        if any(len(t) <= TITLE_MAX and rx.search(t) for t in top):
            return kind, clin
    return None


def kind_of(text: str, cfg: Any) -> str | None:
    """The page's listing kind, or None (it stays in its window)."""
    if H.is_handwritten(text) or CARE.search(text or ""):
        return None
    n = len(_WORDS.findall(text or ""))
    got = title_kind(text, cfg)
    if got is None:
        return (
            BLANK if n < BLANK_WORDS and not _blocks(text) and not _clinical(text) and not RG.mentions(text) else None
        )
    kind, clinical = got
    if clinical:  # the full item test, and a drug anywhere (visit_check skips a medication list's own lines)
        return kind if n >= MIN_WORDS and not _clinical(text) and not _blocks(text) else None
    return None if _blocks(text) else kind


def _blocks(text: str) -> bool:
    """A drug name or a labelled clinical value: what keeps a non-clinical page in its window."""
    from ...stages.visit_check_rules import _drugs

    t = S.clean(text)
    low = t.lower()
    return bool(LABELLED.search(t)) or any(re.search(rf"(?<![a-z]){re.escape(d)}(?![a-z])", low) for d in _drugs())


#: A sentence that tells the patient what to do ("Do not drive after ...") is
#: an instruction, not a finding: its negation is no negated finding.
INSTRUCTION = re.compile(r"(?i)^\W*(?:please\s+)?(?:do not|don'?t|never|avoid|you should(?: not)?|call|return|seek)\b")


def _clinical(text: str) -> bool:
    """The page states a clinical value, a drug or a negated finding (instructions
    and page furniture aside: a fax header's "P. 007/069" is no blood pressure)."""
    from ...stages.visit_check_rules import items_of, sentences

    return bool(items_of("\n".join(s for s in sentences(S.clean(text)) if not INSTRUCTION.match(s))))


def _firm_kind(text: str, cfg: Any) -> str:
    for c in (cfg.get("nonrecord", "page_classes") if cfg is not None else None) or []:
        if any(re.search(str(p), text or "") for p in c.get("patterns") or []):
            name = str(c.get("name") or "").strip()
            return f"{NONRECORD} ({name.lower()})" if name else NONRECORD
    return NONRECORD


def listing(c: Cut, cfg: Any) -> list[Listed]:
    """The listed runs of every file's residual pages (billing pages never), in file and page order."""
    out: list[Listed] = []
    for fc in c.files:
        text: dict[int, list[str]] = {}
        for p, _, t in fc.residual:
            text.setdefault(p, []).append(t)
        for p in sorted(text):
            if fc.residual_pages.get(p) == "billing":
                continue
            kind = kind_of("\n".join(text[p]), cfg)
            if kind is None:
                continue
            last = out[-1] if out else None
            if last and last.file_id == str(fc.file["id"]) and last.kind == kind and last.pages[-1] == p - 1:
                last.pages.append(p)
            else:
                out.append(Listed(kind, str(fc.file["id"]), fc.name, [p]))
    return out


def listed_pages(rows: list[Listed]) -> set[tuple[str, int]]:
    return {(r.file_id, p) for r in rows for p in r.pages}
