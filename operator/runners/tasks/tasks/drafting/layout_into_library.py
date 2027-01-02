"""A firm's layout rule and its accepted library Word file (design 2026-11-06, piece 5).

:func:`would_apply` names each rule value the order of precedence
(``layout_precedence``) gives to a rule that the accepted file does not carry
yet. Two things the root daemon does after a task: :func:`alert_unplaced` pages
SMD with :data:`UNPLACED` for every rule the ledger could not place against a
firm's edit (the rule stood), and :func:`hand_over` hands a written version to
the root writer. No model call."""

from __future__ import annotations

import json
from typing import Any

from operator_connector_sdk.library.caller import RECORD_NAME

from . import layout_precedence as LP


#: What the task leaves for the root daemon when it wrote a rule version.
RULE_JSON = "library-rule.json"
RULE_DOCX = "library-rule.docx"
#: The proof code: a rule the ledger could not place against a firm's edit, or
#: a rule version the root writer did not accept. SMD only; the firm is told nothing.
UNPLACED = "layout_rule_unplaced"


def would_apply(prec: LP.Precedence) -> list[dict[str, Any]]:
    """Each rule value the order gives to a rule and the file does not carry yet."""
    return [
        {"rule_id": w["rule_id"], "key": key, "value": w["value"]}
        for key, w in sorted(prec.winners.items())
        if w.get("winner") == LP.FIRM_RULE and w.get("in_file") is False
    ]


# ---- the daemon's half ---------------------------------------------------------------------
def _record(d: Any, task_id: str) -> dict[str, Any]:
    try:
        doc = json.loads((d.task_dir(task_id) / "data" / RECORD_NAME).read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    return doc if isinstance(doc, dict) else {}


def alert_unplaced(d: Any, task_id: str) -> None:
    """After the child: each rule the ledger could not place, by rule and key, ids only."""
    from ..proof import watch

    block = _record(d, task_id).get(LP.RECORD_KEY)
    unplaced = (block or {}).get("unplaced") if isinstance(block, dict) else None
    ids = [f"{u.get('rule_id')}:{u.get('key')}" for u in unplaced or () if isinstance(u, dict)]
    if ids and not watch.in_proof_run(d):
        watch.alert(d, task_id, UNPLACED, "the rule stood: " + ",".join(ids)[:280])


def hand_over(d: Any, task_id: str) -> str:
    """After the child: a written rule version, handed to the root writer."""
    from ..library_edit import handoff

    return handoff.hand_over(d, task_id, names=(RULE_JSON, RULE_DOCX), code=UNPLACED, what="the layout rules' version")


__all__ = ["RULE_DOCX", "RULE_JSON", "UNPLACED", "alert_unplaced", "hand_over", "would_apply"]
