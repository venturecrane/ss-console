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
from datetime import datetime, timedelta, timezone

import pytest

from test_litigation_workspace import _Client, _types, _verdict, _waiting, seat  # noqa: F401 - pytest finds the fixture by name

from tasks import knowledge, quiesce, smd_stop, task_lock, task_notes, task_state, workspace_take
from document_deliverables.seat.wire.broker_client import BrokerError
from tasks.hand_delivery import Refused
from tasks.litigation import workspace_task as wj
from workspace_broker import litigation_asks, litigation_ledger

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
        self.broker, self.work_kind, self.db = seat
        self.tmp, self.mp = tmp_path, monkeypatch
        self.report, self.verdict = ENDINGS[name]
        self.told: list[str] = []
        monkeypatch.setattr(task_notes, "_send_reply", self._reply)
        monkeypatch.setattr(knowledge, "for_email", lambda work, person: f"- kept for {person}'s {work} emails")
        self.id = _waiting(seat)
        workspace_take.take(self.work_kind, self.id, by=BY, b=wj.BINDING)
        env = self.work_kind.task_dir(self.id) / "envelope.json"
        env.write_text(json.dumps({**json.loads(env.read_text()), "report": self.report}))
        with sqlite3.connect(self.db) as conn:
            conn.execute("UPDATE litigation_tasks SET report=? WHERE id=?", (self.report, self.id))
        if self.verdict is None:
            monkeypatch.setattr(
                type(self.work_kind), "_allowance_reason", lambda *_a: "list_allowance: 2 of the 2 lists"
            )

    def _reply(self, *_a) -> str:
        """The broker's fixed email, sent once whatever asks again."""
        self.told.append("asked")
        return "sent" if len(self.told) == 1 else "already_sent"

    def end(self, verdict: dict | None = None) -> None:
        if self.verdict is None:
            wj.allowance(self.work_kind, self.id, by=BY)
        else:
            wj.deliver(self.work_kind, self.id, _verdict(self.tmp, **(verdict or self.verdict)), by=BY)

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
            m.setattr(self.work_kind.broker, "record", watched("record", self.work_kind.broker.record))
            m.setattr(self.work_kind, "_write_state", watched("state", self.work_kind._write_state))
            m.setattr(wj.verdict_mod, "write", watched("verdict", wj.verdict_mod.write))
            m.setattr(task_notes, "tell", watched("tell", task_notes.tell))
            m.setattr(smd_stop, "set_aside_queue_copy", watched("set aside", smd_stop.set_aside_queue_copy))
            yield seen

    def row(self) -> dict:
        return self.broker.litigation._db.read(self.id)

    def state(self) -> dict:
        return self.work_kind._daemon_state(self.id)

    def result(self) -> dict:
        """What the ending left: the row, the state and the reply asked for, and the queue."""
        st, row = self.state(), self.row()
        kept = ("state", "reason", "stage", "cents", "folder_id", "delivery_json", "counts_json", "matters_total")
        ended = [t for t in _types(self.db) if t == f"LITIGATION_TASK_{row['state'].upper()}"]
        return {
            "row": {k: row[k] for k in kept},
            "state": {k: st.get(k) for k in ("state", "reason", "finished_at", "wake")},
            "audit": len(ended),
            "queued": (self.work_kind.queue / f"{self.id}.json").exists(),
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
    kept = "- kept for" in ((want["state"]["wake"] or {}).get("task") or "")
    assert kept is (want["row"]["state"] == "delivered")  # so a cut one is worded as the person asked, too
    assert bool(want["state"]["wake"]) is (name != "reassignment's question")  # the question is the broker's to send
    finished_by_the_seat = 0
    for n in range(len(points)):
        with sqlite3.connect(seat[2]) as conn:  # one task at a time: each cut its own seat's worth of rows
            conn.executescript("DELETE FROM litigation_tasks; DROP TRIGGER IF EXISTS audit_log_no_delete;")
            conn.execute("DELETE FROM audit_log")
        shutil.rmtree(seat[1].tasks)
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
        with task_lock.held(cut.work_kind.task_dir(cut.id)):
            held[0].set()
            held[1].wait(10)

    other = threading.Thread(target=ending)
    other.start()
    assert held[0].wait(10)
    try:
        assert cut.work_kind.claim_next() is None
        assert "wake" not in cut.state() and cut.result()["queued"] is False
    finally:
        held[1].set()
        other.join()
    cut.work_kind.claim_next()
    assert cut.state()["wake"]["pending"] is True


def test_nothing_is_finished_while_a_release_waits_or_once_smd_stopped_it(cut, monkeypatch) -> None:
    with monkeypatch.context() as m:
        m.setattr(quiesce, "active", lambda _d: True)
        cut.work_kind.claim_next()
        assert "wake" not in cut.state()
    with monkeypatch.context() as m:
        m.setattr(smd_stop, "read", lambda _jd: {"by": "someone"})
        workspace_take.finish_ended(cut.work_kind)
        assert "wake" not in cut.state()


def test_a_running_task_is_left_to_the_workspace(seat, tmp_path, monkeypatch) -> None:
    task = Task(seat, tmp_path, monkeypatch, "status list")
    before = task.state()
    workspace_take.finish_ended(seat[1])
    assert task.state() == before and task.row()["state"] == "running"


def test_one_that_cannot_be_finished_now_keeps_no_other_waiting(cut, monkeypatch) -> None:
    real = cut.work_kind.broker.status

    def status(task_id):
        if task_id == "0-bad":
            raise ValueError("a row that does not read")
        return real(task_id)

    monkeypatch.setattr(cut.work_kind.broker, "status", status)
    (cut.work_kind.tasks / "0-bad").mkdir()
    (cut.work_kind.tasks / "0-bad" / "daemon.json").write_text(json.dumps({"state": workspace_take.STATE}))
    cut.work_kind.claim_next()
    assert cut.state()["wake"]["pending"] is True


# ---- the bound: late, it is SMD's -----------------------------------------------


def _aged(db, task_id: str, **ago) -> str:
    at = (datetime.now(timezone.utc) - timedelta(**ago)).strftime("%Y-%m-%dT%H:%M:%SZ")
    with sqlite3.connect(db) as conn:
        conn.execute("UPDATE litigation_tasks SET updated_at=? WHERE id=?", (at, task_id))
    return at


@pytest.fixture
def pages(monkeypatch) -> list[dict]:
    """Every page SMD was sent of a reply that never went."""
    sent, real = [], _Client._request

    def request(self, req):
        if req.get("code") == "wake_lost":
            sent.append(req)
        return real(self, req)

    monkeypatch.setattr(_Client, "_request", request)
    return sent


@pytest.mark.parametrize("name", ["status list", "reassignment", "held", "failed", "allowance"])
@pytest.mark.parametrize("by", ["the seat's look", "the workspace's retry"])
def test_an_old_ending_asks_for_no_reply_and_smd_is_told_once(seat, tmp_path, monkeypatch, pages, name, by) -> None:
    task = Task(seat, tmp_path, monkeypatch, name)
    with pytest.raises(Cut), task.steps() as seen:
        real = task.work_kind._write_state

        def killed(task_id, **fields):
            if "finished_at" in fields:
                raise Cut
            return real(task_id, **fields)

        monkeypatch.setattr(task.work_kind, "_write_state", killed)
        task.end()
    assert seen
    monkeypatch.setattr(task.work_kind, "_write_state", real)
    at, told = _aged(seat[2], task.id, days=21), len(task.told)
    if by == "the workspace's retry" and task.verdict is not None:
        task.end()
    for _ in range(3):
        task.work_kind.claim_next()
    st = task.state()
    assert (st["state"], st["reason"], st.get("wake")) == (task.row()["state"], workspace_take.LATE, None)
    assert st["finished_at"] and task.result()["queued"] is False and len(task.told) == told
    assert task.row()["updated_at"] == at
    (page,) = pages
    assert "sent no reply" in page["detail"]
    if name == "status list":
        assert BOOK["name"] in page["detail"]


def test_the_bound_is_one_day_from_the_rows_own_end(cut, pages) -> None:
    _aged(cut.db, cut.id, hours=23)
    cut.work_kind.claim_next()
    assert cut.state()["wake"]["pending"] is True and pages == []


def test_it_stays_open_until_smd_could_be_told(cut, monkeypatch, pages) -> None:
    from tasks.proof import watch

    _aged(cut.db, cut.id, hours=25)

    class Away:
        def _request(self, _ask):
            raise BrokerError("away")

    with monkeypatch.context() as m:
        m.setattr(watch, "_client", lambda _d: Away())
        cut.work_kind.claim_next()
    assert cut.state()["state"] == workspace_take.STATE and "wake" not in cut.state()
    cut.work_kind.claim_next()
    assert cut.state()["reason"] == workspace_take.LATE and len(pages) == 1


def test_finishing_a_task_leaves_the_time_its_row_ended(cut) -> None:
    """That time is what says whether a person has answered since. A row recorded with the take's reason on it."""
    with sqlite3.connect(cut.db) as conn:
        conn.execute("UPDATE litigation_tasks SET reason='workrunner: taken' WHERE id=?", (cut.id,))
    at = _aged(cut.db, cut.id, hours=5)
    cut.work_kind.claim_next()
    assert cut.state()["wake"]["pending"] is True
    assert (cut.row()["updated_at"], cut.row()["reason"] or "") == (at, "")


@pytest.mark.parametrize("name", ["status list", "allowance"])
def test_an_ending_the_broker_refused_is_said_again_not_lost(seat, tmp_path, monkeypatch, name) -> None:
    task = Task(seat, tmp_path, monkeypatch, name)
    ended = "held" if name == "allowance" else "delivered"
    real = task.work_kind.broker.record

    def refused(task_id, state, fields):
        if state == ended:
            raise BrokerError("the broker is away")
        return real(task_id, state, fields)

    with monkeypatch.context() as m:
        m.setattr(task.work_kind.broker, "record", refused)
        with pytest.raises(BrokerError):
            task.end()
        workspace_take.finish_ended(task.work_kind)
    assert task.state()["state"] == workspace_take.STATE and "wake" not in task.state()
    task.end()
    assert (task.row()["state"], task.state()["wake"]["pending"]) == (ended, True)


@pytest.mark.parametrize("bad", [b"{", b"[]", b"", b"null", b"\xff\xfe{", b'"delivered"'])
def test_a_state_file_that_does_not_read_stops_no_other_task(cut, pages, bad) -> None:
    folder = cut.work_kind.tasks / "00BAD"
    folder.mkdir()
    (folder / task_state.NAME).write_bytes(bad)
    for asked in ([], [cut.id]):
        cut.work_kind.wipe_expired()
        assert cut.work_kind._wakes_pending() == asked and cut.work_kind._in_progress() == []
        cut.work_kind.claim_next()
    assert cut.state()["wake"]["pending"] is True
    assert (folder / task_state.NAME).read_bytes() == bad  # left as it is, for a person
    assert [p["task_id"] for p in pages] == ["00BAD"]


def test_a_queued_task_whose_state_does_not_read_is_never_run(seat) -> None:
    task = _waiting(seat)
    seat[1].task_dir(task).mkdir(parents=True, exist_ok=True)
    (seat[1].task_dir(task) / task_state.NAME).write_text("{")
    assert seat[1].claim_next() is None and (seat[1].queue / f"{task}.json").exists()


def test_a_state_file_is_written_whole_or_not_at_all(cut, monkeypatch) -> None:
    before = cut.state()

    def dies(*_a, **_k):
        raise Cut

    with monkeypatch.context() as m, pytest.raises(Cut):
        m.setattr(task_state.Path, "replace", dies)
        cut.work_kind._write_state(cut.id, state="delivered")
    assert cut.state() == before
    cut.work_kind._write_state(cut.id, probe=1)
    assert cut.state() == {**before, "probe": 1}


@pytest.mark.parametrize("fails", ["the read", "the file"])
def test_a_state_that_does_not_read_is_never_written_over(cut, monkeypatch, pages, fails) -> None:
    """One failed read of a good file used to put a new one in its place: the take and the reply still owed were gone."""
    from tasks.proof import watch

    cut.work_kind._write_state(cut.id, wake={"pending": True, "attempts": 0})
    path = cut.work_kind.task_dir(cut.id) / task_state.NAME
    if fails == "the file":
        path.write_bytes(path.read_bytes()[:-9])
    before = path.read_bytes()
    with monkeypatch.context() as m:
        if fails == "the read":

            def away(_path):
                raise OSError("the disk did not answer")

            m.setattr(task_state.both_names, "read_json", away)
        for fields in ({"beat": 1}, {"state": "delivered", "wake": None}):
            with pytest.raises(task_state.Unreadable):
                cut.work_kind._write_state(cut.id, **fields)
        for _ in range(2):  # the one page is the unread file's own, however often anything else would tell SMD
            assert watch.alert(cut.work_kind, cut.id, "wake_lost", "anything") is False
        assert path.read_bytes() == before and len(pages) == 1
    if fails == "the read":
        cut.work_kind._write_state(cut.id, beat=1)
        assert cut.state() == {**task_state.both_names.fields(json.loads(before)), "beat": 1}


@pytest.mark.parametrize("name", ["status list", "held", "failed"])
@pytest.mark.parametrize(("reply", "paged"), [("after it ended", False), ("before it ended", True)])
def test_a_late_one_whose_reply_went_is_closed_with_no_page(
    seat, tmp_path, monkeypatch, pages, name, reply, paged
) -> None:
    """The reply went and the folder stayed open. A reply to an earlier state of the task is not this ending's."""
    task = Task(seat, tmp_path, monkeypatch, name)
    real = task.work_kind.broker.record

    def record(task_id, state, fields):
        real(task_id, state, fields)
        if state != "running":
            raise Cut

    with monkeypatch.context() as m, pytest.raises(Cut):
        m.setattr(task.work_kind.broker, "record", record)
        task.end()
    _aged(seat[2], task.id, days=3)
    sent = datetime.now(timezone.utc) - timedelta(days=2 if reply == "after it ended" else 5)
    with sqlite3.connect(seat[2]) as conn:
        conn.execute("UPDATE litigation_tasks SET reply_sent_at=? WHERE id=?", (sent.isoformat(), task.id))
    for _ in range(2):
        task.work_kind.claim_next()
    st = task.state()
    assert (st["state"], st.get("wake"), task.result()["queued"]) == (task.row()["state"], None, False)
    assert st["finished_at"] and len(pages) == int(paged)


# ---- a task ended with nobody to tell: its state, and nothing else ----------------


def _held_and_cut(seat, tmp_path, monkeypatch, name: str) -> Task:
    """A held task cut between its row and its state; from there, every telling of anyone is counted."""
    task = Task(seat, tmp_path, monkeypatch, name)
    real = task.work_kind.broker.record

    def record(task_id, state, fields):
        real(task_id, state, fields)
        if state == "held":
            raise Cut

    with monkeypatch.context() as m, pytest.raises(Cut):
        m.setattr(task.work_kind.broker, "record", record)
        task.end()
    assert task.row()["state"] == "held" and task.state()["state"] == workspace_take.STATE
    monkeypatch.setattr(task_notes, "tell", lambda *_a, **_k: task.told.append("told"))
    return task


@pytest.mark.parametrize("days", [0, 21])
@pytest.mark.parametrize(
    ("name", "by"), [("held", "SMD"), ("allowance", "SMD"), ("reassignment's question", "the answer")]
)
def test_a_held_task_closed_since_is_never_told_again(seat, tmp_path, monkeypatch, pages, name, by, days) -> None:
    task = _held_and_cut(seat, tmp_path, monkeypatch, name)
    if by == "SMD":
        task.broker.litigation._db.close(task.id, "done by hand", "vfy_01M1CWACT2NSB1WFSZXD3KQK5F")
    else:
        litigation_asks.end(task.broker, task.row(), "declined")
    assert (task.row()["state"], task.row()["reason"]) == ("failed", workspace_take.CLOSED)
    if days:
        _aged(seat[2], task.id, days=days)
    for _ in range(3):
        task.work_kind.claim_next()
    st = task.state()
    assert (st["state"], st["reason"], st.get("wake")) == ("failed", workspace_take.CLOSED, None)
    assert st["finished_at"] and task.result()["queued"] is False
    assert task.told == [] and pages == []


def test_the_seat_and_the_broker_name_a_closed_task_alike() -> None:
    assert workspace_take.CLOSED == litigation_ledger.CLOSED_REASON


@pytest.mark.parametrize(("code", "cents"), [("agent_no_result", None), ("inputs_changed_2", 745)])
@pytest.mark.parametrize("days", [0, 21])
def test_a_task_the_workspace_could_not_finish_ends_the_same_cut_or_not(
    seat, tmp_path, monkeypatch, pages, code, cents, days
) -> None:
    def end(task: Task) -> None:
        workspace_take.end(task.work_kind, task.id, by=BY, code=code, cents=cents, b=wj.BINDING)

    task = Task(seat, tmp_path, monkeypatch, "status list")
    with task.steps() as points:
        end(task)
    want = json.loads(json.dumps(task.result()).replace(task.id, "ID"))
    assert (want["state"]["reason"], want["state"]["wake"], want["queued"]) == (code, None, False)
    by_the_seat = 0
    for n in range(len(points)):
        with sqlite3.connect(seat[2]) as conn:
            conn.executescript("DELETE FROM litigation_tasks; DROP TRIGGER IF EXISTS audit_log_no_delete;")
            conn.execute("DELETE FROM audit_log")
        shutil.rmtree(seat[1].tasks)
        task = Task(seat, tmp_path, monkeypatch, "status list")
        with task.steps(n), pytest.raises(Cut):
            end(task)
        if task.row()["state"] == "running":
            end(task)
        elif task.state()["state"] == workspace_take.STATE:
            by_the_seat += 1
            with pytest.raises(wj.Already):
                end(task)
        if days:
            _aged(seat[2], task.id, days=days)
        for _ in range(2):
            task.work_kind.claim_next()
        assert json.loads(json.dumps(task.result()).replace(task.id, "ID")) == want, points[n]
        assert task.told == [] and pages == []
    assert by_the_seat
