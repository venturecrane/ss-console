"""What one entry of the Record is made of: the one description of the table ``audit_log``.

Every statement that makes, adds to or writes the table is built here, for the Broker that writes it
(``core.recorder.ledger``), for the seat programs that hand it entries (``core.recorder.contract``) and for SMD's own
tools that keep a copy of one (``adapter.audit_log``, ``bin.lib.evidence``).

Each column has the name it is STORED under and what it MEANS in today's words. The stored name never changes: the
chain hashes the stored columns in this order (``core.recorder.chain.CHAIN_COLUMNS``), and past entries are never
rewritten. Where a stored name is an old word, ``means`` is the one to say.

The chain keeps its own list of what it hashes. A column added here must not join it, or every past entry would stop
verifying; ``core/tests/test_recorder_table.py`` holds the two equal for the columns there are.

Standard library only: the Broker loads this, and so do tools with no venv of ours.
"""

from __future__ import annotations

from typing import NamedTuple

TABLE = "audit_log"


class Column(NamedTuple):
    stored: str
    kind: str
    means: str


#: What a writer gives, in the order every statement and every list of values keeps.
ENTRY: tuple[Column, ...] = (
    Column("id", "TEXT PRIMARY KEY", "the entry's own id, a ULID, so entries sort by time"),
    Column("ts", "TEXT NOT NULL", "when, in UTC to the millisecond, ending in Z"),
    Column("action_type", "TEXT NOT NULL", "what was done, a name from the declared list"),
    Column("actor", "TEXT NOT NULL", "who did it: the Operator, SMD, or a person's id"),
    Column("actor_role", "TEXT", "in what capacity they did it"),
    Column("skill_name", "TEXT", "the skill it was done under"),
    Column("matter_ref", "TEXT", "the matter it concerned"),
    Column("input_digest", "TEXT", "SHA-256 of what went in; the content itself is never kept"),
    Column("output_digest", "TEXT", "SHA-256 of what came out"),
    Column("diff_digest", "TEXT", "SHA-256 of what changed"),
    Column("trust_ceiling", "TEXT", "the autonomy level that applied"),
    Column("metadata", "TEXT", "everything else, as JSON with sorted keys"),
)

#: What the Broker adds to each entry, and no writer may give (#1686).
CHAIN: tuple[Column, ...] = (
    Column("prev_hash", "TEXT", "the hash of the entry before this one"),
    Column("row_hash", "TEXT", "the hash of this entry and that one"),
)

COLUMNS: tuple[str, ...] = tuple(c.stored for c in ENTRY)
CHAIN_LINKS: tuple[str, ...] = tuple(c.stored for c in CHAIN)
#: The Broker stamps the id and the time itself, so no writer can backdate an entry.
GIVEN_COLUMNS: tuple[str, ...] = COLUMNS[2:]


def _create(columns: tuple[Column, ...]) -> str:
    return f"CREATE TABLE IF NOT EXISTS {TABLE} (" + ", ".join(f"{c.stored} {c.kind}" for c in columns) + ")"


def _insert(names: tuple[str, ...]) -> str:
    return f"INSERT INTO {TABLE} (" + ", ".join(names) + ") VALUES (" + ", ".join("?" for _ in names) + ")"  # noqa: S608 - the table and its columns are this file's own constants; every value is bound


CREATE_TABLE_SQL = _create(ENTRY + CHAIN)
#: A tool's own local copy, which no Broker writes: with no chain columns it cannot be taken for a chained ledger.
CREATE_UNCHAINED_SQL = _create(ENTRY)
INSERT_SQL = _insert(COLUMNS)
INSERT_CHAINED_SQL = _insert(COLUMNS + CHAIN_LINKS)

#: Bring a ledger from before the chain up to date. Each is refused as a duplicate column where it is already there.
CHAIN_COLUMN_ALTERS: tuple[str, ...] = tuple(f"ALTER TABLE {TABLE} ADD COLUMN {c.stored} {c.kind}" for c in CHAIN)
CREATE_INDEX_SQL: tuple[str, ...] = (
    f"CREATE INDEX IF NOT EXISTS idx_audit_ts ON {TABLE}(ts)",
    f"CREATE INDEX IF NOT EXISTS idx_audit_action_type ON {TABLE}(action_type, ts)",
    f"CREATE INDEX IF NOT EXISTS idx_audit_actor ON {TABLE}(actor, ts)",
)
