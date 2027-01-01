"""`tasks.workspace_write` and `tasks.workspace_plan`: the seat writes what the firm's workspace decided, for
any kind of work, once, and reads what a task works from, writing nothing.

A made-up kind: its records are a list of numbers, its plan is their sum read from a seat value, and its
apply adds each number to a list on the kind, saving each before the next (so a crash partway is finished,
never doubled, by the same confirm).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tasks import workspace_plan as wp, workspace_take as wt, workspace_write as ww
from tasks.hand_delivery import Refused

TASK = "01HZZZZZZZZZZZZZZZZZZZZZZZ"
BINDING = wt.Binding(noun="tally", waiting="queued", marker_max=40, debit_now=False, busy=ww.busy)


class Broker:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    def status(self, task_id: str) -> dict[str, Any] | None:
        return self.rows.get(task_id)


class WorkKind:
    """A kind as the frame sees it: daemon state per task, a broker's rows, a queue, a run dir."""

    def __init__(self, root: Path) -> None:
        self.run_dir = root
        self.queue = root / "queue"
        self.queue.mkdir()
        self.broker = Broker()
        self.states: dict[str, dict[str, Any]] = {}
        #: The seat's value the plan reads, and the writes the kind of work made, in order.
        self.seat_base = 100
        self.written: list[int] = []
        self.plans = 0
        self.crash_after: int | None = None

    def _daemon_state(self, task_id: str) -> dict[str, Any]:
        return dict(self.states.get(task_id, {}))

    def _write_state(self, task_id: str, **kw: Any) -> None:
        self.states.setdefault(task_id, {}).update(kw)

    def task_dir(self, task_id: str) -> Path:
        return self.run_dir / "tasks" / task_id


