"""A chronology the firm's workspace delivers, its confirm stopped at every write: answered once all the same.

The delivery was asked for once more at once and never again, so a Machine down past both asks left a filed
chronology nobody was told of. The real broker, ledger and lane (``lifecycle_matrix``); every name is invented."""

from __future__ import annotations

import json
from typing import Any

import pytest

import test_medchron_deliver_workrunner as wr
from lifecycle_matrix import _envelope, build, teardown

from tasks import smd_stop, task_lock, workspace_take
from document_deliverables.seat.wire.broker_client import BrokerError
from tasks.medchron import deliver_by_smd as dbs
from tasks.medchron import allowance, workspace_task
from tasks.proof import watch

BY = dbs.DOCUMENT_DELIVERABLES
ONE = wr._rec(covered={"covered": ["d1", "d2"], "uncovered": [], "pulled": 2})


class Cut(BaseException):
    """The Machine stopped there and then."""


@pytest.fixture
def life(tmp_path, monkeypatch, real_work_kind_gate):
    got, server = build(tmp_path, monkeypatch)
    monkeypatch.setattr(dbs.workspace_delivery, "gate", lambda *_a, **_k: {"email": "the Operator WILL email"})
    try:
        with server as port:
            got.run.build(port)
            yield got
    finally:
        teardown(got)


@pytest.fixture
def ago(monkeypatch) -> dict[str, float]:
    """How long ago every row ended, in seconds (the broker's clock is frozen here)."""
    at = {"s": 60.0}
    monkeypatch.setattr(workspace_take, "_ended_s_ago", lambda _row: at["s"])
    return at


class Task:
    def __init__(self, life: Any, mp: Any, n: int, rec: dict[str, Any], update: bool) -> None:
        self.life, self.mp, self.rec, self.update = life, mp, rec, update
        self.work_kind = life.work_kind
        env = _envelope(f"2026-PI-{n}", f"m-{n}")
        if update:
            env = {**env, "update": {"into": "delivered_chronology", "chronology_file_id": "file-new"}}
        self.id = life.run.broker.medchron._db.submit(env, remaining=40)
        workspace_take.take(self.work_kind, self.id, by=BY, b=workspace_task.BINDING)
        self.n = n

    def confirm(self) -> None:
        dbs.apply(self.work_kind, dbs.plan(self.work_kind, self.id, self.rec, update=self.update, notify=True, by=BY))

    def cut(self, stop_at: int | None = None) -> list[str]:
        seen: list[str] = []

        def point(name: str) -> None:
            seen.append(name)
            if stop_at is not None and len(seen) > stop_at:
                raise Cut(name)

        def watched(name: str, real: Any, when: Any = lambda *_a: True) -> Any:
            def call(*a: Any, **k: Any) -> Any:
                if not when(*a):
                    return real(*a, **k)
                point(f"before {name}")
                got = real(*a, **k)
                point(f"after {name}")
                return got

            return call

        broker = self.work_kind.broker
        with self.mp.context() as m:
            m.setattr(broker, "record", watched("record", broker.record))
            proof = watched("proof", broker._request, lambda ask, *_a: ask.get("action") == "delivery_proof_record")
            m.setattr(broker, "_request", proof)
            m.setattr(self.work_kind, "_write_state", watched("state", self.work_kind._write_state))
            m.setattr(smd_stop, "set_aside_queue_copy", watched("set aside", smd_stop.set_aside_queue_copy))
            if stop_at is None:
                self.confirm()
            else:
                with pytest.raises(Cut):
                    self.confirm()
        return seen

    def row(self) -> dict[str, Any]:
        return self.life.run.broker.medchron._db.read(self.id)

    def state(self) -> dict[str, Any]:
        return self.work_kind._daemon_state(self.id)

    def result(self) -> dict[str, Any]:
        row, st = self.row(), self.state()
        got = {
            "row": {k: row[k] for k in ("state", "reason", "pages", "cents", "folder_id", "delivery_json")},
            "state": {k: st.get(k) for k in ("state", "reason", "delivered_by", "wake")},
            "ended": bool(st.get("finished_at")),
            "queued": (self.work_kind.queue / f"{self.id}.json").exists(),
        }
        return json.loads(json.dumps(got).replace(self.id, "ID").replace(f"-{self.n}", "-N"))


