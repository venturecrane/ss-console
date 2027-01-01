"""What never reaches an attorney, checked in code: an unfilled slot, the
system's own vocabulary.

WHY (2026-10-13). A proof run of three propounded sets was held by its own
pre-delivery review with, among its findings, ``{{ATTORNEY}}`` and
``{{NOT IN RECORD}}`` slots standing in the served papers. The prompts already
forbade them. A rule a model is asked to keep is a
hope; these are the checks that make it a rule:

* ``slots``: a delivered DOCUMENT carries no unfilled slot. A ``{{FILL}}``
  survives only when it is completed "at service" by the person serving; a
  served paper (``STRICT_CLASSES``) carries no ``{{NOT IN RECORD}}`` (a
  request resting on what the file lacks is not a request); no marker is
  empty or of an unknown kind; no skeleton placeholder (``<NAME>``), guidance
  comment or system sentinel survives. The format check reports each as a
  content finding: one repair pass, then the task fails (``format_check``).
* ``document_vocabulary``: the system's own words in a document.
* ``grammar``: "any YOUR employee".
"""

from __future__ import annotations

import re

from records_contract import both_names

#: The served papers this module checks (a propounded set): a NOT IN RECORD
#: slot in one is unfilled, not a marker. Responses and briefs are not checked
#: here yet: no proof run has measured these rules against them.
SERVED_PAPERS = ("discovery_set",)
MARKER = re.compile(r"\{\{\s*([^{}:|]*?)\s*(?::\s*([^{}]*))?\}\}")
KINDS = ("ATTORNEY", "NOT IN RECORD", "CLIENT", "FILL")
#: A skeleton's own placeholder (``<NAME>``, ``<number in words>``), never prose.
PLACEHOLDER = re.compile(r"<\s*(?:[A-Z][A-Z ]{2,}|name|county|number in words|number|date)\s*>")
SENTINEL = re.compile(r"(?m)^\W*===\s*[A-Z][A-Z ]+[^=\n]*===\s*$")
GUIDANCE = re.compile(r"(?i)<!--|\bGUIDANCE\s*(?:\(|:)")
#: The system's own words that can never be a served paper's prose (the
#: format check reads documents for these): an RFP asks for "the audit trail",
#: a wage claim says "this job", a product case names "the pipeline".
DOCUMENT_VOCABULARY = re.compile(
    rf"(?i)\b({both_names.phrases('id')}|record digest|drafting system|drafting gate|language model|audit finding|final audit|"
    r"appears in the record as|"
    r"compose stage|repair pass|final pass|=== attorney notes ===)"
)
_QUOTED = re.compile(r"\"[^\"\n]*\"|“[^”\n]*”")


def _at_service(body: str) -> bool:
    return re.search(r"\|\s*at service\s*$", body.strip(), re.I) is not None


def slots(cls: str, text: str) -> list[str]:
    """The unfilled slots a delivered document carries, one line per kind
    (never the slot's own words: a finding can reach SMD's alerts)."""
    out: list[str] = []
    for m in MARKER.finditer(text):
        kind, body = m.group(1).strip().upper(), (m.group(2) or "").strip()
        if kind not in KINDS:
            out.append("slot: a marker of an unknown kind")
        elif kind == "FILL" and not _at_service(body):
            out.append("slot: an unfilled {{FILL}} (only an at-service FILL may stay)")
        elif kind == "NOT IN RECORD" and cls in SERVED_PAPERS:
            out.append("slot: a {{NOT IN RECORD}} marker in a served paper")
        elif kind != "FILL" and not body:
            out.append(f"slot: an empty {kind} marker")
    leftovers = (
        (PLACEHOLDER, "a skeleton placeholder"),
        (SENTINEL, "a system sentinel"),
        (GUIDANCE, "a guidance comment"),
    )
    for rx, what in leftovers:
        m = rx.search(text)
        if m:
            out.append(f"slot: {what}")
    return list(dict.fromkeys(out))


def _unquoted(text: str) -> str:
    return _QUOTED.sub(" ", text)


#: "any YOUR employee": a defined possessive after "any" needs "of" and a plural.
_ANY_YOUR = re.compile(r"\b[Aa]ny\s+(YOUR|PLAINTIFF'S|DEFENDANT'S)\s+([A-Za-z]+)\b")


def grammar(text: str) -> list[str]:
    """Errors a served paper must not carry, found in code: "any YOUR
    employee" (2026-10-14, three requests for production)."""
    out = []
    for m in _ANY_YOUR.finditer(text):
        word = m.group(2)
        if not word.lower().endswith("s"):
            out.append(f'grammar: "{m.group(0)}" should read "any of {m.group(1)} ..." with a plural')
    return list(dict.fromkeys(out))


def document_vocabulary(text: str) -> list[str]:
    return list(dict.fromkeys(m.group(0) for m in DOCUMENT_VOCABULARY.finditer(_unquoted(text))))
