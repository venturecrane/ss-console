"""What is saved is answered: a task the firm's workspace took, its ending cut short at every step.

The ledger row ends first and the reply is asked for after it. A Machine stopped between the two left a saved list
that nobody was ever told of (2026-12-31: every retry was refused, and nothing asked again, since the workspace
reads the row and is done). Each test stops one ending before and after every write it makes, then lets only what
really runs next run: the workspace's own call again while the row is still running, the seat's own next look once
the row has ended. The result must be the uncut one's, once.

The real broker and the real work kind; every name, id and address is invented."""

from __future__ import annotations

import json
import shutil
import sqlite3
import threading
from contextlib import contextmanager

import pytest

from test_litigation_workspace import _types, _verdict, _waiting, seat  # noqa: F401 - pytest finds the fixture by name

from tasks import quiesce, smd_stop, task_lock, task_notes, workspace_take
from tasks.hand_delivery import Refused
from tasks.litigation import workspace_task as wj

BY = "workrunner"
BOOK = {"role": "workbook", "name": "Litigation status (Operator 0000AA).xlsx", "size": 2048, "sha256": "a" * 64}
DEADLINES = {**BOOK, "name": "Litigation deadlines 1-2-27 (Operator 0000AA).xlsx"}


def _saved(book: dict = BOOK, **more) -> dict:
    proof = {"readback": "confirmed", "files": [{"name": book["name"], "file_id": "f1", "size": book["size"],
             "sha256": book["sha256"]}], "review": "passed", "review_cents": 0}  # fmt: skip
    return {"verdict": "delivered", "stage": "report", "cents": 321, "matters_total": 3, "matters_reread": 1,
            "flags_new": 2, "folder_id": "folder-9", "files": [book], "proof": proof, **more}  # fmt: skip


MOVED = {"from": ["Pat Doe"], "to": "Dana Roe", "statuses": ["Open"], "cases_not_moved": ["2291"]}
#: Each ending the workspace records here: the report asked for, and its verdict (None: the allowance's hold).
ENDINGS = {
    "status list": ("status", _saved()),
    "deadlines": ("deadlines", _saved(DEADLINES, counts={"tasks_due": 4, "tasks_overdue": 1})),
    "discovery": ("discovery12", _saved(counts={"d12_declined": 2})),
    "reassignment": ("reassign", _saved(files=[], folder_id=None, counts={"cases_moved": 2}, reassign=MOVED)),
    "reassignment's question": ("reassign", {"verdict": "held", "stage": "list", "reason": "awaiting_go: 2 cases"}),
    "held": ("status", {"verdict": "held", "stage": "gates", "cents": 90, "reason": "gates_held: an invented rule"}),
    "failed": ("status", {"verdict": "failed", "stage": "report", "cents": 5, "reason": "stage_unfinished: report"}),
    "allowance": ("status", None),
}


class Cut(BaseException):
    """The Machine stopped there and then: no handler of its own runs."""