@pytest.mark.parametrize(("rec", "update"), [(ONE, False), (ONE, True)])
def test_a_confirm_cut_anywhere_is_the_uncut_one_once(life, monkeypatch, ago, rec, update):
    task = Task(life, monkeypatch, 200, rec, update)
    points, want = task.cut(), task.result()
    assert want["state"]["wake"]["pending"] is True and want["ended"] and not want["queued"]
    by_the_seat = 0
    for n in range(len(points)):
        task = Task(life, monkeypatch, 201 + n, rec, update)
        task.cut(n)
        if task.row()["state"] == "running":
            task.confirm()
        elif task.state()["state"] == workspace_take.STATE:
            by_the_seat += 1
        task.work_kind.claim_next()
        assert task.result() == want, points[n]
        # The reply goes; neither the workspace's confirm run again nor a later look asks for a second one.
        task.work_kind._write_state(task.id, wake={"pending": False, "attempts": 1})
        task.confirm()
        task.work_kind.claim_next()
        assert task.state()["wake"] == {"pending": False, "attempts": 1}
    assert by_the_seat


def test_one_that_ended_long_ago_is_smds_to_answer(life, monkeypatch, ago):
    task = Task(life, monkeypatch, 300, ONE, False)
    points = task.cut()
    task = Task(life, monkeypatch, 301, ONE, False)
    task.cut(points.index("after record"))
    ago["s"] = 60 * 86400.0
    for _ in range(3):
        task.work_kind.claim_next()
    st = task.state()
    assert (st["state"], st["reason"], st.get("wake")) == ("delivered", workspace_take.LATE, None)


@pytest.mark.parametrize("replied", [False, True])
def test_smd_is_told_of_a_late_one_only_when_its_reply_did_not_go(life, monkeypatch, ago, replied):
    points = Task(life, monkeypatch, 310, ONE, False).cut()
    task = Task(life, monkeypatch, 311, ONE, False)
    task.cut(points.index("after record"))
    if replied:
        assert life.run.broker.medchron._db.mark_replied(task.id)
    told: list[str] = []
    real = watch.alert
    monkeypatch.setattr(watch, "alert", lambda *a, **k: told.append(a[2]) or real(*a, **k))
    ago["s"] = 60 * 86400.0
    task.work_kind.claim_next()
    task.work_kind.claim_next()
    assert told == ([] if replied else ["wake_lost"])
    assert (task.state()["state"], task.state().get("wake")) == ("delivered", None)


def test_a_confirm_beside_the_seats_look_asks_for_one_reply(life, monkeypatch, ago):
    """The look finished it, and its reply went, between the confirm's own plan and its writes."""
    task = Task(life, monkeypatch, 400, ONE, False)
    points = task.cut()
    task = Task(life, monkeypatch, 401, ONE, False)
    task.cut(points.index("after record"))
    again = dbs.plan(task.work_kind, task.id, ONE, update=False, notify=True, by=BY)
    task.work_kind.claim_next()
    task.work_kind._write_state(task.id, wake={"pending": False, "attempts": 1})
    dbs.apply(task.work_kind, again)
    assert task.state()["wake"] == {"pending": False, "attempts": 1}


def test_one_ended_since_it_was_planned_is_not_recorded_delivered(life, monkeypatch, ago):
    task = Task(life, monkeypatch, 450, ONE, False)
    planned = dbs.plan(task.work_kind, task.id, ONE, update=False, notify=True, by=BY)
    workspace_take.end(task.work_kind, task.id, by=BY, code="agent_no_result", b=workspace_task.BINDING)
    with pytest.raises(BrokerError, match="since this was planned"):
        dbs.apply(task.work_kind, planned)
    assert task.row()["state"] == "failed" and task.state()["reason"] == "agent_no_result"


@pytest.mark.parametrize("ended", ["the workspace gave up", "SMD declined the pages"])
def test_one_that_failed_is_closed_with_nobody_woken(life, monkeypatch, ago, ended):
    task = Task(life, monkeypatch, 460, ONE, False)
    reason = f"agent_no_result{workspace_take.COULD_NOT}" if ended.startswith("the") else allowance.DECLINED_REASON
    task.work_kind.broker.record(task.id, "failed", {"reason": reason})
    task.work_kind.claim_next()
    st = task.state()
    assert st["state"] == "failed" and st["finished_at"] and "wake" not in st
    assert st["reason"] == reason.removesuffix(workspace_take.COULD_NOT) and not task.result()["queued"]


def test_the_confirm_writes_under_the_tasks_lock(life, monkeypatch, ago):
    task = Task(life, monkeypatch, 500, ONE, False)
    real, looked = task.work_kind.broker.record, []

    def record(*a: Any) -> Any:
        looked.append(task_lock.os.path.realpath(task.work_kind.task_dir(task.id)) in task_lock._held.depth)
        return real(*a)

    monkeypatch.setattr(task.work_kind.broker, "record", record)
    task.confirm()
    assert looked == [True]
