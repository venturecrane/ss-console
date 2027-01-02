"""What the firm's workspace still reads through the demand task's module, and what it may never do with a demand.

Driven against the REAL broker (the demand verbs and ledger) with Smokeball a fake listing serving invented
bytes. Every name, id and address here is invented."""

from __future__ import annotations

import ast
from typing import Any

import pytest

from document_deliverables.seat.calls.seat_matter_record import RECORD_SCRIPT
from test_demand_deliver_by_smd import GATEWAY_PID, AGENT_UID, _MatterSeat, _envelope, seat  # noqa: F401 - pytest finds the imported fixture by name

from tasks import demand_work_kind
from tasks.demand import deliver_by_smd as dbs
from tasks.hand_delivery import Refused


def test_the_matter_record_script_a_workspace_sends_finds_every_name_it_uses() -> None:
    """The script is text, so no import check sees it. FALSIFIER: remove a module it imports or rename a setting it
    lists, and the workspace reads no matter's record and holds back every saved email."""
    head = [n for n in ast.parse(RECORD_SCRIPT).body if isinstance(n, (ast.Import, ast.ImportFrom))]
    head += [
        n for n in ast.parse(RECORD_SCRIPT).body if isinstance(n, ast.Assign) and ast.unparse(n.targets[0]) == "ENV"
    ]
    names: dict[str, Any] = {}
    exec(compile(ast.Module(body=head, type_ignores=[]), "RECORD_SCRIPT", "exec"), names)  # noqa: S102 - our own script's first lines
    assert {demand_work_kind.QUEUE_ENV, demand_work_kind.INPUTS_ENV} < set(names["ENV"]) and all(names["ENV"])


def test_a_delivery_by_the_workspaces_name_is_refused(seat) -> None:
    """Recording a hand delivery is for a person at SMD."""
    broker, _client, work_kind, _db, _queue = seat
    out = broker.handle(
        {"action": "demand_task_submit", "envelope": _envelope()}, peer_pid=GATEWAY_PID, peer_uid=AGENT_UID
    )
    with pytest.raises(Refused, match="no person"):
        dbs.plan(
            work_kind, out["task_id"], [("file-demand", "demand")], by="workrunner", seat_factory=lambda: _MatterSeat()
        )
    assert broker.demand.ledger.read(out["task_id"])["state"] == "submitted"