def _parse(rec: Any, task_id: str, env: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(rec, dict) or rec.get("task_id") != task_id or not isinstance(rec.get("numbers"), list):
        raise ValueError("not a tally record")
    return {"numbers": [int(n) for n in rec["numbers"]]}


def _plan(
    work_kind: WorkKind, task_id: str, env: dict[str, Any], fields: dict[str, Any], scratch: Path
) -> dict[str, Any]:
    work_kind.plans += 1
    if work_kind.seat_base < 0:
        raise ww.Transient("the seat answered 503")
    return {"base": work_kind.seat_base, "adds": fields["numbers"]}


def _apply(work_kind: WorkKind, task_id: str, plan: dict[str, Any]) -> None:
    done = int(work_kind._daemon_state(task_id).get("adds_done") or 0)
    for i, n in enumerate(plan["adds"]):
        if i < done:
            continue  # saved before: never written twice
        if work_kind.crash_after is not None and i == work_kind.crash_after:
            work_kind.crash_after = None
            raise OSError("the volume answered EIO")
        work_kind.written.append(n)
        work_kind._write_state(task_id, adds_done=i + 1)


WRITER = ww.Writer(
    binding=BINDING,
    parse=_parse,
    digest=lambda env, f: ww.hand_delivery.digest({"to": env.get("requester"), **f}),
    plan=_plan,
    apply=_apply,
    shown=lambda p: {"adds": len(p["adds"])},
    verb="tally",
)


def _waiting(tmp_path: Path) -> WorkKind:
    work_kind = WorkKind(tmp_path)
    (work_kind.queue / f"{TASK}.json").write_text(json.dumps({"requester": "staff@firm.test"}))
    work_kind.broker.rows[TASK] = {"state": "queued", "reason": "task_for_workspace: tally"}
    return work_kind


def _taken(tmp_path: Path) -> WorkKind:
    work_kind = _waiting(tmp_path)
    work_kind.states[TASK] = {"state": ww.DOCUMENT_DELIVERABLES, "taken_by": ww.DOCUMENT_DELIVERABLES, "claimed": False}
    work_kind.broker.rows[TASK] = {"state": "running", "reason": "workrunner: taken by the firm's workspace (tally)"}
    return work_kind


def _run(work_kind: WorkKind, capsys, rec: Any, **kw: Any) -> tuple[int, dict[str, Any]]:
    kw.setdefault("by", ww.DOCUMENT_DELIVERABLES)
    code = ww.run(work_kind, TASK, rec, WRITER, **kw)
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


REC = {"task_id": TASK, "numbers": [3, 4, 5]}


def _dry(work_kind: WorkKind, capsys, rec: Any = REC) -> dict[str, Any]:
    code, out = _run(work_kind, capsys, rec, dry_run=True, confirm=None)
    assert code == ww.DONE, out
    return out


def _confirm(work_kind: WorkKind, capsys, dry: dict[str, Any], rec: Any = REC) -> tuple[int, dict[str, Any]]:
    return _run(work_kind, capsys, rec, dry_run=False, confirm=dry["digest"], plan_seen=dry["plan"])


def test_a_dry_run_reads_a_waiting_task_and_writes_nothing(tmp_path, capsys) -> None:
    work_kind = _waiting(tmp_path)
    out = _dry(work_kind, capsys)
    assert out["dry_run"] is True and out["adds"] == 3 and out["digest"] and out["plan"]
    assert work_kind.written == [] and work_kind.states == {}


def test_a_dry_run_is_refused_for_a_task_the_seats_own_route_claimed(tmp_path, capsys) -> None:
    work_kind = _waiting(tmp_path)
    work_kind.states[TASK] = {"claimed": True}
    work_kind.broker.rows[TASK] = {"state": "running", "reason": ""}
    code, out = _run(work_kind, capsys, REC, dry_run=True, confirm=None)
    assert code == ww.REFUSED and "only a waiting task" in out["refused"]


def test_a_live_write_needs_the_open_take(tmp_path, capsys) -> None:
    work_kind = _waiting(tmp_path)
    dry = _dry(work_kind, capsys)
    code, out = _confirm(work_kind, capsys, dry)
    assert code == ww.REFUSED and "not taken" in out["refused"] and work_kind.written == []


def test_a_confirm_writes_once_and_a_repeat_writes_nothing(tmp_path, capsys) -> None:
    work_kind = _taken(tmp_path)
    dry = _dry(work_kind, capsys)
    code, out = _confirm(work_kind, capsys, dry)
    assert code == ww.DONE and out["ok"] is True and work_kind.written == [3, 4, 5]
    code, out = _confirm(work_kind, capsys, dry)
    assert code == ww.DONE and out["already"] is True and work_kind.written == [3, 4, 5]


def test_a_confirm_of_another_digest_or_plan_writes_nothing(tmp_path, capsys) -> None:
    work_kind = _taken(tmp_path)
    dry = _dry(work_kind, capsys)
    code, out = _run(work_kind, capsys, REC, dry_run=False, confirm="0" * 16, plan_seen=dry["plan"])
    assert code == ww.REFUSED and "digest" in out["refused"]
    work_kind.seat_base = 101  # the seat moved between the checked dry run and the confirm
    code, out = _confirm(work_kind, capsys, dry)
    assert (
        code == ww.CHANGED
        and out["changed"] is True
        and work_kind.written == []
        and ww.WRITING not in work_kind.states[TASK]
    )


def test_the_plan_is_saved_before_the_first_write_and_a_crash_is_finished_never_doubled(tmp_path, capsys) -> None:
    work_kind = _taken(tmp_path)
    dry = _dry(work_kind, capsys)
    work_kind.crash_after = 1
    code, out = _confirm(work_kind, capsys, dry)
    assert code == ww.PARTWAY and work_kind.written == [3]
    assert work_kind.states[TASK][ww.WRITING]["digest"] == dry["digest"] and ww.WRITTEN not in work_kind.states[TASK]
    plans = work_kind.plans
    work_kind.seat_base = 999  # the seat moved after the first write: the saved plan, not a new read, finishes it
    code, out = _confirm(work_kind, capsys, dry)
    assert code == ww.DONE and work_kind.written == [3, 4, 5] and work_kind.plans == plans


def test_one_record_per_task_once_a_write_began(tmp_path, capsys) -> None:
    work_kind = _taken(tmp_path)
    dry = _dry(work_kind, capsys)
    work_kind.crash_after = 1
    _confirm(work_kind, capsys, dry)
    other = {"task_id": TASK, "numbers": [9]}
    code, out = _run(work_kind, capsys, other, dry_run=False, confirm="x", plan_seen="y")
    assert code == ww.REFUSED and "another record" in out["refused"] and work_kind.written == [3]


def test_a_write_begun_is_finished_from_its_saved_plan_keyed_by_the_task_alone(tmp_path, capsys) -> None:
    """Review item 8 (2026-12-09). FALSIFIER: read the record handed in and refuse it as another record."""
    work_kind = _taken(tmp_path)
    dry = _dry(work_kind, capsys)
    work_kind.crash_after = 1
    _confirm(work_kind, capsys, dry)
    other = {"task_id": TASK, "numbers": [9]}
    again = _dry(work_kind, capsys, other)
    assert again["finishing"] is True and (again["digest"], again["plan"]) == (dry["digest"], dry["plan"])
    code, out = _confirm(work_kind, capsys, again, other)
    assert code == ww.DONE and work_kind.written == [3, 4, 5] and work_kind.states[TASK][ww.WRITTEN] == dry["digest"]


def test_a_write_begun_holds_the_take_until_its_confirm_finishes(tmp_path, capsys) -> None:
    work_kind = _taken(tmp_path)
    dry = _dry(work_kind, capsys)
    work_kind.crash_after = 0
    _confirm(work_kind, capsys, dry)
    with pytest.raises(Refused, match="run its confirm again"):
        BINDING.held_by(work_kind._daemon_state(TASK))
    _confirm(work_kind, capsys, dry)
    BINDING.held_by(work_kind._daemon_state(TASK))  # finished: a release or an end may go on


def test_a_work_kind_whose_apply_ends_the_task_is_finished_by_the_same_confirm_after_a_crash(tmp_path, capsys) -> None:
    """A kind's apply may record the task delivered (its daemon state no longer the take's) and then die before
    ``written`` is saved: the same confirm finishes it, the kind's apply running once more, idempotently."""
    work_kind = _taken(tmp_path)
    dry = _dry(work_kind, capsys)
    real = WRITER.apply
    calls: list[int] = []

    def ends_then_dies(work_kind_: WorkKind, task_id: str, plan: dict[str, Any]) -> None:
        calls.append(1)
        real(work_kind_, task_id, plan)
        work_kind_._write_state(task_id, state="delivered")
        work_kind_.broker.rows[task_id] = {"state": "delivered", "reason": ""}
        if len(calls) == 1:
            raise OSError("killed after the delivered record")

    w = ww.Writer(**{**WRITER.__dict__, "apply": ends_then_dies})
    code = ww.run(
        work_kind,
        TASK,
        REC,
        w,
        dry_run=False,
        confirm=dry["digest"],
        by=ww.DOCUMENT_DELIVERABLES,
        plan_seen=dry["plan"],
    )
    assert code == ww.PARTWAY and ww.WRITTEN not in work_kind.states[TASK]
    code = ww.run(
        work_kind,
        TASK,
        REC,
        w,
        dry_run=False,
        confirm=dry["digest"],
        by=ww.DOCUMENT_DELIVERABLES,
        plan_seen=dry["plan"],
    )
    assert code == ww.DONE and len(calls) == 2 and work_kind.written == [3, 4, 5]
    assert work_kind.states[TASK][ww.WRITTEN] == dry["digest"]
    capsys.readouterr()


def test_a_read_that_fails_for_now_asks_for_the_same_command_again(tmp_path, capsys) -> None:
    work_kind = _taken(tmp_path)
    work_kind.seat_base = -1
    code, out = _run(work_kind, capsys, REC, dry_run=True, confirm=None)
    assert code == ww.PARTWAY and out["retry"] is True


def test_a_record_that_is_not_one_is_refused(tmp_path, capsys) -> None:
    work_kind = _taken(tmp_path)
    code, out = _run(work_kind, capsys, {"task_id": TASK}, dry_run=True, confirm=None)
    assert code == ww.REFUSED and "not a tally record" in out["refused"]
    code, out = _run(work_kind, capsys, REC, dry_run=True, confirm=None, by="someone")
    assert code == ww.REFUSED and "only the Document Deliverables System" in out["refused"]


READER = wp.Reader(
    binding=BINDING, read=lambda work_kind, task_id, env: {"base": work_kind.seat_base, "to": env["requester"]}
)


def _read(work_kind: WorkKind, capsys, by: str = ww.DOCUMENT_DELIVERABLES) -> tuple[int, dict[str, Any]]:
    code = wp.run(work_kind, TASK, READER, by=by)
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_the_plan_read_answers_a_waiting_or_taken_task_and_writes_nothing(tmp_path, capsys) -> None:
    for work_kind in (_waiting(tmp_path / "a"), _taken(tmp_path / "b")):
        before = json.dumps(work_kind.states, sort_keys=True)
        code, out = _read(work_kind, capsys)
        assert code == wp.DONE and out == {"ok": True, "task_id": TASK, "base": 100, "to": "staff@firm.test"}
        assert json.dumps(work_kind.states, sort_keys=True) == before and work_kind.written == []


def test_the_plan_read_refuses_a_task_the_seats_own_route_runs_or_that_ended(tmp_path, capsys) -> None:
    work_kind = _waiting(tmp_path)
    work_kind.broker.rows[TASK] = {"state": "delivered", "reason": ""}
    code, out = _read(work_kind, capsys)
    assert code == wp.REFUSED and out == {"ok": False, "refused": "not_waiting", "code": "not_waiting"}
    code, out = _read(_taken(tmp_path / "t"), capsys, by="someone")
    assert code == wp.REFUSED and out == {"ok": False, "refused": "bad_by", "code": "bad_by"}


@pytest.fixture(autouse=True)
def _dirs(tmp_path: Path) -> None:
    for d in ("a", "b", "t"):
        (tmp_path / d).mkdir(exist_ok=True)
