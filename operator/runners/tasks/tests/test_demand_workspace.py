"""What the firm's workspace still reads through the demand task's module, and what it may never do with a demand.

Driven against the REAL broker (the demand verbs and ledger) with Smokeball a fake listing serving invented
bytes. Every name, id and address here is invented."""

from __future__ import annotations

import ast

import pytest

from document_deliverables.support.seat_matter_record import RECORD_SCRIPT
from test_demand_deliver_by_smd import GATEWAY_PID, AGENT_UID, _MatterSeat, _envelope, seat  # noqa: F401 - pytest finds the imported fixture by name

from tasks import demand_work_kind, workspace_take
from tasks.demand import deliver_by_smd as dbs, workspace_task
from tasks.hand_delivery import Refused


def test_the_matter_record_script_a_workspace_sends_finds_every_name_it_imports() -> None:
    """The script is text, so no import check sees it. FALSIFIER: remove the module, and the workspace reads no
    matter's record and holds back every saved email."""
    imports = [n for n in ast.parse(RECORD_SCRIPT).body if isinstance(n, (ast.Import, ast.ImportFrom))]
    names: dict[str, object] = {}
    exec(compile(ast.Module(body=imports, type_ignores=[]), "RECORD_SCRIPT", "exec"), names)  # noqa: S102 - our own script's import lines
    assert names["wj"] is workspace_task and isinstance(workspace_task.BINDING, workspace_take.Binding)
    assert demand_work_kind.INPUTS_ENV in workspace_task.BINDING.env


def test_a_delivery_by_the_workspaces_name_is_refused(seat) -> None:
    """The hand recorder is for a person at SMD."""
    broker, _client, work_kind, _db, _queue = seat
    out = broker.handle(
        {"action": "demand_task_submit", "envelope": _envelope()}, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID
    )
    with pytest.raises(Refused, match="no person"):
        dbs.plan(
            work_kind, out["task_id"], [("file-demand", "demand")], by="workrunner", seat_factory=lambda: _MatterSeat()
        )
    assert broker.demand.ledger.read(out["task_id"])["state"] == "submitted"
