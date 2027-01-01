"""One step stages two acts and the first goes unknown: the second is never performed while the task waits on
help, in that outbox pass or any later one; once a person settles the first, the second is performed once.

The fault this pins (twin, 2026-12-07): a drafting task's first filing was cut short by a kill and went
unknown, help opened, and the note staged in the same step was still filed, into a second folder, in the
same outbox pass, because only replies were held back while a task waits on help.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import signals, store
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.errors import ReceiverError
from document_deliverables.runs.standins.doorway import StandinDoorway
from document_deliverables.runs.tests._support import make_runtime, submit, write_kind

TOML = """\
kind = "pair"
version = 1
plugin = "plugin.py"
max_attempts = 2
retry_backoff_s = 0

[cost]
cap_micros = 0

[effects.send_message]
text = "send one message to an outside receiver"

[[step]]
id = "send"
mode = "code"
effects = ["send_message"]
"""

PLUGIN = """\
from document_deliverables.runs.api import CheckVerdict, Done


def run_step(step_id, ctx):
    ctx.effect("send_message:first", "outbox", {"n": 1})
    ctx.effect("send_message:second", "outbox", {"n": 2})
    return Done({"sent": 2})


def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
"""


class FirstRaises(StandinDoorway):
    """A receiver with no lookup whose very first perform raises, having applied the act or not."""

    def __init__(self, db: Path, *, applied: bool) -> None:
        super().__init__(db, lookup=False)
        self.applies_before_raise = applied
        self.raised = False

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if self.raised or not idem_key.endswith(":first"):
            return super().perform(idem_key, verb, target, payload)
        self.raised = True
        if self.applies_before_raise:
            super().perform(idem_key, verb, target, payload)
        raise ReceiverError("down after the first act")


def _ticks(runner: Runner, n: int) -> None:
    for _ in range(n):
        runner.tick()
        runner.wait_io(0.01)


def _applied(door: StandinDoorway, suffix: str) -> int:
    return sum(1 for a in door.applied() if a["idem_key"].endswith(suffix))


def _until(runner: Runner, rt: Runtime, task_id: int, state: str) -> None:
    for _ in range(400):
        if store.task(rt.store.conn, task_id)["state"] == state:
            return
        _ticks(runner, 1)
    raise AssertionError(f"job never reached {state}: {store.task(rt.store.conn, task_id)['state']}")


@pytest.mark.parametrize("landed", [True, False], ids=["first_landed", "first_did_not_land"])
def test_the_second_act_waits_for_the_person_then_goes_once(tmp_path: Path, landed: bool) -> None:
    rt = make_runtime(tmp_path)
    write_kind(rt.state_dir / "kinds", "pair", TOML, PLUGIN)
    rt.registry.scan()
    door = FirstRaises(tmp_path / "standins.db", applied=landed)
    rt.ports.doorway = door
    task_id = submit(rt, "pair", {})
    runner = Runner(rt)
    runner.start()
    try:
        _until(runner, rt, task_id, "waiting_help")
        assert (_applied(door, ":first"), _applied(door, ":second")) == (int(landed), 0)
        _ticks(runner, 30)  # later passes while the task waits on help
        assert store.task(rt.store.conn, task_id)["state"] == "waiting_help"
        assert _applied(door, ":second") == 0
        help_id = rt.store.conn.execute(
            "SELECT id FROM help_requests WHERE job_id = ? AND state = 'open'", (task_id,)
        ).fetchone()[0]
        signals.receive(
            rt.store,
            task_id=task_id,
            idem_key="helper-1",
            payload={"type": "help_clear", "help": int(help_id), "clearance": "looked", "applied": landed},
            now=rt.now(),
        )
        _until(runner, rt, task_id, "finished")
    finally:
        runner.close()
    assert (_applied(door, ":first"), _applied(door, ":second")) == (1, 1)
