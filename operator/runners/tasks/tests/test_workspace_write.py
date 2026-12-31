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

JOB = "01HZZZZZZZZZZZZZZZZZZZZZZZ"
BINDING = wt.Binding(noun="tally", waiting="queued", marker_max=40, debit_now=False, busy=ww.busy)


class Broker:
    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}

    def status(self, job_id: str) -> dict[str, Any] | None:
        return self.rows.get(job_id)


class Lane:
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

    def _daemon_state(self, job_id: str) -> dict[str, Any]:
        return dict(self.states.get(job_id, {}))

    def _write_state(self, job_id: str, **kw: Any) -> None:
        self.states.setdefault(job_id, {}).update(kw)

    def task_dir(self, job_id: str) -> Path:
        return self.run_dir / "jobs" / job_id


def _parse(rec: Any, job_id: str, env: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(rec, dict) or rec.get("job_id") != job_id or not isinstance(rec.get("numbers"), list):
        raise ValueError("not a tally record")
    return {"numbers": [int(n) for n in rec["numbers"]]}


def _plan(lane: Lane, job_id: str, env: dict[str, Any], fields: dict[str, Any], scratch: Path) -> dict[str, Any]:
    lane.plans += 1
    if lane.seat_base < 0:
        raise ww.Transient("the seat answered 503")
    return {"base": lane.seat_base, "adds": fields["numbers"]}


def _apply(lane: Lane, job_id: str, plan: dict[str, Any]) -> None:
    done = int(lane._daemon_state(job_id).get("adds_done") or 0)
    for i, n in enumerate(plan["adds"]):
        if i < done:
            continue  # saved before: never written twice
        if lane.crash_after is not None and i == lane.crash_after:
            lane.crash_after = None
            raise OSError("the volume answered EIO")
        lane.written.append(n)
        lane._write_state(job_id, adds_done=i + 1)


WRITER = ww.Writer(
    binding=BINDING,
    parse=_parse,
    digest=lambda env, f: ww.hand_delivery.digest({"to": env.get("requester"), **f}),
    plan=_plan,
    apply=_apply,
    shown=lambda p: {"adds": len(p["adds"])},
    verb="tally",
)


def _waiting(tmp_path: Path) -> Lane:
    lane = Lane(tmp_path)
    (lane.queue / f"{JOB}.json").write_text(json.dumps({"requester": "staff@firm.test"}))
    lane.broker.rows[JOB] = {"state": "queued", "reason": "task_for_workspace: tally"}
    return lane


def _taken(tmp_path: Path) -> Lane:
    lane = _waiting(tmp_path)
    lane.states[JOB] = {"state": ww.DOCUMENT_DELIVERABLES, "taken_by": ww.DOCUMENT_DELIVERABLES, "claimed": False}
    lane.broker.rows[JOB] = {"state": "running", "reason": "workrunner: taken by the firm's workspace (tally)"}
    return lane


def _run(lane: Lane, capsys, rec: Any, **kw: Any) -> tuple[int, dict[str, Any]]:
    kw.setdefault("by", ww.DOCUMENT_DELIVERABLES)
    code = ww.run(lane, JOB, rec, WRITER, **kw)
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


REC = {"job_id": JOB, "numbers": [3, 4, 5]}


def _dry(lane: Lane, capsys, rec: Any = REC) -> dict[str, Any]:
    code, out = _run(lane, capsys, rec, dry_run=True, confirm=None)
    assert code == ww.DONE, out
    return out


def _confirm(lane: Lane, capsys, dry: dict[str, Any], rec: Any = REC) -> tuple[int, dict[str, Any]]:
    return _run(lane, capsys, rec, dry_run=False, confirm=dry["digest"], plan_seen=dry["plan"])


def test_a_dry_run_reads_a_waiting_task_and_writes_nothing(tmp_path, capsys) -> None:
    lane = _waiting(tmp_path)
    out = _dry(lane, capsys)
    assert out["dry_run"] is True and out["adds"] == 3 and out["digest"] and out["plan"]
    assert lane.written == [] and lane.states == {}


def test_a_dry_run_is_refused_for_a_task_the_seats_own_route_claimed(tmp_path, capsys) -> None:
    lane = _waiting(tmp_path)
    lane.states[JOB] = {"claimed": True}
    lane.broker.rows[JOB] = {"state": "running", "reason": ""}
    code, out = _run(lane, capsys, REC, dry_run=True, confirm=None)
    assert code == ww.REFUSED and "only a waiting job" in out["refused"]


def test_a_live_write_needs_the_open_take(tmp_path, capsys) -> None:
    lane = _waiting(tmp_path)
    dry = _dry(lane, capsys)
    code, out = _confirm(lane, capsys, dry)
    assert code == ww.REFUSED and "not taken" in out["refused"] and lane.written == []


def test_a_confirm_writes_once_and_a_repeat_writes_nothing(tmp_path, capsys) -> None:
    lane = _taken(tmp_path)
    dry = _dry(lane, capsys)
    code, out = _confirm(lane, capsys, dry)
    assert code == ww.DONE and out["ok"] is True and lane.written == [3, 4, 5]
    code, out = _confirm(lane, capsys, dry)
    assert code == ww.DONE and out["already"] is True and lane.written == [3, 4, 5]


def test_a_confirm_of_another_digest_or_plan_writes_nothing(tmp_path, capsys) -> None:
    lane = _taken(tmp_path)
    dry = _dry(lane, capsys)
    code, out = _run(lane, capsys, REC, dry_run=False, confirm="0" * 16, plan_seen=dry["plan"])
    assert code == ww.REFUSED and "digest" in out["refused"]
    lane.seat_base = 101  # the seat moved between the checked dry run and the confirm
    code, out = _confirm(lane, capsys, dry)
    assert code == ww.CHANGED and out["changed"] is True and lane.written == [] and ww.WRITING not in lane.states[JOB]


def test_the_plan_is_saved_before_the_first_write_and_a_crash_is_finished_never_doubled(tmp_path, capsys) -> None:
    lane = _taken(tmp_path)
    dry = _dry(lane, capsys)
    lane.crash_after = 1
    code, out = _confirm(lane, capsys, dry)
    assert code == ww.PARTWAY and lane.written == [3]
    assert lane.states[JOB][ww.WRITING]["digest"] == dry["digest"] and ww.WRITTEN not in lane.states[JOB]
    plans = lane.plans
    lane.seat_base = 999  # the seat moved after the first write: the saved plan, not a new read, finishes it
    code, out = _confirm(lane, capsys, dry)
    assert code == ww.DONE and lane.written == [3, 4, 5] and lane.plans == plans


def test_one_record_per_task_once_a_write_began(tmp_path, capsys) -> None:
    lane = _taken(tmp_path)
    dry = _dry(lane, capsys)
    lane.crash_after = 1
    _confirm(lane, capsys, dry)
    other = {"job_id": JOB, "numbers": [9]}
    code, out = _run(lane, capsys, other, dry_run=False, confirm="x", plan_seen="y")
    assert code == ww.REFUSED and "another record" in out["refused"] and lane.written == [3]


def test_a_write_begun_is_finished_from_its_saved_plan_keyed_by_the_task_alone(tmp_path, capsys) -> None:
    """Review item 8 (2026-12-09). FALSIFIER: read the record handed in and refuse it as another record."""
    lane = _taken(tmp_path)
    dry = _dry(lane, capsys)
    lane.crash_after = 1
    _confirm(lane, capsys, dry)
    other = {"job_id": JOB, "numbers": [9]}
    again = _dry(lane, capsys, other)
    assert again["finishing"] is True and (again["digest"], again["plan"]) == (dry["digest"], dry["plan"])
    code, out = _confirm(lane, capsys, again, other)
    assert code == ww.DONE and lane.written == [3, 4, 5] and lane.states[JOB][ww.WRITTEN] == dry["digest"]


def test_a_write_begun_holds_the_take_until_its_confirm_finishes(tmp_path, capsys) -> None:
    lane = _taken(tmp_path)
    dry = _dry(lane, capsys)
    lane.crash_after = 0
    _confirm(lane, capsys, dry)
    with pytest.raises(Refused, match="run its confirm again"):
        BINDING.held_by(lane._daemon_state(JOB))
    _confirm(lane, capsys, dry)
    BINDING.held_by(lane._daemon_state(JOB))  # finished: a release or an end may go on


def test_a_work_kind_whose_apply_ends_the_task_is_finished_by_the_same_confirm_after_a_crash(tmp_path, capsys) -> None:
    """A kind's apply may record the task delivered (its daemon state no longer the take's) and then die before
    ``written`` is saved: the same confirm finishes it, the kind's apply running once more, idempotently."""
    lane = _taken(tmp_path)
    dry = _dry(lane, capsys)
    real = WRITER.apply
    calls: list[int] = []

    def ends_then_dies(work_kind_: Lane, job_id: str, plan: dict[str, Any]) -> None:
        calls.append(1)
        real(work_kind_, job_id, plan)
        work_kind_._write_state(job_id, state="delivered")
        work_kind_.broker.rows[job_id] = {"state": "delivered", "reason": ""}
        if len(calls) == 1:
            raise OSError("killed after the delivered record")

    w = ww.Writer(**{**WRITER.__dict__, "apply": ends_then_dies})
    code = ww.run(
        lane, JOB, REC, w, dry_run=False, confirm=dry["digest"], by=ww.DOCUMENT_DELIVERABLES, plan_seen=dry["plan"]
    )
    assert code == ww.PARTWAY and ww.WRITTEN not in lane.states[JOB]
    code = ww.run(
        lane, JOB, REC, w, dry_run=False, confirm=dry["digest"], by=ww.DOCUMENT_DELIVERABLES, plan_seen=dry["plan"]
    )
    assert code == ww.DONE and len(calls) == 2 and lane.written == [3, 4, 5]
    assert lane.states[JOB][ww.WRITTEN] == dry["digest"]
    capsys.readouterr()


def test_a_read_that_fails_for_now_asks_for_the_same_command_again(tmp_path, capsys) -> None:
    lane = _taken(tmp_path)
    lane.seat_base = -1
    code, out = _run(lane, capsys, REC, dry_run=True, confirm=None)
    assert code == ww.PARTWAY and out["retry"] is True


def test_a_record_that_is_not_one_is_refused(tmp_path, capsys) -> None:
    lane = _taken(tmp_path)
    code, out = _run(lane, capsys, {"job_id": JOB}, dry_run=True, confirm=None)
    assert code == ww.REFUSED and "not a tally record" in out["refused"]
    code, out = _run(lane, capsys, REC, dry_run=True, confirm=None, by="someone")
    assert code == ww.REFUSED and "only the Document Deliverables System" in out["refused"]


READER = wp.Reader(binding=BINDING, read=lambda lane, job_id, env: {"base": lane.seat_base, "to": env["requester"]})


def _read(lane: Lane, capsys, by: str = ww.DOCUMENT_DELIVERABLES) -> tuple[int, dict[str, Any]]:
    code = wp.run(lane, JOB, READER, by=by)
    return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])


