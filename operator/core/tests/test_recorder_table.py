"""The one description of the Record's table, and the one place a row is made.

The literals below are what the seats' ledgers already hold, written out by hand: the module builds the same words, so
a change to a stored name, to the order of the columns or to the chain's own list of them fails here.
"""

from __future__ import annotations

import dataclasses
import enum
import json
import sqlite3
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path

import pytest

from core.recorder import chain, entry, ids, table
from core.recorder.ledger import LedgerWriter

OPERATOR = Path(__file__).resolve().parents[2]
STORED = [
    "id", "ts", "action_type", "actor", "actor_role", "skill_name", "matter_ref", "input_digest", "output_digest",
    "diff_digest", "trust_ceiling", "metadata",
]  # fmt: skip
CREATE = (
    "CREATE TABLE IF NOT EXISTS audit_log (id TEXT PRIMARY KEY, ts TEXT NOT NULL, action_type TEXT NOT NULL, "
    "actor TEXT NOT NULL, actor_role TEXT, skill_name TEXT, matter_ref TEXT, input_digest TEXT, output_digest TEXT, "
    "diff_digest TEXT, trust_ceiling TEXT, metadata TEXT, prev_hash TEXT, row_hash TEXT)"
)
#: A ledger from before the chain, as a seat of that day made it, and one row of it.
BEFORE_THE_CHAIN = CREATE.replace(", prev_hash TEXT, row_hash TEXT", "").replace("IF NOT EXISTS ", "")
#: Two rows an earlier release wrote, with the hashes it gave them (``core.recorder.chain`` at 47327f279).
WRITTEN_BEFORE = [
    (
        "01M3Z8Q0R0000000000000000A", "2026-12-31T17:00:00.000Z", "REPLY_SENT", "agent", "agent", "operator-help",
        "M-1", "a" * 64, None, None, "supervised", '{"a":"\u00e9","session_id":"s1"}',
        "GENESIS", "feba614e424e8009f0995799250a10dac1e0890590777484a241c22826c36b6c",
    ),
    (
        "01M3Z8Q0R0000000000000000B", "2026-12-31T17:00:01.000Z", "TOOL_CALL_COMPLETED", "agent", None, None, None,
        None, "", None, None, None,
        "feba614e424e8009f0995799250a10dac1e0890590777484a241c22826c36b6c",
        "c9d3f022b666cb7370a7d60af8e24533aee332383d874bd537969d8b431fdd88",
    ),
]  # fmt: skip


class Role(str, enum.Enum):
    AGENT = "agent"


@dataclasses.dataclass(frozen=True)
class Event:
    action_type: str = "REPLY_SENT"
    actor: str = "agent"
    actor_role: object = Role.AGENT
    skill_name: str | None = "operator-help"
    matter_ref: str | None = "M-1"
    input_payload: bytes | None = b"in"
    output_payload: bytes | None = b""
    diff_payload: bytes | None = None
    trust_ceiling: str | None = "supervised"
    metadata: dict | None = None


def _rows(db: str) -> list[dict]:
    conn = sqlite3.connect(db)
    try:
        conn.row_factory = sqlite3.Row
        return [dict(r) for r in conn.execute("SELECT * FROM audit_log ORDER BY rowid")]
    finally:
        conn.close()


def test_the_statements_are_the_ones_the_ledgers_were_made_with() -> None:
    assert table.CREATE_TABLE_SQL == CREATE
    assert list(table.COLUMNS) == STORED
    assert table.INSERT_SQL == (
        "INSERT INTO audit_log (id, ts, action_type, actor, actor_role, skill_name, matter_ref, input_digest, "
        "output_digest, diff_digest, trust_ceiling, metadata) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)"
    )
    assert table.CHAIN_COLUMN_ALTERS == (
        "ALTER TABLE audit_log ADD COLUMN prev_hash TEXT",
        "ALTER TABLE audit_log ADD COLUMN row_hash TEXT",
    )
    assert table.GIVEN_COLUMNS == tuple(STORED[2:])


