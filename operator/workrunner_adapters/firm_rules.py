"""The firm's recorded rules for one document kind, as ONE plain numbered rules.txt for the agents.

Two stores on the seat hold them (under /var/lib/smd-config/specs):

- ``classes/work_product/wording.json``: wording rules,
  ``{"rules": [{"rule_id", "text", "wording", "doc_kinds", "attorney"?, "reader"?}]}``
  (runners/jobs/jobs/wording_rules_store.py);
- ``classes/work_product/layout.json``: layout rules,
  ``{"rules": [{"rule_id", "doc_classes", "compiled": [{"text", ...}], "prose": [{"text", ...}]}]}``,
  ``doc_classes`` empty meaning every kind (runners/jobs/jobs/drafting/layout_store.py,
  shared/layout_rules.py ``compile_rule``).

A rule goes in when its recorded reach covers this kind, or it is firm-wide. A
rule scoped to one attorney or one reader is left out: the job cannot say whose
name the document goes under, so a scoped rule must not leak into it (the
wording store's own ``applicable`` makes the same call). Each line is the
rule's number, its type and the rule's own text; the check agent cites the
number in a ``rule_broken`` finding.
"""

from __future__ import annotations

import json
from typing import Any

NONE_RECORDED = "The firm has recorded no rules for this kind of document."


def _rules(raw: bytes) -> list[dict[str, Any]]:
    try:
        doc = json.loads(raw.decode("utf-8")) if raw.strip() else {}
    except (UnicodeDecodeError, ValueError):
        return []
    rules = doc.get("rules") if isinstance(doc, dict) else None
    return [r for r in rules or [] if isinstance(r, dict)]


def _wording(rule: dict[str, Any], kind: str) -> str | None:
    if kind not in (rule.get("doc_kinds") or ()) or rule.get("attorney") or rule.get("reader"):
        return None
    text = rule.get("text")
    return " ".join(str(text).split()) if isinstance(text, str) and text.strip() else None


def _layout(rule: dict[str, Any], kind: str) -> str | None:
    classes = rule.get("doc_classes")
    if not isinstance(classes, list) or (classes and kind not in classes):
        return None
    clauses = [
        c.get("text") for c in [*(rule.get("compiled") or []), *(rule.get("prose") or [])] if isinstance(c, dict)
    ]
    text = " ".join(" ".join(str(t).split()) for t in clauses if isinstance(t, str) and t.strip())
    return text or None


def compose(kind: str, wording_json: bytes, layout_json: bytes) -> tuple[str, int]:
    """(rules.txt, how many rules) for documents of ``kind``."""
    lines: list[str] = []
    for typ, raw, said in (("wording", wording_json, _wording), ("layout", layout_json, _layout)):
        for rule in _rules(raw):
            text = said(rule, kind)
            if text:
                lines.append(f"{len(lines) + 1}. [{typ}] {text}")
    if not lines:
        return NONE_RECORDED + "\n", 0
    head = "The firm's recorded rules for this document. Follow every one; cite a rule by its number.\n\n"
    return head + "\n".join(lines) + "\n", len(lines)
