"""help_task_signals: the help review's task outcomes (ss-console#3423, increment 3).

What these pin, each with the harm it prevents:

* only held, failed and kind-unproven tasks inside the window come back, so a
  delivered task is never counted as a struggle;
* a hold carries its firm-safe class and never the reason's text, so no gate
  name or document word reaches the review;
* a kind of work whose table is absent is skipped, a ledger that cannot be opened
  RAISES (the review then says "could not look", never "nothing held");
* the verb is open to the agent uid and root, and to nobody else.

Run::

    cd operator && python3 -m pytest workspace_broker/tests/test_help_signals.py -q
"""

from __future__ import annotations

import json
import sqlite3
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from workspace_broker import help_signals, verbs

NOW = datetime(2026, 10, 24, 12, 0, tzinfo=timezone.utc)


def _iso(delta_days: float, now: datetime = NOW) -> str:
    return (now - timedelta(days=delta_days)).strftime("%Y-%m-%dT%H:%M:%S.000Z")


_COLS = "(id TEXT, state TEXT, reason TEXT, request_ref TEXT, updated_at TEXT, matter_number TEXT)"
_INS = "(id, state, reason, request_ref, updated_at, matter_number) VALUES (?,?,?,?,?,?)"
#: Fixed statements per table (no table name is composed into SQL).
_CREATE = {
    "demand_tasks": "CREATE TABLE demand_tasks " + _COLS,
    "medchron_tasks": "CREATE TABLE medchron_tasks " + _COLS,
    "litigation_tasks": "CREATE TABLE litigation_tasks " + _COLS,
}
_INSERT = {
    "demand_tasks": "INSERT INTO demand_tasks " + _INS,
    "medchron_tasks": "INSERT INTO medchron_tasks " + _INS,
    "litigation_tasks": "INSERT INTO litigation_tasks " + _INS,
}


def _ledger(tmp_path: Path, *, tables=("demand_tasks", "medchron_tasks", "litigation_tasks")) -> Path:
    path = tmp_path / "audit.db"
    conn = sqlite3.connect(path)
    for table in tables:
        conn.execute(_CREATE[table])
    conn.commit()
    conn.close()
    return path


def _task(
    path: Path, table: str, state: str, reason: str | None, ref: str | None, days_ago: float, now: datetime = NOW
) -> None:
    conn = sqlite3.connect(path)
    conn.execute(_INSERT[table], ("J", state, reason, ref, _iso(days_ago, now), "123456"))
    conn.commit()
    conn.close()


# One row is noted in the word used before 2026-12-30, and is heard as the same wait.
def test_only_held_failed_and_work_kind_unproven_tasks_in_the_window_are_returned(tmp_path):
    """FALSIFIER: drop the state filter and a delivered task reads as a struggle."""
    path = _ledger(tmp_path)
    _task(path, "demand_tasks", "delivered", None, "<a@x>", 1)
    _task(path, "demand_tasks", "failed", "runner exited 1", "<b@x>", 1)
    _task(path, "demand_tasks", "submitted", "lane_unproven:demand", "<c@x>", 2)
    _task(path, "medchron_tasks", "held", "identity: a record names someone else", "<d@x>", 3)
    _task(path, "medchron_tasks", "held", "identity: old", "<e@x>", 9)  # outside the window
    _task(path, "litigation_tasks", "held", "scope_empty: nothing open", "<f@x>", 1)

    out = help_signals.read_rows(str(path), days=7, now=NOW)
    rows = sorted(out["rows"], key=lambda r: r["request_ref"])
    assert [r["request_ref"] for r in rows] == ["<b@x>", "<c@x>", "<d@x>", "<f@x>"]
    by_ref = {r["request_ref"]: r for r in rows}
    assert by_ref["<b@x>"] == {"work_kind": "demand", "state": "failed", "hold_class": None, "request_ref": "<b@x>"}
    assert by_ref["<c@x>"]["hold_class"] == "task_for_workspace"
    assert by_ref["<d@x>"]["hold_class"] == "another_person"
    assert by_ref["<f@x>"]["hold_class"] == "nothing_in_scope"
    assert set(out["lanes_read"]) == {"demand", "medchron", "litigation"}


def test_no_reason_text_or_matter_leaves_the_verb(tmp_path):
    path = _ledger(tmp_path)
    _task(path, "medchron_tasks", "held", "identity: a record names Dana Example", "<d@x>", 1)
    blob = json.dumps(help_signals.read_rows(str(path), days=7, now=NOW))
    assert "Dana" not in blob
    assert "123456" not in blob
    assert "identity:" not in blob


