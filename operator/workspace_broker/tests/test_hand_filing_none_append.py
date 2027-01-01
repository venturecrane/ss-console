"""hand_filing_none_append: SMD's record that a stopped drafting task gets no hand
filing, and why (2026-12-02). Root may write it, nobody else may; the row is
rebuilt from the task id and a reason from the closed list, nothing else.
Every id is invented."""

from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker.audit_ledger import LedgerWriter
from workspace_broker.server import Broker

AGENT_UID = 1000
GATEWAY_PID = 42
TASK = "01JNOFILINGAAAAAAAAAAAAAAA"


def _broker(tmp_path: Path) -> Broker:
    broker = Broker.__new__(Broker)
    broker.customer_slug = "smd"
    broker.gateway_pid = GATEWAY_PID
    broker.agent_uid = AGENT_UID
    broker.ledger = LedgerWriter(str(tmp_path / "audit.db"))
    return broker


def _rows(tmp_path: Path) -> list[tuple[str, str, str, str]]:
    conn = sqlite3.connect(str(tmp_path / "audit.db"))
    try:
        return conn.execute("SELECT action_type, actor, actor_role, metadata FROM audit_log").fetchall()
    except sqlite3.OperationalError:
        return []
    finally:
        conn.close()


def _ask(**extra: object) -> dict:
    return {"action": "hand_filing_none_append", "task_id": TASK, "reason": "withdrawn", **extra}


def test_root_records_a_task_that_gets_no_hand_filing(tmp_path: Path) -> None:
    broker = _broker(tmp_path)
    assert broker.handle(_ask(), peer_pid=777, peer_uid=0)["ok"] is True
    [(kind, actor, role, meta)] = _rows(tmp_path)
    assert (kind, actor, role) == ("HAND_FILING_NONE", "smd", "root")
    assert json.loads(meta) == {"work_kind": "drafting", "task_id": TASK, "reason": "withdrawn"}


def test_the_row_is_rebuilt_never_forwarded(tmp_path: Path) -> None:
    """A field the caller invents (another action type, free text) is never stored."""
    broker = _broker(tmp_path)
    broker.handle(_ask(row={"action_type": "DELIVERY_PROVEN"}, note="invented free text"), peer_pid=777, peer_uid=0)
    [(kind, _actor, _role, meta)] = _rows(tmp_path)
    assert kind == "HAND_FILING_NONE" and "invented" not in meta


def test_the_agent_and_the_gateway_may_not_write_it(tmp_path: Path) -> None:
    broker = _broker(tmp_path)
    for pid, uid in ((9999, AGENT_UID), (GATEWAY_PID, AGENT_UID)):
        with pytest.raises(PermissionError):
            broker.handle(_ask(), peer_pid=pid, peer_uid=uid)
    assert _rows(tmp_path) == []


def test_the_reason_and_the_task_id_are_checked(tmp_path: Path) -> None:
    broker = _broker(tmp_path)
    with pytest.raises(ValueError, match="reason must be one of"):
        broker.handle(_ask(reason="forgot"), peer_pid=777, peer_uid=0)
    with pytest.raises(ValueError, match="requires a task_id"):
        broker.handle(_ask(task_id="'; DROP"), peer_pid=777, peer_uid=0)
    assert _rows(tmp_path) == []