def test_the_plan_read_answers_a_waiting_or_taken_task_and_writes_nothing(tmp_path, capsys) -> None:
    for lane in (_waiting(tmp_path / "a"), _taken(tmp_path / "b")):
        before = json.dumps(lane.states, sort_keys=True)
        code, out = _read(lane, capsys)
        assert code == wp.DONE and out == {"ok": True, "job_id": JOB, "base": 100, "to": "staff@firm.test"}
        assert json.dumps(lane.states, sort_keys=True) == before and lane.written == []


def test_the_plan_read_refuses_a_task_the_seats_own_route_runs_or_that_ended(tmp_path, capsys) -> None:
    lane = _waiting(tmp_path)
    lane.broker.rows[JOB] = {"state": "delivered", "reason": ""}
    code, out = _read(lane, capsys)
    assert code == wp.REFUSED and out == {"ok": False, "refused": "not_waiting", "code": "not_waiting"}
    code, out = _read(_taken(tmp_path / "t"), capsys, by="someone")
    assert code == wp.REFUSED and out == {"ok": False, "refused": "bad_by", "code": "bad_by"}


@pytest.fixture(autouse=True)
def _dirs(tmp_path: Path) -> None:
    for d in ("a", "b", "t"):
        (tmp_path / d).mkdir(exist_ok=True)
