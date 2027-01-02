"""An attorney's words added while his drafting task runs (2026-11-05, A&P).

The answer key: he asked for a discovery set, then widened it in the same
thread two minutes later; the Operator said the direction was noted, and
nothing carried it to the task. Each test fails if the line it defends goes.
Synthetic names only."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path

from drafting_testkit import envelope, make_inputs, make_task
from tasks import request_additions as ra
from tasks import smd_stop
from tasks.drafting_work_kind import DraftingBroker, DraftingWorkKind

TASK = "01DRAFTJ0B000000000000000A"
WORDS = "All appropriate topics, including those listed."


class _Client:
    def _request(self, req: dict) -> dict:
        if req["action"] == "drafting_allowance":
            return {"ok": True, "used": 0, "remaining": 5, "cents_used": 0}
        if req["action"] == "drafting_task_status":
            return {"ok": True, "job": {"state": "submitted"}}
        return {"ok": True}


def _work_kind(tmp_path: Path) -> DraftingWorkKind:
    q = tmp_path / "run" / "drafting-queue"
    q.mkdir(parents=True)
    return DraftingWorkKind(
        run_dir=tmp_path / "run",
        broker=DraftingBroker(_Client()),
        runner_cmd=["python3", "-c", "pass"],
        customer_slug="example",
        sticky_db=str(tmp_path / "sticky.db"),
        cgroup_root=tmp_path / "cg",
        child_uid=None,
        clock=lambda: 1_000_000.0,
        queue_dir=q,
        inputs_dir=str(make_inputs(tmp_path / "inputs")),
    )


def _claimed(work_kind: DraftingWorkKind) -> Path:
    """A task past its claim, with the task file the kind of work stamps and paid stages done."""
    jd = work_kind.task_dir(TASK)
    jd.mkdir(parents=True)
    (jd / "envelope.json").write_text(json.dumps(envelope(TASK, cls="discovery_set")))
    make_task(jd, cls="discovery_set", task_id=TASK)
    (jd / "data").mkdir()
    (jd / "data" / "state.json").write_text(json.dumps({"transcribe": {"status": "done"}}))
    work_kind._write_state(TASK, claimed=True, state="submitted")
    return jd


def _marker(work_kind: DraftingWorkKind, key: str) -> Path:
    """The file the broker leaves for one email (``workspace_broker/drafting_additions.py``)."""
    return work_kind.queue / f"{ra.MARKER_PREFIX}{TASK}-{key}.json"


def _mark(work_kind: DraftingWorkKind, ref: str = "<later-1@firm.example>", words: str = WORDS) -> str:
    key = hashlib.sha256(ref.encode()).hexdigest()[:32]
    marker = {"task_id": TASK, "key": key, "by": "admin@firm.example", "at": "2026-11-05T17:01:00Z", "words": words}
    _marker(work_kind, key).write_text(json.dumps(marker))
    return key


def _answer(work_kind: DraftingWorkKind, key: str) -> dict:
    return json.loads((work_kind.queue / ra.answer_name(TASK, key)).read_text())


def test_a_repeat_after_the_door_closed_still_says_it_was_applied(tmp_path) -> None:
    work_kind = _work_kind(tmp_path)
    jd = _claimed(work_kind)
    _mark(work_kind)
    ra.take(work_kind)
    (jd / ra.DOOR).touch()
    key = _mark(work_kind)
    ra.take(work_kind)
    assert _answer(work_kind, key)["result"] == "applied"


def test_words_after_the_door_closed_are_answered_too_late(tmp_path) -> None:
    work_kind = _work_kind(tmp_path)
    jd = _claimed(work_kind)
    was = (jd / "envelope.json").read_bytes()
    (jd / ra.DOOR).touch()
    key = _mark(work_kind)
    ra.take(work_kind)
    assert _answer(work_kind, key)["result"] == "compose_started"
    assert json.loads((jd / "envelope.json").read_bytes())["request_text"] == json.loads(was)["request_text"]


def test_an_ended_task_is_refused_and_no_stop_lands(tmp_path) -> None:
    work_kind = _work_kind(tmp_path)
    jd = _claimed(work_kind)
    work_kind._write_state(TASK, state="delivered")
    was = (jd / "envelope.json").read_bytes()
    key = _mark(work_kind)
    ra.take(work_kind)
    assert _answer(work_kind, key)["result"] == "job_ended"
    assert (jd / "envelope.json").read_bytes() == was
    assert smd_stop.read(jd) is None
    assert not (jd / ".stop-request").exists()


def test_a_held_task_is_ended_but_a_seat_pause_hold_is_not(tmp_path) -> None:
    work_kind = _work_kind(tmp_path)
    _claimed(work_kind)
    work_kind._write_state(TASK, state="held")
    key = _mark(work_kind)
    ra.take(work_kind)
    assert _answer(work_kind, key)["result"] == "job_ended"
    work_kind._write_state(TASK, held_paused=True)
    key = _mark(work_kind)
    ra.take(work_kind)
    assert _answer(work_kind, key)["result"] == "applied"


def test_a_stopped_task_is_ended(tmp_path) -> None:
    work_kind = _work_kind(tmp_path)
    jd = _claimed(work_kind)
    smd_stop.request(jd, by="scott", why="duplicate", at=1.0)
    key = _mark(work_kind)
    ra.take(work_kind)
    assert _answer(work_kind, key)["result"] == "job_ended"


def test_a_task_with_no_files_left_is_ended_and_an_unreadable_marker_is_dropped(tmp_path) -> None:
    work_kind = _work_kind(tmp_path)
    key = _mark(work_kind)
    _marker(work_kind, "bad").write_text("{not json")
    ra.take(work_kind)
    assert _answer(work_kind, key)["result"] == "job_ended"
    assert not list(work_kind.queue.glob(f"{ra.MARKER_PREFIX}*"))


def test_the_work_kind_takes_them_while_its_child_runs(tmp_path) -> None:
    """FALSIFIER: the kind thread sits in ``run_child`` for the whole task, so
    without the poll inside that wait the words wait for the task to end."""
    work_kind = _work_kind(tmp_path)
    work_kind.runner_cmd = [
        os.environ.get("PYTHON", "python3"),
        "-c",
        "import time, pathlib, sys\n"
        f"q = pathlib.Path({str(work_kind.queue)!r})\n"
        "for _ in range(100):\n"
        "    if list(q.glob('.added-*')):\n"
        "        break\n"
        "    time.sleep(0.1)\n"
        "else:\n"
        "    sys.exit(9)\n",
    ]
    (work_kind.queue / f"{TASK}.json").write_text(json.dumps(envelope(TASK, cls="discovery_set")))
    work_kind.claim_next()
    key = _mark(work_kind)
    work_kind._report = lambda task_id, code, out: str(code)  # type: ignore[method-assign]
    assert work_kind.run_task(TASK) == "0"
    assert _answer(work_kind, key)["result"] == "applied"


def test_the_daemons_lock_under_its_umask_stays_openable_by_the_child(tmp_path) -> None:
    """2026-11-24, A&P: root's ``umask 027`` made the lock 0640, which the
    tasks-uid child (to that file, "other") cannot open, and a paid task died at
    compose. FALSIFIER: drop the ``fchmod`` in ``_shareable`` and this lock is 0640."""
    work_kind = _work_kind(tmp_path)
    jd = _claimed(work_kind)
    key = _mark(work_kind)
    was = os.umask(0o027)
    try:
        ra.take(work_kind)
    finally:
        os.umask(was)
    assert _answer(work_kind, key)["result"] == "applied"
    assert (jd / ra.LOCK).stat().st_mode & 0o777 == 0o644


def test_a_narrowed_lock_already_there_is_widened_by_its_owner(tmp_path) -> None:
    work_kind = _work_kind(tmp_path)
    jd = _claimed(work_kind)
    (jd / ra.LOCK).touch()
    (jd / ra.LOCK).chmod(0o640)
    key = _mark(work_kind)
    ra.take(work_kind)
    assert _answer(work_kind, key)["result"] == "applied"
    assert (jd / ra.LOCK).stat().st_mode & 0o777 == 0o644


def test_root_hands_a_lock_it_made_to_the_task_dirs_owner(tmp_path, monkeypatch) -> None:
    """The chown half without root: the daemon is told it is root and the task
    dir belongs to another uid, so the lock must go to that uid and group.
    FALSIFIER: drop the ``fchown`` and nothing is handed over."""
    jd = tmp_path / "job"
    jd.mkdir()
    real_stat = os.stat
    child_uid, child_gid = 4242, 4343

    def stat(path, *a, **kw):
        st = real_stat(path, *a, **kw)
        if not isinstance(path, int) and Path(path) == jd:
            return os.stat_result((st.st_mode, st.st_ino, st.st_dev, st.st_nlink, child_uid, child_gid, *st[6:10]))
        return st

    calls: list[tuple[int, int]] = []
    monkeypatch.setattr(ra.os, "geteuid", lambda: 0)
    monkeypatch.setattr(ra.os, "stat", stat)
    monkeypatch.setattr(ra.os, "fchown", lambda fd, uid, gid: calls.append((uid, gid)))
    with ra._door_lock(jd):
        pass
    assert calls == [(child_uid, child_gid)]