def test_an_absent_work_kind_is_skipped_and_an_unreadable_ledger_raises(tmp_path):
    path = _ledger(tmp_path, tables=("demand_tasks",))
    assert help_signals.read_rows(str(path), days=7, now=NOW)["lanes_read"] == ["demand"]
    with pytest.raises(Exception):
        help_signals.read_rows(str(tmp_path / "missing.db"), days=7, now=NOW)
    with pytest.raises(ValueError):
        help_signals.read_rows(None, days=7, now=NOW)


def _holdable_task_work_kinds() -> set[str]:
    """Every kind of work whose broker ledger creates a ``<kind>_tasks`` table and whose
    STATES include held or failed, found by importing the ledgers, so a kind
    added later is found too."""
    import importlib
    import pkgutil
    import re

    import workspace_broker

    work_kinds: set[str] = set()
    for info in pkgutil.iter_modules(workspace_broker.__path__):
        # nosemgrep: python.lang.security.audit.non-literal-import.non-literal-import - names come from this package's own directory listing
        module = importlib.import_module(f"workspace_broker.{info.name}")
        if not {"held", "failed"} & set(getattr(module, "STATES", ()) or ()):
            continue
        for value in vars(module).values():
            match = re.match(r"\s*CREATE TABLE IF NOT EXISTS (\w+)_tasks \(", value) if isinstance(value, str) else None
            if match:
                work_kinds.add(match.group(1))
    return work_kinds


def test_every_task_work_kind_that_can_hold_or_fail_is_read():
    """FALSIFIER: a kind of work added without a statement here (the records task was, 2026-11)
    reads as "nothing held" in the review, because it was never asked."""
    work_kinds = _holdable_task_work_kinds()
    assert {"demand", "medchron", "library_setup"} <= work_kinds, work_kinds
    assert work_kinds <= set(help_signals.WORK_KINDS), sorted(work_kinds - set(help_signals.WORK_KINDS))


def test_a_failed_library_setup_task_is_counted(tmp_path):
    """The table built by its ledger's own CREATE statement."""
    from core.knowledge_base import library_setup_ledger

    path = tmp_path / "audit.db"
    conn = sqlite3.connect(path)
    conn.execute(library_setup_ledger.CREATE_SQL)
    conn.execute(
        "INSERT INTO library_setup_tasks (id, created_at, updated_at, state, document_class, matter_number,"
        " requester, request_ref, envelope_digest, live, reason) VALUES ('l1', ?, ?, 'failed', 'brief',"
        " '1', 'a@firm.example', '<l@x>', 'd', 1, 'runner exited 1')",
        (_iso(1), _iso(1)),
    )
    conn.commit()
    conn.close()

    rows = help_signals.read_rows(str(path), days=7, now=NOW)["rows"]
    assert sorted((r["work_kind"], r["state"], r["request_ref"]) for r in rows) == [
        ("library_setup", "failed", "<l@x>")
    ]


def test_the_window_is_clamped():
    assert help_signals._window({}) == 7
    assert help_signals._window({"days": 0}) == 1
    assert help_signals._window({"days": 400}) == 30
    assert help_signals._window({"days": True}) == 7
    assert help_signals._window({"days": "7"}) == 7


def test_the_verb_is_the_agent_uid_and_root_only():
    """FALSIFIER: open it to ANY and an unauthenticated peer reads task outcomes."""
    verb = verbs.TABLE["help_task_signals"]
    assert verb.auth == frozenset({verbs.GATEWAY, verbs.ROOT, verbs.AGENT})


def test_help_task_signals_dispatches_for_the_agent_uid(tmp_path):
    """Driven through the table, the way the initiation plugin's review calls it."""
    from workspace_broker.server import Broker

    path = _ledger(tmp_path)
    # The verb reads the real clock (no `now` seam), so the task is dated from it:
    # dated from the fixed NOW, it left the 7-day window on 2026-10-31.
    _task(path, "demand_tasks", "failed", "runner exited 1", "<b@x>", 0.5, now=datetime.now(timezone.utc))
    broker = Broker.__new__(Broker)
    broker.gateway_pid = 4242
    broker.agent_uid = 1001
    broker.audit_db_path = str(path)
    reply = verbs.dispatch(broker, {"action": "help_task_signals", "days": 7}, 9999, 1001)
    assert reply["ok"] is True and reply["window_days"] == 7
    assert [r["work_kind"] for r in reply["rows"]] == ["demand"]
    with pytest.raises(PermissionError):
        verbs.dispatch(broker, {"action": "help_task_signals"}, 9999, 2002)
