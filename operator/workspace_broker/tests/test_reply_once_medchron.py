"""The chronology's reply goes out once (2026-11-13).

Every kind's ledger carries the reply-once compare-and-set (``work_kind_ledger.ReplyOnce``) and the broker takes it at
the send's first POST. The chronology's once-only had rested on the bound-reply claim alone.

Through the real classes: the real ``Broker``, the real ledger on a real sqlite file, the real ``MsGraphOps`` over
the fake Graph mailbox. A "restart" is a fresh broker and a fresh ledger object over the same file.

FALSIFIER: on the code before this change every test here fails: the medchron ledger has no ``mark_replied`` and
no ``reply_sent_at``.
"""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))

import names_before
from test_reply_binding import (
    ADMIN,
    FakeMailbox,
    _ack_in_thread,
    _broker,
    _chronology_task,
    _send,
)
from workspace_broker import bound_replies
from workspace_broker.medchron_ledger import MedchronLedger
from workspace_broker.reply_binding import BindingRefused

GOLDENS = Path(__file__).resolve().parent / "goldens" / "ledgers"
OLD_TASK = "01KTJ0BX000000000000000777"


def _db(tmp_path: Path) -> str:
    return str(tmp_path / "audit.db")


def _landed(box: FakeMailbox) -> int:
    """Replies that reached Sent Items (``replies()`` counts every POST, a
    refused one included)."""
    return sum(1 for m in box.sent if m["id"] == "S")


# -- the chronology kind --------------------------------------------------------------


def test_a_chronology_reply_is_marked_on_its_ledger_and_goes_out_once(tmp_path: Path) -> None:
    task = _chronology_task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    _ack_in_thread(box)
    binding = {"kind": "medchron_task", "task_id": task}
    assert _send(_broker(tmp_path, box), binding)["recipients"] == [ADMIN]
    row = MedchronLedger(_db(tmp_path), tmp_path / "mq").read(task)
    assert row["reply_sent_at"] and row["reply_key"] == "1:delivered"
    # A restart: a fresh broker and a fresh ledger over the same file.
    with pytest.raises(BindingRefused):
        _send(_broker(tmp_path, box), binding)
    assert MedchronLedger(_db(tmp_path), tmp_path / "mq").mark_replied(task, "1:delivered") is False
    assert len(box.replies()) == 1


def test_a_chronology_the_ledger_shows_replied_sends_nothing(tmp_path: Path) -> None:
    """The ledger's mark stands on its own: with no bound-reply claim at all,
    a chronology already recorded as replied is not replied again, and the
    claim the attempt took is given back."""
    task = _chronology_task(tmp_path, ["running", "delivered"])
    assert MedchronLedger(_db(tmp_path), tmp_path / "mq").mark_replied(task, "1:delivered") is True
    box = FakeMailbox()
    _ack_in_thread(box)
    with pytest.raises(BindingRefused, match="already replied"):
        _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})
    assert box.replies() == []
    assert not bound_replies.claimed(_db(tmp_path), f"medchron_task:{task}:1:delivered")


def test_a_chronology_reply_graph_refused_clears_its_mark(tmp_path: Path) -> None:
    task = _chronology_task(tmp_path, ["running", "delivered"])
    box = FakeMailbox()
    _ack_in_thread(box)
    box.post_status = 403
    with pytest.raises(Exception):
        _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})
    assert MedchronLedger(_db(tmp_path), tmp_path / "mq").read(task)["reply_key"] is None
    box.post_status = None
    assert _send(_broker(tmp_path, box), {"kind": "medchron_task", "task_id": task})["recipients"] == [ADMIN]
    assert _landed(box) == 1


# -- the aged seat files ------------------------------------------------------------------

#: One row as an older ledger wrote it: its NOT NULL columns, nothing else (the
#: reply-once columns do not exist yet).
_OLD_ROW = (
    "INSERT INTO medchron_tasks (id, created_at, updated_at, state, matter_id, matter_number, envelope_digest) "
    "VALUES (?, 'old', 'old', 'delivered', 'm', '1', 'd')"
)


def _aged_steps() -> list[dict]:
    return json.loads((GOLDENS / "medchron" / "aged.json").read_text(encoding="utf-8"))["steps"]


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[0] for r in conn.execute("SELECT name FROM pragma_table_info(?)", (table,))}


def test_every_aged_seat_file_migrates_and_an_old_row_marks_once(tmp_path: Path) -> None:
    steps = _aged_steps()
    assert steps
    for i, step in enumerate(steps):
        db = tmp_path / f"medchron-{i}.db"
        conn = sqlite3.connect(db)
        parts = [s.split(": ", 1) for s in step["schema"]]
        for _kind, sql in sorted(parts, key=lambda r: (not r[0].startswith("table"), r[0])):
            conn.execute(sql)
        names_before.settle(conn)
        before = _columns(conn, "medchron_tasks")
        assert "reply_sent_at" not in before and "reply_key" not in before, step["commit"]
        conn.execute(_OLD_ROW, (OLD_TASK,))
        conn.commit()
        conn.close()
        ledger = MedchronLedger(str(db), tmp_path / "q")
        row = ledger.read(OLD_TASK)
        assert row["reply_sent_at"] is None and row["reply_key"] is None, step["commit"]
        assert ledger.mark_replied(OLD_TASK, "1:delivered") is True
        assert ledger.mark_replied(OLD_TASK, "1:delivered") is False
        # Reopened (the migration runs again, idempotently): the mark stays.
        again = MedchronLedger(str(db), tmp_path / "q")
        assert again.read(OLD_TASK)["reply_key"] == "1:delivered"
        assert again.mark_replied(OLD_TASK, "1:delivered") is False
