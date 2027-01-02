"""Which kind of record each file of a matter is, by its name and folder.

In code, never a model:

* **Categories.** Every corpus file gets ONE category from the closed list
  ``CATEGORIES``: billing when its file name says so (a bill filed in a
  provider's folder is still a bill), else by its deepest folder name, then its file name, then the
  folders above, against the firm's patterns (``drafting-firm.yaml`` section
  ``response_scope``, checked by ``validate`` from ``firm.py``); a firm that
  authors none uses ``DEFAULT_PATTERNS``, the one generic list. Within one
  name, ``PRECEDENCE`` decides. Then the extension (``EXT_CATEGORY``: a
  ``.msg`` is correspondence), then a folder named for a Medicals-tab provider
  (medical records); nothing matched is ``other``.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Mapping, Sequence

KEY = "response_scope"
CATEGORIES: tuple[str, ...] = (
    "medical_records",
    "billing",
    "incident_report",
    "employment_wage",
    "insurance",
    "pleadings",
    "prior_discovery",
    "correspondence",
    "photographs",
    "other",
)
OTHER = "other"
#: Which category wins when one folder or name matches several. ``other``
#: first: a firm's own cost folders (ACCOUNTING, INVOICES) are never billing.
PRECEDENCE = (
    OTHER,
    "billing",
    "prior_discovery",
    "pleadings",
    "incident_report",
    "employment_wage",
    "insurance",
    "medical_records",
    "correspondence",
    "photographs",
)
#: The one generic list, for a seat whose firm authored no patterns. MEASURED
#: (2026-11-20, three real matters): with these, 2 to 19% of files and 3 to 9%
#: of the text were left in ``other``.
DEFAULT_PATTERNS: dict[str, tuple[str, ...]] = {
    OTHER: (r"\bACCOUNTING\b", r"\bINVOICES\b"),
    "billing": (r"\bBILL", r"\bLEDGER", r"\bSTATEMENT"),
    "prior_discovery": (r"\bDISCOVERY\b", r"\bDEF\b", r"\bDEPOSITION"),
    "pleadings": (r"\bPLEADING", r"\bSUMMONS\b", r"\bCOMPLAINT\b", r"\bANSWER\b", r"\bSERVICE\b"),
    "incident_report": (r"\bPOLICE\b", r"\bINCIDENT\b", r"\bCHP\b"),
    "employment_wage": (r"\bWAGE", r"\bEMPLOY", r"\bPAYROLL\b"),
    "insurance": (
        r"\b1ST\b",
        r"\b3RD\b",
        r"\bINSURANCE\b",
        r"\bPOLICY\b",
        r"\bLIEN",
        r"\bDHCS\b",
        r"\bCMS\b",
        r"\bMEDICARE\b",
    ),  # fmt: skip
    "medical_records": (r"\bMEDICAL\b", r"\bRECORDS?\b"),
    "correspondence": (r"\bCORRESPONDENCE\b", r"\bE-?MAILS?\b"),
    "photographs": (r"\bPHOTO",),
}
#: Decided by the file's extension when no folder or name pattern matched.
EXT_CATEGORY: dict[str, str] = {
    ".msg": "correspondence",
    ".eml": "correspondence",
    **{e: "photographs" for e in (".jpg", ".jpeg", ".png", ".heic", ".gif", ".tif", ".tiff")},
    **{e: OTHER for e in (".download", ".css", ".html", ".htm", ".js")},  # saved web-page assets
}
#: The category each file was given, as a task's scope step wrote it (``exhibit_plan.run`` reads it).
SCOPE = "scope.json"


# ---- the firm input ------------------------------------------------------------------
def validate(body: object) -> list[str]:
    """``response_scope``'s closed shape: ``{patterns: {<category>: [regex, ...]},
    exhibits: <the exhibit table>}``, each optional, one at least. The exhibit
    table is ``exhibit_plan``'s (2026-11-23); without it nothing changes."""
    if not isinstance(body, dict) or not body or not set(body) <= {"patterns", "exhibits"}:
        return [f"{KEY}: expected {{patterns: {{<category>: [regex, ...]}}, exhibits: {{...}}}} (one or both)"]
    out: list[str] = []
    if "exhibits" in body:
        from .exhibit_plan import validate as exhibits_valid

        out += exhibits_valid(body["exhibits"], CATEGORIES)
    if "patterns" not in body:
        return out
    return out + _patterns_valid(body["patterns"])


def _patterns_valid(pats: object) -> list[str]:
    if not isinstance(pats, dict) or not pats:
        return [f"{KEY}.patterns: expected a map of one or more of {list(PRECEDENCE)}"]
    out = [f"{KEY}.patterns.{c}: not one of {list(PRECEDENCE)}" for c in pats if c not in PRECEDENCE]
    for c, ps in pats.items():
        if not isinstance(ps, list) or not ps or not all(isinstance(p, str) and p for p in ps):
            out.append(f"{KEY}.patterns.{c}: expected a list of one or more regexes")
            continue
        for p in ps:
            try:
                re.compile(p)
            except re.error as exc:
                out.append(f"{KEY}.patterns.{c}: invalid regex {p!r} ({exc})")
    return out


Patterns = dict[str, list[re.Pattern[str]]]


def patterns(firm_data: dict[str, Any] | None) -> Patterns:
    """The firm's patterns when it authored them, else ``DEFAULT_PATTERNS``."""
    body = (firm_data or {}).get(KEY)
    authored = body is not None and not validate(body) and "patterns" in body
    raw: Mapping[str, Sequence[str]] = body["patterns"] if authored and body is not None else DEFAULT_PATTERNS
    return {c: [re.compile(p, re.I) for p in raw.get(c, ())] for c in PRECEDENCE}


def _match(label: str, pats: Patterns) -> str | None:
    return next((c for c in PRECEDENCE if any(p.search(label) for p in pats.get(c, ()))), None)


def _provider_folder(folders: list[str], providers: Sequence[str]) -> bool:
    names = [p.lower() for p in providers if len(p.strip()) >= 4]
    return any(n in f.lower() or f.lower() in n for f in folders if len(f) >= 4 for n in names)


def categorize(row: dict[str, Any], pats: Patterns, providers: Sequence[str] = ()) -> str:
    """One category for one corpus file: the deepest folder name, the file
    name, the folders above it, the extension, a provider's folder."""
    folders = [s for s in re.split(r"[\\/]+", str(row.get("folder") or "")) if s.strip()]
    name = str(row.get("name") or "")
    if _match(name, pats) == "billing":  # a bill filed in its provider's or a medical folder is still a bill
        return "billing"
    for label in (*folders[-1:], name, *reversed(folders[:-1])):
        got = _match(label, pats)
        if got:
            return got
    ext = str(row.get("ext") or Path(str(row.get("name") or "")).suffix).lower()
    if ext in EXT_CATEGORY:
        return EXT_CATEGORY[ext]
    if row.get("kind") == "email_body":
        return "correspondence"
    return "medical_records" if _provider_folder(folders, providers) else OTHER
