"""Residual pages listed one line per run instead of written in a window. $0, no model.

A residual page (``cut.Cut.residual``; billing pages aside) is listed only
when ALL of these hold, else it stays in its window:

* it is one of the firm's non-record page classes (``signals.nonrecord``), or
  a line among its first TITLE_LINES inked lines is a title of a closed kind
  (``KINDS``: a consent, an authorization or release, a financial or
  insurance form, an education leaflet or after-visit summary, a fax cover,
  a blank page, a privacy notice);
* it states no clinical value, no drug and no negated finding (the items
  ``visit_check`` holds an entry to, ``visit_check_rules.items_of``);
* it is typed text, not a transcription of handwriting (``update/handwritten``),
  with at least MIN_WORDS words.

A run of pages of one kind in one file is one line, written by code:
"<kind> (FILE: <file>, p. <a>-<b>)".
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from ..update import handwritten as H
from . import signals as S

if TYPE_CHECKING:
    from .cut import Cut

#: The kinds a page title names, in the order they are tried.
KINDS: dict[str, str] = {
    "Privacy notice": r"notice of privacy practices|privacy notice|privacy practices",
    "Consent form": r"consent",
    "Authorization or release": r"authori[sz]ation|hipaa|release of (?:medical )?(?:information|records)",
    "Financial or insurance form": r"financial (?:policy|responsibility|agreement)|insurance (?:information|card|"
    r"verification|form)|assignment of benefits|payment (?:policy|agreement)",
    "Patient education": r"patient education|education(?:al)? (?:material|handout|sheet)|after[- ]visit summary|"
    r"patient instructions|care instructions",
    "Fax cover": r"fax cover|facsimile|fax transmittal|cover sheet|transmittal",
    "Blank page": r"intentionally left blank|blank page",
}
_KIND_RX = {k: re.compile(rf"(?i)(?<![a-z])(?:{w})(?![a-z])") for k, w in KINDS.items()}
#: A title is among the page's first TITLE_LINES inked lines and is short.
TITLE_LINES, TITLE_MAX = 5, 80
MIN_WORDS = 40
NONRECORD = "Non-record page"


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


def kind_of(text: str, cfg: Any) -> str | None:
    """The page's listing kind, or None (it stays in its window)."""
    words = re.findall(r"[A-Za-z0-9']+", text or "")
    if len(words) < MIN_WORDS or H.is_handwritten(text):
        return None
    if _clinical(text):
        return None
    if S.nonrecord(text, cfg):
        return _firm_kind(text, cfg)
    top = [t.strip() for t in (text or "").splitlines() if t.strip()][:TITLE_LINES]
    for kind, rx in _KIND_RX.items():
        if any(len(t) <= TITLE_MAX and rx.search(t) for t in top):
            return kind
    return None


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
