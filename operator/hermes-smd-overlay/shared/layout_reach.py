"""A layout rule covers the kinds the firm said, never every kind (2026-11-06).

THE DEFECT. :func:`shared.layout_rules.compile_rule` reads a rule's document
kinds from its words, and a rule that names none compiles with ``doc_classes ==
[]``, which the drafting lane applies to EVERY kind it lays out
(``drafting/firm_rules.py`` ``for_class``). An attorney who says "double space
the headings" while correcting a brief has then changed his memos and his
discovery too: the widening the wording path had (drafting answer key rows 60
and 131), one compiler over.

THE RULE, the wording path's: an installed rule carries the kinds it was
recorded for (``doc_kinds``, ``shared/wording_rules.py``), and this module
compiles it for exactly those of them the drafting lane lays out. A
rule whose kinds include none of them (a demand letter, a complaint) compiles no
layout clause at all, whatever the switch says: it is kept under its own kinds,
for whoever makes those documents to read, and never reaches another kind. So is
the part of a rule that is for the documents its own words name
(``wording_rules_store.NAMED_IN_RULE``), whose kinds are never read from its words.

EXISTING RULES ARE NOT REWRITTEN. A rule confirmed before its kinds were
recorded compiles exactly as :func:`shared.layout_rules.compile_adjustments`
always compiled it, so every rule installed on a seat keeps the kinds it has.

NOT EVERY RECORD COMPILES (:func:`compiles`). What was learned from past work is
never a setting code applies, and a rule for one matter is in words alone, since
a setting reaches every matter: neither is in ``layout.json`` at all.

A RULE THAT CARRIES ITS PROOF (2026-12-30) compiles from the person's own words,
not from the sentence written about them, and always for its recorded kinds.

THE SWITCH is the seat's ``logic_in_code.wording_rules``, the one the wording
path uses. Off, every other rule compiles as
:func:`shared.layout_rules.compile_adjustments` compiles it, byte for byte.

STDLIB ONLY beyond the overlay's own shared modules.
"""

from __future__ import annotations

import hashlib
from typing import Any

from shared import layout_rules, logic_in_code, wording_rules_store

#: The manifest's record of whether layout.json was compiled with recorded kinds.
MANIFEST_KEY = "layout_reach"

#: Why a clause of a rule that covers no laid-out kind is not compiled.
NO_LAID_OUT_KIND = (
    "the rule covers no document the drafting lane lays out, so its layout is not applied"
)


def switched_on() -> bool:
    return logic_in_code.load_switch(logic_in_code.WORDING_RULES).enforcing


def compiled_as_switch(installed_manifest: dict[str, Any]) -> bool:
    """True iff the installed layout.json was compiled the way the switch now says.

    A manifest written before this existed was compiled as "off", which is what
    every seat's switch says today, so no seat recompiles on this alone.
    """
    return bool(installed_manifest.get(MANIFEST_KEY, False)) == switched_on()


def compiles(adj: Any) -> bool:
    """Whether a record's words may become layout settings at all."""
    return (
        isinstance(adj, dict) and not wording_rules_store.learned(adj) and adj.get("matter") is None
    )


def setting_words(adj: dict[str, Any]) -> str:
    """The words a setting is read from: the person's own when the record keeps them, else its text."""
    return " ".join(adj.get("proof") or ()) or str(adj.get("text") or "")


def every_clause_compiled(adj: dict[str, Any]) -> bool:
    """Whether code applies the whole of a rule that carries its proof, for every document it covers."""
    kinds = adj.get("doc_kinds") or ()
    if not compiles(adj) or not kinds or not set(kinds) <= set(layout_rules.DOC_CLASSES):
        return False
    body = _scoped_rule(adj)
    return bool(body["compiled"]) and not body["prose"]


def _laid_out(kinds: Any) -> list[str]:
    recorded = kinds if isinstance(kinds, (list, tuple)) else ()
    if wording_rules_store.EVERY in recorded:
        return list(layout_rules.DOC_CLASSES)
    return [k for k in layout_rules.DOC_CLASSES if k in recorded]


def _scoped_rule(adj: dict[str, Any]) -> dict[str, Any]:
    """One rule compiled for the kinds it recorded, laid-out kinds only."""
    text, at = setting_words(adj), str(adj.get("at") or "")
    kinds = _laid_out(adj.get("doc_kinds"))
    if kinds:
        return layout_rules.compile_rule(text, at, doc_classes=kinds)
    # Its own kinds, never ``[]``: an empty list is "every kind" to the lane.
    prose = [{"text": wrote, "reason": NO_LAID_OUT_KIND} for wrote, _ in layout_rules.clauses(text)]
    return {"doc_classes": list(adj.get("doc_kinds") or ()), "compiled": [], "prose": prose}


def compile_adjustments(adjustments: Any, reach_on: bool) -> dict[str, Any]:
    """The ``layout.json`` document for one class's adjustments, oldest first.

    A rule that recorded no kinds compiles as
    :func:`shared.layout_rules.compile_adjustments` does it. One that recorded
    its kinds compiles for them and nothing else: always when none of them is
    laid out, its words name some of them or it carries its proof, and otherwise
    only when on.
    """
    rules: list[dict[str, Any]] = []
    for adj in adjustments or ():
        if not compiles(adj):
            continue
        rule_id, text = str(adj.get("id") or ""), str(adj.get("text") or "")
        kinds = adj.get("doc_kinds")
        named = wording_rules_store.NAMED_IN_RULE in (kinds or ())
        if kinds and (reach_on or named or adj.get("proof") or not _laid_out(kinds)):
            body = _scoped_rule(adj)
        else:
            body = layout_rules.compile_rule(text, str(adj.get("at") or ""))
        rules.append(
            {
                "rule_id": rule_id,
                "text_sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                **body,
            }
        )
    return {"schema_version": layout_rules.SCHEMA_VERSION, "rules": rules}


__all__ = [
    "MANIFEST_KEY",
    "NO_LAID_OUT_KIND",
    "compile_adjustments",
    "compiled_as_switch",
    "compiles",
    "every_clause_compiled",
    "setting_words",
    "switched_on",
]