class Task:
    """One taken task, and the one act that ends it, which can be stopped before or after any of its writes."""

    def __init__(self, seat, tmp_path, monkeypatch, name: str) -> None:
        self.broker, self.lane, self.db = seat
        self.tmp, self.mp = tmp_path, monkeypatch
        self.report, self.verdict = ENDINGS[name]
        self.told: list[str] = []
        monkeypatch.setattr(task_notes, "_send_reply", self._reply)
        self.id = _waiting(seat)
        wj.take(self.lane, self.id, by=BY)
        env = self.lane.task_dir(self.id) / "envelope.json"
        env.write_text(json.dumps({**json.loads(env.read_text()), "report": self.report}))
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE litigation_tasks SET report=? WHERE id=?", (self.report, self.id))
        if self.verdict is None:
            monkeypatch.setattr(type(self.lane), "_allowance_reason", lambda *_a: "list_allowance: 2 of the 2 lists")

    def _reply(self, *_a) -> str:
        """The broker's fixed email, sent once whatever asks again."""
        self.told.append("asked")
        return "sent" if len(self.told) == 1 else "already_sent"

    def end(self, verdict: dict | None = None) -> None:
        if self.verdict is None:
            wj.allowance(self.lane, self.id, by=BY)
        else:
            wj.deliver(self.lane, self.id, _verdict(self.tmp, **(verdict or self.verdict)), by=BY)

    @contextmanager
    def steps(self, stop_at: int | None = None):
        """Each write of the act, and the points between them; stopped at the ``stop_at``-th point."""
        seen: list[str] = []

        def point(name: str) -> None:
            seen.append(name)
            if stop_at is not None and len(seen) > stop_at:
                raise Cut(name)

        def watched(name: str, real):
            def call(*a, **k):
                point(f"before {name}")
                got = real(*a, **k)
                point(f"after {name}")
                return got

            return call

        with self.mp.context() as m:
            m.setattr(self.lane.broker, "record", watched("record", self.lane.broker.record))
            m.setattr(self.lane, "_write_state", watched("state", self.lane._write_state))
            m.setattr(wj.verdict_mod, "write", watched("verdict", wj.verdict_mod.write))
            m.setattr(task_notes, "tell", watched("tell", task_notes.tell))
            m.setattr(smd_stop, "set_aside_queue_copy", watched("set aside", smd_stop.set_aside_queue_copy))
            yield seen

    def row(self) -> dict:
        return self.broker.litigation._db.read(self.id)

    def state(self) -> dict:
        return self.lane._daemon_state(self.id)

    def result(self) -> dict:
        """What the ending left: the row, the state and the reply asked for, and the queue."""
        st, row = self.state(), self.row()
        kept = ("state", "reason", "stage", "cents", "folder_id", "delivery_json", "counts_json", "matters_total")
        ended = [t for t in _types(self.db) if t == f"LITIGATION_TASK_{row['state'].upper()}"]
        return {
            "row": {k: row[k] for k in kept},
            "state": {k: st.get(k) for k in ("state", "reason", "finished_at", "wake")},
            "audit": len(ended),
            "queued": (self.lane.queue / f"{self.id}.json").exists(),
        }


def _uncut(seat, tmp_path, monkeypatch, name: str) -> tuple[dict, list[str]]:
    task = Task(seat, tmp_path, monkeypatch, name)
    with task.steps() as seen:
        task.end()
    got = json.loads(json.dumps(task.result()).replace(task.id, "ID"))
    return got, list(seen)


@pytest.mark.parametrize("name", sorted(ENDINGS))
def test_an_ending_cut_anywhere_is_the_uncut_one_once(seat, tmp_path, monkeypatch, name) -> None:
    want, points = _uncut(seat, tmp_path, monkeypatch, name)
    assert want["audit"] == 1 and want["queued"] is False
    assert bool(want["state"]["wake"]) is (name != "reassignment's question")  # the question is the broker's to send
    finished_by_the_seat = 0
    for n in range(len(points)):
        with sqlite3.connect(seat[2]) as conn:  # one task at a time: each cut its own seat's worth of rows
            conn.executescript("DELETE FROM litigation_tasks; DROP TRIGGER IF EXISTS audit_log_no_delete;")
            conn.execute("DELETE FROM audit_log")
        shutil.rmtree(seat[1].jobs)
        task = Task(seat, tmp_path, monkeypatch, name)
        with task.steps(n) as seen, pytest.raises(Cut):
            task.end()
        assert seen == points[: n + 1]
        if task.row()["state"] == "running":
            task.end()  # its row still runs: the workspace's program is started again and says it again
        elif task.state()["state"] == workspace_take.STATE:
            finished_by_the_seat += 1  # its row ended: nothing asks again but the seat's own look
        seat[1].claim_next()
        assert json.loads(json.dumps(task.result()).replace(task.id, "ID")) == want, points[n]
        if name == "reassignment's question":
            assert 1 <= len(task.told) <= 2  # asked for again at most: the broker sends it once
        # The reply goes; whatever comes later asks for no second one.
        if want["state"]["wake"]:
            seat[1]._write_state(task.id, wake={"pending": False, "attempts": 1})
        told = len(task.told)
        seat[1].claim_next()
        with pytest.raises((wj.Already, Refused)):
            task.end()
        assert not (task.state().get("wake") or {}).get("pending") and len(task.told) == told
        assert task.result()["audit"] == 1
    assert finished_by_the_seat  # or the test above proved nothing of the seat's own finish