def test_the_chain_hashes_the_columns_there_are_by_its_own_list() -> None:
    """A column added to the table and not to the chain is a decision, made here; one added to both breaks the past."""
    assert list(chain.CHAIN_COLUMNS) == STORED


def test_every_column_says_what_it_means_in_words() -> None:
    for column in table.ENTRY + table.CHAIN:
        assert column.means and column.means != column.stored, column.stored


@pytest.mark.parametrize("name", ["table", "chain", "ids", "entry"])
def test_a_tool_with_no_venv_of_ours_can_load_it(name: str) -> None:
    code = f"import sys; sys.path.insert(0, {str(OPERATOR)!r}); import core.recorder.{name}"
    run = subprocess.run([sys.executable, "-I", "-S", "-c", code], capture_output=True, text=True, timeout=60)  # noqa: S603 - this interpreter, on a script written here
    assert run.returncode == 0, run.stderr


def test_a_row_is_made_one_way() -> None:
    sent: list = []
    now = datetime(2026, 12, 31, 17, 0, 0, 5000, tzinfo=UTC)
    row_id, answer = entry.write(
        Event(metadata={"b": 1, "a": None}), lambda sql, values: sent.append((sql, values)) or "kept", now=now, now_ms=7
    )
    [(sql, values)] = sent
    assert (sql, answer) == (table.INSERT_SQL, "kept")
    assert values == [
        row_id, "2026-12-31T17:00:00.005Z", "REPLY_SENT", "agent", "agent", "operator-help", "M-1",
        ids.sha256(b"in"), ids.sha256(b""), None, "supervised", '{"a":null,"b":1}',
    ]  # fmt: skip
    assert type(values[4]) is str


def test_nothing_to_say_is_stored_as_null() -> None:
    assert entry.stored_metadata({}) is None and entry.stored_metadata(None) is None


def test_what_the_keeper_raises_reaches_the_writer() -> None:
    def refuse(_sql: str, _values: list) -> None:
        raise OSError("no room")

    with pytest.raises(OSError, match="no room"):
        entry.write(Event(), refuse)


def test_a_ledger_from_before_the_chain_takes_new_rows_and_keeps_its_old_ones(tmp_path: Path) -> None:
    db = str(tmp_path / "ledger.db")
    old = ("01M000000000000000000000AA", "2026-07-01T00:00:00.000Z", "AGENT_RESUMED", "agent", *[None] * 8)
    conn = sqlite3.connect(db)
    conn.execute(BEFORE_THE_CHAIN)
    conn.execute(table.INSERT_SQL, old)
    conn.commit()
    conn.close()
    writer = LedgerWriter(db)
    for n in range(3):
        writer.append({"action_type": "REPLY_SENT", "actor": "agent", "metadata": json.dumps({"n": n})})
        report = chain.verify_chain(_rows(db))
        assert report["ok"] and report["legacy"] == 1 and report["chained"] == n + 1, report
    assert tuple(_rows(db)[0].values()) == (*old, None, None)
    # The writer and the verifier share the anchor's words, so only the value the seats hold can show a change to them.
    anchor = chain.legacy_anchor("01OLD")
    assert anchor == "94f241a0be4f1f5ba75aa767385f780a96ecf76e01b4c3ca13e0ab497fce9683"


def test_a_ledger_an_earlier_release_wrote_verifies_and_goes_on(tmp_path: Path) -> None:
    db = str(tmp_path / "ledger.db")
    conn = sqlite3.connect(db)
    conn.execute(CREATE)
    conn.executemany(table.INSERT_CHAINED_SQL, WRITTEN_BEFORE)
    conn.commit()
    conn.close()
    assert chain.verify_chain(_rows(db))["ok"]
    LedgerWriter(db).append({"action_type": "REPLY_SENT", "actor": "agent"})
    rows = _rows(db)
    assert [tuple(r.values()) for r in rows[:2]] == WRITTEN_BEFORE
    assert rows[2]["prev_hash"] == WRITTEN_BEFORE[1][-1]
    report = chain.verify_chain(rows)
    assert report["ok"] and report["chained"] == 3 and report["legacy"] == 0, report
