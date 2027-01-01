"""The task tables' stored names, settled once at boot before the broker starts.

Every task table was named with the old word (``medchron_jobs``). The Product Definition says task, so a later release
uses ``medchron_tasks``. Each release renames the tables to the names IT uses, in whichever direction that is: a release
that carries this list can therefore undo the rename by booting. ``IN_USE`` says which.

One transaction: drop the list's views, rename the tables and the indexes named for them, then make a read-only view under each other name, so a program
outside the image can read either. Views are never written through: an update on one reports no rows changed, which
is how the broker checks a claim. A view has no ``rowid`` of its own, so each selects it by name.

A second list, ``LATER_TABLES`` and ``LATER_COLUMNS``, holds the names renamed one release later (``LATER_IN_USE``
says which this one uses): a table of another name, and columns of tables that keep theirs, so no view could cover
them. No view is made for any of these: each program that reads one asks for it by either name.

The rows of every table on either list are counted before and after, inside the transaction. A difference undoes it
all and stops the boot; the counts go in the boot's own report.

``entrypoint.sh`` runs it as the broker's own user and stops the boot when it fails. Never run it on a respawn.
"""

from __future__ import annotations

import sqlite3
import sys

#: old name -> new name.
TABLES = {
    "medchron_jobs": "medchron_tasks",
    "medchron_job_units": "medchron_task_units",
    "medchron_job_work": "medchron_task_work",
    "demand_jobs": "demand_tasks",
    "drafting_jobs": "drafting_tasks",
    "litigation_jobs": "litigation_tasks",
    "negotiation_jobs": "negotiation_tasks",
    "library_setup_jobs": "library_setup_tasks",
    "note_jobs": "note_tasks",
    "records_jobs": "records_tasks",
}
#: On these tables only: anywhere else no view could cover the column's other name.
COLUMN = ("job_id", "task_id")
#: Which of the two names this release's code uses: 0 the old, 1 the new.
IN_USE = 1

#: old name -> new name, the second list.
LATER_TABLES = {"handover_deliveries": "handed_deliveries"}
#: The same for columns of tables that keep their names, so no view can cover them.
LATER_COLUMNS = {
    "demand_spend": {"job_id": "task_id"},
    "drafting_spend": {"job_id": "task_id"},
    "litigation_spend": {"job_id": "task_id"},
    "negotiation_spend": {"job_id": "task_id"},
    "negotiation_notices": {"job_id": "task_id"},
    "medchron_page_credits": {"job_id": "task_id"},
    "medchron_redo_handled": {"job_id": "task_id", "for_job": "for_task"},
    "drafting_waiting": {"after_job_id": "after_task_id"},
}
#: Which name of the second list this release's code uses.
LATER_IN_USE = 1


def _kind(conn: sqlite3.Connection, name: str) -> str | None:
    row = conn.execute(
        "SELECT type FROM sqlite_master WHERE name = ? AND type IN ('table', 'view')", (name,)
    ).fetchone()
    return row[0] if row else None


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def rows(conn: sqlite3.Connection) -> dict[str, int]:
    """How many rows each table of either list holds, under the name this release uses, for the tables that are there."""
    named = [*((pair, IN_USE) for pair in TABLES.items()), *((pair, LATER_IN_USE) for pair in LATER_TABLES.items())]
    named += [((table, table), 0) for table in LATER_COLUMNS]
    out = {}
    for pair, in_use in named:
        there = [name for name in set(pair) if _kind(conn, name) == "table"]
        if there:
            out[pair[in_use]] = sum(conn.execute(f'SELECT count(*) FROM "{name}"').fetchone()[0] for name in there)  # noqa: S608 - table names come only from the lists above
    return out


