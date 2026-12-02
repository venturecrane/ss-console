"""Which open rule items the store already answers, replayed READ-ONLY on copies (2026-12-02).

    python -m workspace_broker.rule_owed_replay --db <copy of the audit db> --specs <copy of the spec dir>

Run the way ``ops_close`` is run (its docstring names the seat's interpreter),
or with any python3 beside a checkout of this package: standard library only. Opens the database read-only (``mode=ro``) and never
writes either copy. For every open ``rule_stated`` and ``rule_install_failed``
item it prints ids and a verdict, never a rule's words or an email's:

* ``IN-STORE``: a rule recorded from that email (its ``RULE_PROPOSED`` audit
  row names the email) is in the store; ``rule_owed_close`` WOULD close the item
  when that install is observed (the install check, or ``rule_record --probe``).
* ``NOT-IN-STORE``: a rule was recorded from that email and the store does not
  carry it. Stays open.
* ``NO-RULE``: no recorded rule accounts for the item (nothing recorded from
  that email, more items than rules, or a "reply about a rule" item, which
  nothing closes). Stays open.
* ``UNREADABLE``: the store file that would say cannot be trusted.

It runs the same matching the live close runs (one item per installed rule, the
email's oldest first; an item already closed for a rule uses that rule up).

Exit status: 0 printed, 2 a copy could not be read.
"""

from __future__ import annotations

import argparse
import re
import sqlite3
import sys
from pathlib import Path
from typing import Any

from . import rule_owed_close as roc
from . import rule_store_read, smd_owed

IN_STORE = "IN-STORE"
NOT_IN_STORE = "NOT-IN-STORE"
NO_RULE = "NO-RULE"
UNREADABLE = "UNREADABLE"
_NAMED = re.compile(r"^rule ([0-9a-f]{8}) ")


def _verdict(store: rule_store_read.Store, proposal_id: str) -> str:
    state = store.presence(proposal_id)
    return {rule_store_read.PRESENT: IN_STORE, rule_store_read.ABSENT: NOT_IN_STORE}.get(state, UNREADABLE)


def _stated(conn: sqlite3.Connection, store: rule_store_read.Store) -> list[dict[str, Any]]:
    """Every open stated item, matched the way the live close matches."""
    by_ref: dict[str, list[str]] = {}
    for proposal_id, ref in roc.refs_by_proposal(conn).items():
        by_ref.setdefault(roc.norm_ref(ref), []).append(proposal_id)
    used = {
        str(r[0]).split()[1]
        for r in conn.execute(
            "SELECT closed_why FROM smd_owed WHERE kind=? AND closed_why LIKE 'rule % installed'", (smd_owed.KIND_RULE,)
        )
    }
    rows = conn.execute(
        "SELECT id, request_ref, detail FROM smd_owed WHERE kind=? AND closed_at IS NULL ORDER BY created_at, id",
        (smd_owed.KIND_RULE,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for row in rows:
        item = {"id": row["id"], "kind": "stated", "proposal": "-", "verdict": NO_RULE, "would_close": False}
        out.append(item)
        if not str(row["detail"]).startswith(roc.STATED_PREFIX):
            item["kind"] = "reply"
            continue
        free = [p for p in by_ref.get(roc.norm_ref(row["request_ref"]), []) if p not in used]
        free.sort(key=lambda p: _verdict(store, p) != IN_STORE)
        if free:
            used.add(free[0])
            verdict = _verdict(store, free[0])
            item.update(proposal=free[0], verdict=verdict, would_close=verdict == IN_STORE)
    return out


def _install_failed(conn: sqlite3.Connection, store: rule_store_read.Store) -> list[dict[str, Any]]:
    out = []
    for row in conn.execute(
        "SELECT id, detail FROM smd_owed WHERE kind=? AND closed_at IS NULL ORDER BY created_at, id",
        (smd_owed.KIND_INSTALL,),
    ):
        named = _NAMED.match(str(row["detail"]))
        verdict = _verdict(store, named.group(1)) if named else NO_RULE
        out.append(
            {
                "id": row["id"],
                "kind": "install_failed",
                "proposal": named.group(1) if named else "-",
                "verdict": verdict,
                "would_close": verdict == IN_STORE,
            }
        )
    return out


def replay(db: str | Path, specs: str | Path) -> tuple[list[dict[str, Any]], int]:
    """``(items, rules in the store)``. Raises ``sqlite3.Error`` on an unreadable copy."""
    store = rule_store_read.read_store(specs)
    conn = sqlite3.connect(f"{Path(db).resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    try:
        items = _stated(conn, store) + _install_failed(conn, store)
    finally:
        conn.close()
    rules = set().union(*(ids for ids in store.props.values() if ids is not None), store.wording or ())
    return items, len(rules)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m workspace_broker.rule_owed_replay", description=(__doc__ or "").split("\n")[0]
    )
    ap.add_argument("--db", required=True, help="a COPY of the seat's audit database")
    ap.add_argument("--specs", required=True, help="a COPY of the seat's spec store")
    a = ap.parse_args(argv)
    try:
        items, rules = replay(a.db, a.specs)
    except sqlite3.Error as exc:
        print(f"REFUSED: the database copy cannot be read: {exc}", file=sys.stderr)
        return 2
    for it in items:
        close = "would close" if it["would_close"] else "stays open"
        print(f"{it['id']}  {it['kind']:<14} rule {it['proposal']:<8}  {it['verdict']:<12} {close}")
    tally = {v: sum(1 for it in items if it["verdict"] == v) for v in (IN_STORE, NOT_IN_STORE, NO_RULE, UNREADABLE)}
    print(
        f"{len(items)} open items against {rules} rules in the store: "
        + ", ".join(f"{n} {v}" for v, n in tally.items())
        + f"; {sum(it['would_close'] for it in items)} would close"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
