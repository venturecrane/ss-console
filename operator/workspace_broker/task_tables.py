"""The task tables' stored names, settled once at boot before the broker starts.

Every task table was named for a job (``medchron_jobs``). The Product Definition says task, so a later release uses
``medchron_tasks``. Each release renames the tables to the names IT uses, in whichever direction that is: a release
that carries this list can therefore undo the rename by booting. Today's code still uses the old names (``IN_USE``).

One transaction: drop the list's views, rename the tables and the indexes named for them, then make a read-only view under each other name, so a program
outside the image can read either. Views are never written through: an update on one reports no rows changed, which
is how the broker checks a claim. A view has no ``rowid`` of its own, so each selects it by name.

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
IN_USE = 0


def _kind(conn: sqlite3.Connection, name: str) -> str | None:
    row = conn.execute(
        "SELECT type FROM sqlite_master WHERE name = ? AND type IN ('table', 'view')", (name,)
    ).fetchone()
    return row[0] if row else None


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def _settle_table(conn: sqlite3.Connection, want: str, other: str, in_use: int) -> bool:
    """The table under ``want``, renamed from ``other`` when it is there. True when anything was renamed."""
    renamed = False
    if _kind(conn, other) == "table":
        if _kind(conn, want) == "table":
            empty = [t for t in (other, want) if conn.execute(f'SELECT 1 FROM "{t}" LIMIT 1').fetchone() is None]  # noqa: S608 - table names come only from TABLES above
            if not empty:
                raise RuntimeError(f"{want} and {other} both hold rows; neither is dropped")
            conn.execute(f'DROP TABLE "{empty[0]}"')
        if _kind(conn, other) == "table":
            conn.execute(f'ALTER TABLE "{other}" RENAME TO "{want}"')
            renamed = True
    if _kind(conn, want) == "table" and COLUMN[1 - in_use] in _columns(conn, want):
        conn.execute(f'ALTER TABLE "{want}" RENAME COLUMN {COLUMN[1 - in_use]} TO {COLUMN[in_use]}')
        renamed = True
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


def settle(conn: sqlite3.Connection, in_use: int = IN_USE) -> list[str]:
    """Every table under the names ``in_use`` picks, all or none. The tables renamed, for the boot log."""
    conn.isolation_level = None
    conn.execute("BEGIN IMMEDIATE")
    try:
        for pair in TABLES.items():
            for name in pair:
                if _kind(conn, name) == "view":
                    conn.execute(f'DROP VIEW "{name}"')
        renamed = []
        for pair in TABLES.items():
            want, other = pair[in_use], pair[1 - in_use]
            if _settle_table(conn, want, other, in_use):
                renamed.append(want)
            _settle_indexes(conn, want, other)
        for pair in TABLES.items():
            if _kind(conn, pair[in_use]) == "table":
                _view(conn, pair[in_use], pair[1 - in_use], in_use)
        conn.execute("COMMIT")
    except BaseException:
        conn.execute("ROLLBACK")
        raise
    return renamed


def main(argv: list[str]) -> int:
    conn = sqlite3.connect(argv[0], timeout=30)
    try:
        renamed = settle(conn)
    finally:
        conn.close()
    print(f"task tables: {', '.join(renamed) or 'none'} renamed")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
