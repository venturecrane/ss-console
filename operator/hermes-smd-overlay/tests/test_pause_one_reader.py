"""What each gateway caller of the pause does with every stop file, as it did before there was one reader.

Two kinds of caller: code that sends with no tool call holds on ``paused`` AND on what cannot be read; the pause wall,
the gate and the wake cap hold on ``paused`` only, by design. The reader's own table is
``operator/core/tests/test_pause_state.py``. Every value is invented.
"""

from __future__ import annotations

import os
import sqlite3

import pytest
from core.gatekeeper import gate_inbound_cap

import webhook_gate
from shared import cost_breaker
from tests.conftest import load_plugin

_TRUST = load_plugin("hermes-smd-trust")
_REPLY = load_plugin("hermes-smd-reply")


def _rows(*levels):
    def make(db):
        conn = sqlite3.connect(db)
        conn.execute("CREATE TABLE sticky_stop_state (level, reason, condition, updated_at)")
        conn.executemany(
            "INSERT INTO sticky_stop_state VALUES (?, NULL, NULL, NULL)", [(x,) for x in levels]
        )
        conn.commit()
        conn.close()

    return make


def _damaged_cause(db):
    """One byte of the row is wrong: its level still reads, the row does not."""
    _rows("OK")(db)
    conn = sqlite3.connect(db)
    conn.execute("UPDATE sticky_stop_state SET reason = 'cost_threshold=200c'")
    conn.commit()
    conn.close()
    data = bytearray(db.read_bytes())
    at = data.rindex(b"OKcost_threshold")
    data[at - 3] = 0x7F  # the record header's word for how long the reason is
    db.write_bytes(data)
    with sqlite3.connect(db) as check, pytest.raises(sqlite3.DatabaseError):
        check.execute("SELECT reason FROM sticky_stop_state").fetchall()


def _closed(part):
    def make(db):
        _rows("HARD_STOP")(db)
        (db if part == "file" else db.parent).chmod(0)

    return make


#: name: (how the file is made, what the gateway reads as its level, held for sending, held as paused)
CELLS = {
    "missing": (lambda db: None, None, False, False),
    "no rows": (_rows(), "OK", False, False),
    "clear": (_rows("OK"), "OK", False, False),
    "set": (_rows("OK", "HARD_STOP"), "HARD_STOP", True, True),
    "an old level": (_rows("SOFT_STOP"), "OK", False, False),
    "a word nobody knows beside OK": (_rows("PANIC", "OK"), "OK", False, False),
    "only a word nobody knows": (_rows("PANIC"), "unknown", True, False),
    "not a database": (lambda db: db.write_text("no" * 999), "unknown", True, False),
    "empty file": (lambda db: db.touch(), "unknown", True, False),
    "a damaged row": (_damaged_cause, "unknown", True, False),
    "closed file": (_closed("file"), "unknown", True, False),
    "closed folder": (_closed("folder"), None, False, False),
}


@pytest.fixture
def stop_file(tmp_path, monkeypatch):
    folder = tmp_path / "smd"
    folder.mkdir()
    db = folder / "s.db"
    monkeypatch.setenv("SMD_STICKY_STOP_DB_PATH", str(db))
    yield db
    folder.chmod(0o700)


@pytest.mark.parametrize("cell", CELLS)
def test_every_caller_holds_where_it_held_and_nowhere_else(cell, stop_file, tmp_path, monkeypatch):
    make, level, sends_held, paused = CELLS[cell]
    if cell.startswith("closed") and os.geteuid() == 0:
        pytest.skip("root may read anything")
    make(stop_file)
    assert cost_breaker.read_level() == level
    assert cost_breaker.sending_held() is sends_held

    monkeypatch.setattr(_TRUST, "_pause_cache", {"at": -1e9, "hard": False})
    guard = gate_inbound_cap.InboundWakeGuard(
        cap_resolver=lambda: 5, db_path=str(tmp_path / "wake.db")
    )
    forward, _ = guard.check(route="r", request_id="1")
    told = _REPLY.act_delivery.body_for("x").startswith(_REPLY.act_delivery.PAUSED)
    assert [_TRUST._paused_hard(), webhook_gate._breaker_hard_stopped(), not forward, told] == [
        paused
    ] * 4
