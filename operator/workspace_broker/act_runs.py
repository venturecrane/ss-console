"""How an act taken for running (``PendingRuleStore.consume`` with a claim) ends, in the pending table."""

from __future__ import annotations

from typing import Any

from core.knowledge_base.pending_rule_store import PendingRuleStore


def settle(pending: PendingRuleStore, proposal_id: str, run_id: str, result: str) -> bool:
    """Record how the claimed run ended, once. True iff THIS call did. ``not_done`` opens the act again, to
    expire when it would have; ``done`` and ``unknown`` never do."""
    change = "act_state=?"
    values: tuple[Any, ...] = (result,)
    if result == "not_done":
        change, values = "consumed_at=NULL, consumed_run_id=NULL, act_state=NULL, act_claim=NULL", ()
    conn = pending._connect()
    try:
        cursor = conn.execute(
            f"UPDATE pending_rules SET {change} "  # noqa: S608 - one of the two constants above
            "WHERE proposal_id=? AND consumed_run_id=? AND act_state='running'",
            (*values, proposal_id, run_id),
        )
        conn.commit()
        return bool(cursor.rowcount)
    finally:
        conn.close()
