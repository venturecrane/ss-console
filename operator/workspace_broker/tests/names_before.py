"""The task tables' names before 2026-12-30, and a database put into today's from them, for tests alone.

Every seat's database took today's names on the image before this one. The ledgers' goldens were recorded under the
names before, and an aged database is made in them, so a test moves it as that image's boot did."""

from __future__ import annotations

import sqlite3

#: old name -> today's.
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
LATER_TABLES = {"handover_deliveries": "handed_deliveries"}
#: The columns of any of these tables that had another name.
COLUMNS = {"job_id": "task_id", "for_job": "for_task", "after_job_id": "after_task_id"}


def _names(conn: sqlite3.Connection, kind: str) -> list[str]:
    return [name for (name,) in conn.execute("SELECT name FROM sqlite_master WHERE type = ?", (kind,)).fetchall()]


def _columns(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f'PRAGMA table_info("{table}")')]


def settle(conn: sqlite3.Connection) -> None:
    """Every table, column and index of ``conn`` under today's names."""
    for was, now in (TABLES | LATER_TABLES).items():
        if was not in _names(conn, "table"):
            continue
        conn.execute(f'ALTER TABLE "{was}" RENAME TO "{now}"')
        indexes = "SELECT name, sql FROM sqlite_master WHERE type = 'index' AND tbl_name = ? AND sql IS NOT NULL"
        for name, sql in conn.execute(indexes, (now,)).fetchall():
            if was in name:
                conn.execute(f'DROP INDEX "{name}"')
                conn.execute(sql.replace(name, name.replace(was, now), 1))
    for table in _names(conn, "table"):
        for column in COLUMNS.keys() & set(_columns(conn, table)):
            conn.execute(f'ALTER TABLE "{table}" RENAME COLUMN {column} TO {COLUMNS[column]}')
    conn.commit()


def views(conn: sqlite3.Connection) -> None:
    """The read-only views the image before left beside the tables, each under its table's older name."""
    for was, now in TABLES.items():
        if now in _names(conn, "table"):
            said = ", ".join(f'"{c}" AS job_id' if c == "task_id" else f'"{c}"' for c in _columns(conn, now))
            conn.execute(f'CREATE VIEW "{was}" AS SELECT rowid AS rowid, {said} FROM "{now}"')  # noqa: S608 - names from the list above
    conn.commit()
