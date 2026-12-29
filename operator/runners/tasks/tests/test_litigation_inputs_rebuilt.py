"""A litigation job the seat keeps no envelope for (a delivered one's is wiped) is read for a dry sitting from the
envelope a replay rebuilt from its ledger row (``inputs --dry --envelope-stdin``). Invented values only.

WHY (2026-12-14): every litigation seat ledger row skipped the readiness replay (``envelope_not_rebuilt``), and once
its envelope is rebuilt, the seat's dry inputs read would still find no envelope of its own.
"""

from __future__ import annotations

import io
import json

import pytest
from test_litigation_workspace import _waiting, seat  # noqa: F401 - pytest finds the imported fixture by name

from tasks.litigation import workspace_task as wj
from tasks.workspace_take import Refused


def _wiped(seat) -> tuple[str, dict]:
    _broker, work_kind, _db = seat
    jid = _waiting(seat)
    queued = work_kind.queue / f"{jid}.json"
    env = json.loads(queued.read_text())
    queued.unlink()  # as the seat wipes a delivered job's copies
    return jid, env


def test_a_dry_read_builds_a_wiped_tasks_file_from_the_envelope_it_is_handed(seat) -> None:
    _broker, work_kind, _db = seat
    jid, env = _wiped(seat)
    with pytest.raises(Refused):
        wj.inputs(work_kind, jid, by="workrunner", dry=True)  # its own copy is gone
    got = wj.inputs(work_kind, jid, by="workrunner", dry=True, envelope=env)
    assert got["ok"] and got["job"]["kind"] == "litigation" and got["job"]["job_id"] == jid


def test_a_handed_envelope_is_never_read_outside_a_dry_read(seat, monkeypatch: pytest.MonkeyPatch) -> None:
    _broker, work_kind, _db = seat
    jid, env = _wiped(seat)
    with pytest.raises(Refused):
        wj.inputs(work_kind, jid, by="workrunner", dry=False, envelope=env)  # not taken: refused as before
    monkeypatch.setattr("sys.stdin", io.StringIO(json.dumps(env)))
    args = type("A", (), {"envelope_stdin": True, "dry": False})()
    with pytest.raises(ValueError):
        wj._stdin_envelope(args)
    monkeypatch.setattr("sys.stdin", io.StringIO("[1, 2]"))
    with pytest.raises(ValueError):
        wj._stdin_envelope(type("A", (), {"envelope_stdin": True, "dry": True})())