@pytest.fixture
def cut(seat, tmp_path, monkeypatch):
    """A saved list cut between its row and its state."""
    task = Task(seat, tmp_path, monkeypatch, "status list")
    with task.steps(4) as seen, pytest.raises(Cut):
        task.end()
    assert seen[-2:] == ["after record", "before state"] and task.row()["state"] == "delivered"
    return task


def test_the_workspaces_own_retry_finishes_the_same_files_and_refuses_any_other(cut) -> None:
    for other in (
        _saved({**BOOK, "sha256": "b" * 64}),
        _saved({**BOOK, "name": "Another.xlsx"}),
        _saved(folder_id="folder-other"),
        _saved(files=[]),
        {"verdict": "failed", "stage": "report", "reason": "stage_unfinished: report"},
    ):
        with pytest.raises(Refused, match="already"):
            cut.end(other)
        assert cut.state()["state"] == workspace_take.STATE and "wake" not in cut.state()
    cut.end()
    assert cut.state()["state"] == "delivered" and cut.state()["wake"]["pending"] is True
    assert cut.result()["audit"] == 1 and cut.result()["queued"] is False
    with pytest.raises(wj.Already):
        cut.end()


def test_the_seat_never_finishes_beside_the_act_that_ends_it_and_still_does_after_it_dies(cut) -> None:
    """The look that found the task being written set its queue copy aside; the act then died. The task is found by
    its own folder, so it is finished all the same."""
    held = threading.Event(), threading.Event()

    def ending() -> None:
        with task_lock.held(cut.lane.task_dir(cut.id)):
            held[0].set()
            held[1].wait(10)

    other = threading.Thread(target=ending)
    other.start()
    assert held[0].wait(10)
    try:
        assert cut.lane.claim_next() is None
        assert "wake" not in cut.state() and cut.result()["queued"] is False
    finally:
        held[1].set()
        other.join()
    cut.lane.claim_next()
    assert cut.state()["wake"]["pending"] is True


def test_nothing_is_finished_while_a_release_waits_or_once_smd_stopped_it(cut, monkeypatch) -> None:
    with monkeypatch.context() as m:
        m.setattr(quiesce, "active", lambda _d: True)
        cut.lane.claim_next()
        assert "wake" not in cut.state()
    with monkeypatch.context() as m:
        m.setattr(smd_stop, "read", lambda _jd: {"by": "someone"})
        workspace_take.finish_ended(cut.lane)
        assert "wake" not in cut.state()


def test_a_running_task_is_left_to_the_workspace(seat, tmp_path, monkeypatch) -> None:
    task = Task(seat, tmp_path, monkeypatch, "status list")
    before = task.state()
    workspace_take.finish_ended(seat[1])
    assert task.state() == before and task.row()["state"] == "running"


def test_one_that_cannot_be_finished_now_keeps_no_other_waiting(cut, monkeypatch) -> None:
    real = cut.lane.broker.status

    def status(job):
        if job == "0-bad":
            raise ValueError("a row that does not read")
        return real(job)

    monkeypatch.setattr(cut.lane.broker, "status", status)
    (cut.lane.jobs / "0-bad").mkdir()
    (cut.lane.jobs / "0-bad" / "daemon.json").write_text(json.dumps({"state": workspace_take.STATE}))
    cut.lane.claim_next()
    assert cut.state()["wake"]["pending"] is True