def _rename_table(conn: sqlite3.Connection, want: str, other: str) -> bool:
    """The table under ``want``, renamed from ``other`` when it is there. True when it was renamed."""
    if _kind(conn, other) != "table":
        return False
    if _kind(conn, want) == "table":
        empty = [t for t in (other, want) if conn.execute(f'SELECT 1 FROM "{t}" LIMIT 1').fetchone() is None]  # noqa: S608 - table names come only from the lists above
        if not empty:
            raise RuntimeError(f"{want} and {other} both hold rows; neither is dropped")
        conn.execute(f'DROP TABLE "{empty[0]}"')
        if empty[0] == other:
            return False
    conn.execute(f'ALTER TABLE "{other}" RENAME TO "{want}"')
    return True


def _rename_column(conn: sqlite3.Connection, table: str, want: str, other: str) -> bool:
    columns = _columns(conn, table) if _kind(conn, table) == "table" else []
    if other not in columns:
        return False
    if want in columns:
        raise RuntimeError(f"{table} has both {want} and {other}; neither is dropped")
    conn.execute(f'ALTER TABLE "{table}" RENAME COLUMN {other} TO {want}')
    return True


def _settle_later(conn: sqlite3.Connection, in_use: int) -> list[str]:
    """The second list under the names ``in_use`` picks; what was renamed."""
    renamed = [pair[in_use] for pair in LATER_TABLES.items() if _rename_table(conn, pair[in_use], pair[1 - in_use])]
    for table, columns in LATER_COLUMNS.items():
        done = [_rename_column(conn, table, pair[in_use], pair[1 - in_use]) for pair in columns.items()]
        renamed += [table] if any(done) else []
    return renamed


def _settle_indexes(conn: sqlite3.Connection, want: str, other: str) -> None:
    """An index keeps its name when its table is renamed, and the ledger would then make a second one beside it."""
    found = conn.execute(
        "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL", (want,)
    ).fetchall()
    for name, sql in found:
        if other in name:
            conn.execute(f'DROP INDEX "{name}"')
            conn.execute(sql.replace(name, name.replace(other, want), 1))


def _view(conn: sqlite3.Connection, want: str, other: str, in_use: int) -> None:
    columns = [f'"{c}" AS {COLUMN[1 - in_use]}' if c == COLUMN[in_use] else f'"{c}"' for c in _columns(conn, want)]
    conn.execute(f'CREATE VIEW "{other}" AS SELECT {", ".join(["rowid AS rowid", *columns])} FROM "{want}"')  # noqa: S608 - table names come only from TABLES above


def settle(conn: sqlite3.Connection, in_use: int = IN_USE, later: int = LATER_IN_USE) -> list[str]:
    """Every table under the names ``in_use`` picks, and the second list under ``later``'s, all or none. The tables renamed, for the boot log."""
    conn.isolation_level = None
    conn.execute("BEGIN IMMEDIATE")
    try:
        before = rows(conn)
        for pair in (TABLES | LATER_TABLES).items():
            for name in pair:
                if _kind(conn, name) == "view":
                    conn.execute(f'DROP VIEW "{name}"')
        renamed = []
        for pair in TABLES.items():
            want, other = pair[in_use], pair[1 - in_use]
            moved = _rename_table(conn, want, other)
            if _rename_column(conn, want, COLUMN[in_use], COLUMN[1 - in_use]) or moved:
                renamed.append(want)
            _settle_indexes(conn, want, other)
        renamed += _settle_later(conn, later)
        for pair in TABLES.items():
            if _kind(conn, pair[in_use]) == "table":
                _view(conn, pair[in_use], pair[1 - in_use], in_use)
        if (after := rows(conn)) != before:
            raise RuntimeError(f"the rows changed: {before} before, {after} after")
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return renamed


def main(argv: list[str]) -> int:
    conn = sqlite3.connect(argv[0], timeout=30)
    try:
        renamed, held = settle(conn), rows(conn)
    finally:
        conn.close()
    counts = ", ".join(f"{name} {n}" for name, n in held.items())
    print(f"task tables: {', '.join(renamed) or 'none'} renamed; rows before and after, the same: {counts or 'none'}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
