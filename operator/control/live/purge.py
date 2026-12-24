"""Take a closed request, or every closed request on a matter, out of the control's stores on the seat; or prove it
gone. Run as root on the seat, in its Hermes Python:

    PYTHONPATH=/opt/smd-control python -m control.live.purge --matter <id>              what would go
    PYTHONPATH=/opt/smd-control python -m control.live.purge --matter <id> --confirm
    PYTHONPATH=/opt/smd-control python -m control.live.purge --request <id> --probe     exits 1 while anything remains

A request takes with it the corrections of it. One still open is refused: its work would go on without its record.
Exits: 0 done or gone, 1 something remains, 2 refused, 3 no store at that place (never a count of nothing).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sqlite3
import sys
from pathlib import Path

from control import live
from control.coordinator import schema
from control.live.reasoner import MODEL_KEY

#: The control's own tables, each with its statements; ``requests`` last, which the others point at.
_DELETES = {
    "request_conversations": ("DELETE FROM request_conversations WHERE request_id = ?",),
    "request_emails": ("DELETE FROM request_emails WHERE request_id = ?",),
    "request_corrections": (
        "DELETE FROM request_corrections WHERE request_id = ?",
        "DELETE FROM request_corrections WHERE corrects = ?",
    ),
    "request_events": ("DELETE FROM request_events WHERE request_id = ?",),
    "request_waits": ("DELETE FROM request_waits WHERE request_id = ?",),
    "request_results": ("DELETE FROM request_results WHERE request_id = ?",),
    "request_filings": ("DELETE FROM request_filings WHERE request_id = ?",),
    "request_acts": ("DELETE FROM request_acts WHERE request_id = ?",),
    "request_replies": ("DELETE FROM request_replies WHERE request_id = ?",),
    "request_related": ("DELETE FROM request_related WHERE ? IN (request_id, other_id)",),
    "requests": (
        "UPDATE requests SET follows = NULL WHERE follows = ? AND origin <> 'correction'",
        "DELETE FROM requests WHERE id = ?",
    ),
}
#: The broker's, by table: how many, and take them out.
_BROKER = {
    "control_replies": (
        "SELECT count(*) FROM control_replies WHERE request_id = ?",
        "DELETE FROM control_replies WHERE request_id = ?",
    ),
    "bound_replies": (
        "SELECT count(*) FROM bound_replies WHERE binding_key = ?",
        "DELETE FROM bound_replies WHERE binding_key = ?",
    ),
    "control_emails": (
        "SELECT count(*) FROM control_emails WHERE graph_id = ?",
        "DELETE FROM control_emails WHERE graph_id = ?",
    ),
}
_ON_MATTER = (
    "SELECT r.id FROM requests r LEFT JOIN request_results s ON s.request_id = r.id "
    "WHERE r.matter_id = ?1 OR json_extract(s.manifest_json, '$.matter_id') = ?1 "
    "OR EXISTS (SELECT 1 FROM json_each(s.manifest_json, '$.items') i WHERE json_extract(i.value, '$.matter_id') = ?1)"
)
_WITH_THOSE_THAT_FOLLOW = (
    "WITH RECURSIVE all_of(id) AS (SELECT id FROM requests WHERE id = ? UNION "
    "SELECT r.id FROM requests r JOIN all_of a ON r.follows = a.id AND r.origin = 'correction') SELECT id FROM all_of"
)


def named(conn: sqlite3.Connection, matter: str, request: str) -> list[str]:
    first = [request] if request else [r["id"] for r in conn.execute(_ON_MATTER, (matter,))]
    return list(dict.fromkeys(r["id"] for one in first for r in conn.execute(_WITH_THOSE_THAT_FOLLOW, (one,))))


def _emails(conn: sqlite3.Connection, ids: list[str]) -> list[sqlite3.Row]:
    sql = "SELECT graph_id, ask_id FROM request_emails WHERE request_id = ?"
    return [row for i in ids for row in conn.execute(sql, (i,))]


def _folders(home: Path, ids: list[str], emails: list[sqlite3.Row]) -> list[Path]:
    asked = [hashlib.sha256(f"{e['ask_id']}\0{MODEL_KEY}".encode()).hexdigest() for e in emails if e["ask_id"]]
    return [p for p in (*(live.spool(home) / i for i in ids), *(live.asks(home) / a for a in asked)) if p.exists()]


def _delete(conn: sqlite3.Connection, ids: list[str]) -> None:
    conn.execute("PRAGMA foreign_keys=OFF")  # a later request that followed one of these keeps its own record
    conn.execute("PRAGMA secure_delete=ON")
    with schema.tx(conn):
        for i in ids:
            for statements in _DELETES.values():
                for sql in statements:
                    conn.execute(sql, (i,))


def _broker_rows(audit: Path, ids: list[str], emails: list[str], remove: bool) -> int:
    """The broker's: which emails were listed, and which replies went. Ids and times, no text."""
    if not audit.is_file():
        return 0
    asked = [("control_replies", i) for i in ids]
    asked += [("bound_replies", f"control:{i}") for i in ids]
    asked += [("control_emails", g) for g in emails]
    conn = sqlite3.connect(audit, timeout=5.0)
    try:
        there = {n for (n,) in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
        found = 0
        with conn:
            for table, value in asked:
                if table not in there:
                    continue
                count, delete = _BROKER[table]
                found += conn.execute(count, (value,)).fetchone()[0]
                if remove:
                    conn.execute(delete, (value,))
        return found
    finally:
        conn.close()


def main(argv: list[str] | None = None) -> int:
    live.join_broker()
    from workspace_broker import seat_layout

    ap = argparse.ArgumentParser(prog="control.live.purge", description=(__doc__ or "").split("\n")[0])
    what = ap.add_mutually_exclusive_group(required=True)
    what.add_argument("--matter", default="")
    what.add_argument("--request", default="")
    how = ap.add_mutually_exclusive_group()
    how.add_argument("--confirm", action="store_true", help="remove it; without this, only say what is there")
    how.add_argument("--probe", action="store_true", help="exit 1 while anything remains")
    ap.add_argument("--home", type=Path, default=live.home())
    ap.add_argument("--audit-db", type=Path, default=Path(seat_layout.AUDIT_DB))
    a = ap.parse_args(argv)
    if not live.store(a.home).is_file():
        print(f"NO STORE at {live.store(a.home)}", file=sys.stderr)
        return 3
    conn = schema.connect(live.store(a.home))
    try:
        ids = named(conn, a.matter, a.request)
        emails = _emails(conn, ids)
        graph_ids = [e["graph_id"] for e in emails]
        # A request already off the record may have left the broker's rows and its files behind it.
        also = ids or ([a.request] if a.request else [])
        folders = _folders(a.home, also, emails)
        rows = _broker_rows(a.audit_db, also, graph_ids, False)
        held = [
            i for i in ids if conn.execute("SELECT 1 FROM requests WHERE id = ? AND state <> 'closed'", (i,)).fetchone()
        ]
        print(json.dumps({"requests": ids, "open": held, "folders": len(folders), "broker_rows": rows}))
        if not a.confirm:
            return int(bool(ids or folders or rows)) if a.probe else 0
        if held:
            print("REFUSED: still open", file=sys.stderr)
            return 2
        # The record goes last: until then it is what finds the rest again.
        for folder in folders:
            shutil.rmtree(folder)
        _broker_rows(a.audit_db, also, graph_ids, True)
        _delete(conn, ids)
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    sys.exit(main())


__all__ = ["main", "named"]
