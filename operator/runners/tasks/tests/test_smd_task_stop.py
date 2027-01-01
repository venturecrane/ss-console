"""SMD's task stop (``smd_stop.py``, ``python -m tasks.stop``) on every kind of work.

2026-11-04: a duplicate A&P drafting task spent $56.64 at about a dollar a
minute and could not be stopped. The only stop was the Machine's, read between
stages, and the drafting finish has none inside it; and that stop means "resume
me on the next boot". Each test here fails on the code before this change:

* a stop requested mid-finish lands before the next model call, and nothing
  is filed;
* a child that never reaches a checkpoint is terminated within the grace;
* the task ends ``stopped_by_smd``: ``failed`` in the ledger with the reason,
  no DELIVER wake, and the daemon never runs it again (not on the next tick,
  not on a seat restart);
* a Machine stop still leaves the task claimed for the next boot (unchanged);
* only root can ask.
"""

from __future__ import annotations

import json
import os
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest

import test_stop_cut_short as cut_t
from tasks import daemon as daemon_mod, llm, resume as resume_mod, smd_stop, stop, stop_request
from tasks import ledger as ledger_mod

# A child with no checkpoint at all: it runs until it is killed, writing a
# heartbeat so the test can see it is alive (the drafting finish, for the
# daemon's purposes, between two model calls).
SPIN = """
import pathlib, sys, time
here = pathlib.Path.cwd()
(here / 'child-ran').write_text('yes')
while True:
    time.sleep(0.05)
"""


@pytest.fixture(autouse=True)
def _disarm():
    yield
    stop_request.arm(None)


def _spin(work_kind: Any, tmp_path: Path) -> None:
    script = tmp_path / "spin" / "child.py"
    script.parent.mkdir(exist_ok=True)
    script.write_text(SPIN)
    work_kind.runner_cmd = [os.environ.get("PYTHON", sys.executable), str(script)]


def _stop_when_running(work_kind: Any, jid: str, *, by: str = "scott", why: str = "duplicate job") -> threading.Thread:
    """Write SMD's stop the moment the child is alive, as the CLI would."""

    def go() -> None:
        jd = work_kind.task_dir(jid)
        deadline = time.monotonic() + 20
        while not (jd / "child-ran").is_file() and time.monotonic() < deadline:
            time.sleep(0.02)
        smd_stop.request(jd, by=by, why=why, at=time.time())

    t = threading.Thread(target=go, daemon=True)
    t.start()
    return t


@cut_t.WORK_KINDS
def test_smd_stop_wins_over_a_machine_stop_landing_at_the_same_time(tmp_path, make, monkeypatch):
    monkeypatch.setenv(smd_stop.GRACE_ENV, "0.3")
    work_kind, client, submit, _skill = make(tmp_path)
    jid = submit()
    _spin(work_kind, tmp_path)
    work_kind.stopping = lambda: True
    work_kind.drain_seconds = 60.0  # the Machine's drain alone would wait a minute
    t = _stop_when_running(work_kind, jid)
    assert work_kind.tick() == "interrupted"
    t.join()
    assert work_kind._daemon_state(jid)["state"] == "stopped_by_smd"
    assert [s for j, s, _f in client.records if j == jid][-1] == "failed"


@cut_t.WORK_KINDS
def test_a_seat_restart_before_the_stop_was_recorded_never_starts_the_task(tmp_path, make):
    """The stop was asked; the seat restarted before the kind of work recorded it. The
    task is still claimed and running in daemon.json, so the next boot would
    resume it; it must be recorded stopped without a child ever starting."""
    work_kind, client, submit, _skill = make(tmp_path)
    jid = submit()
    cut_t._with_child(work_kind, tmp_path, "term")
    work_kind.stopping = lambda: True
    assert work_kind.tick() == "interrupted"  # the Machine stop: left claimed
    assert work_kind._daemon_state(jid).get("state") not in daemon_mod.TERMINAL
    smd_stop.request(work_kind.task_dir(jid), by="scott", why="stop it", at=time.time())
    _spin(work_kind, tmp_path)
    work_kind.stopping = lambda: False
    # Recorded by the sweep before anything is claimed: no child, no run_job.
    assert work_kind.tick() is None
    assert not (work_kind.task_dir(jid) / "child-ran").exists(), "a stopped job must not start again"
    assert work_kind._daemon_state(jid)["state"] == "stopped_by_smd"
    assert [s for j, s, _f in client.records if j == jid][-1] == "failed"


def test_a_machine_stop_alone_still_leaves_the_task_claimed_for_the_next_boot(tmp_path):
    """The daemon-stop path is unchanged: no SMD marker, a resume on the next boot."""
    work_kind, client, submit, _skill = cut_t._drafting(tmp_path)
    jid = submit()
    cut_t._with_child(work_kind, tmp_path, "term")
    work_kind.stopping = lambda: True
    assert work_kind.tick() == "interrupted"
    st = work_kind._daemon_state(jid)
    assert st.get("claimed") and st.get("state") not in daemon_mod.TERMINAL
    assert jid in work_kind._in_progress()


def test_an_explicit_smd_resume_clears_the_old_stop(tmp_path):
    work_kind, client, submit, _skill = cut_t._drafting(tmp_path)
    jid = submit()
    jd = work_kind.task_dir(jid)
    jd.mkdir(parents=True, exist_ok=True)
    (jd / "envelope.json").write_text("{}")
    smd_stop.request(jd, by="scott", why="dup", at=0)
    work_kind.queue.mkdir(parents=True, exist_ok=True)
    (work_kind.queue / f"{resume_mod.MARKER_PREFIX}{jid}.json").write_text(
        json.dumps({"task_id": jid, "reason": "run it"})
    )
    assert resume_mod.take_requests(work_kind) == [jid]
    assert smd_stop.read(jd) is None


# ---- the child: every paid call and the filing ---------------------------------------
def _doorway(tmp_path: Path, replies: list[str]):
    import test_llm_ledger as t

    c = t.client_for(t.mk_msg("ok"))
    return llm.Doorway(ledger_mod.Ledger(tmp_path / "usage-ledger.jsonl"), client=c, log=lambda *_: None), c


def test_the_doorway_refuses_the_next_paid_call_once_smd_stops_the_task(tmp_path):
    d, c = _doorway(tmp_path, [])
    stop_request.arm_smd(tmp_path)
    msg = [{"role": "user", "content": "x"}]
    d.call("audit", model="m", max_tokens=1, messages=msg)
    smd_stop.request(tmp_path, by="scott", why="dup", at=0)
    with pytest.raises(stop_request.SmdStopRequested):
        d.call("audit", model="m", max_tokens=1, messages=msg)
    assert len(c.messages.calls) == 1, "no model call after the stop"
    with pytest.raises(stop_request.StopRequested):  # every existing stop handler lets it through
        d.call("audit", model="m", max_tokens=1, messages=msg)


def test_no_batch_is_submitted_once_smd_stops_the_task(tmp_path):
    import test_llm_ledger as t

    batches = t.Batches(lambda bid, created: [])
    d = llm.Doorway(
        ledger_mod.Ledger(tmp_path / "usage-ledger.jsonl"),
        batch_stages=frozenset({"vision"}),
        client=t.client_for(batches=batches),
        log=lambda *_: None,
    )
    stop_request.arm_smd(tmp_path)
    smd_stop.request(tmp_path, by="scott", why="dup", at=0)
    with pytest.raises(stop_request.SmdStopRequested):
        d.batch_call("vision", t._items(), lambda *_: None, model="m", max_tokens=5, batch_dir=tmp_path / "b")
    assert batches.created == [], "a batch is one commitment: none may be submitted after the stop"


def test_the_doorway_ignores_a_machine_stop(tmp_path):
    """A Machine stop keeps its own checkpoints (stage boundaries): a seat
    restart drains a task as it did before, it is not cut mid-stage."""
    d, c = _doorway(tmp_path, [])
    stop_request.arm(tmp_path)
    (tmp_path / stop_request.NAME).write_text("1")
    d.call("audit", model="m", max_tokens=1, messages=[{"role": "user", "content": "x"}])
    assert len(c.messages.calls) == 1


# ---- the CLI ------------------------------------------------------------------------
def _task(tmp_path: Path, work_kind: str = "drafting", state: str = "running") -> Path:
    tasks_name, _pid = stop.WORK_KINDS[work_kind]
    jd = tmp_path / "run" / tasks_name / "01JOB"
    jd.mkdir(parents=True)
    (jd / "daemon.json").write_text(json.dumps({"state": state, "claimed": True, "attempts": 1}))
    return jd


def _cli(tmp_path: Path, *extra: str, work_kind: str = "drafting", euid: int = 0, sleep=lambda _s: None) -> int:
    argv = [work_kind, "01JOB", "--by", "scott", "--why", "duplicate job", "--run-dir", str(tmp_path / "run"), *extra]
    return stop.main(argv, euid=lambda: euid, clock=lambda: 100.0, sleep=sleep)


def test_the_cli_refuses_anyone_but_root(tmp_path, capsys):
    jd = _task(tmp_path)
    assert _cli(tmp_path, euid=10001) == 1
    assert "only root" in capsys.readouterr().out
    assert smd_stop.read(jd) is None


def test_the_cli_writes_the_stop_and_reads_back_the_recorded_state(tmp_path, capsys):
    jd = _task(tmp_path)

    def work_kind_records_it(_s: float) -> None:  # the daemon, a beat later
        st = json.loads((jd / "daemon.json").read_text())
        st.update(state="stopped_by_smd", stopped_by="scott", stopped_why="duplicate job", stopped_cents=5664)
        st.update(stopped_recorded=True, stopped_exit=-15)
        (jd / "daemon.json").write_text(json.dumps(st))

    assert _cli(tmp_path, sleep=work_kind_records_it) == 0
    out = capsys.readouterr().out
    assert "before: state=running" in out
    assert "after: state=stopped_by_smd by=scott why=duplicate job spend=$56.64 ledger_recorded=True" in out
    assert smd_stop.read(jd) == {"by": "scott", "why": "duplicate job", "at": 100.0}


def test_the_cli_says_when_the_work_kind_has_not_recorded_it_yet(tmp_path, capsys):
    jd = _task(tmp_path)
    assert _cli(tmp_path, "--wait", "2") == 3
    assert "not yet recorded" in capsys.readouterr().out
    assert smd_stop.read(jd) is not None, "the request stays"


def test_the_cli_refuses_a_task_that_was_delivered(tmp_path):
    jd = _task(tmp_path, state="delivered")
    assert _cli(tmp_path) == 1
    assert smd_stop.read(jd) is None


def test_the_cli_on_a_failed_task_withdraws_its_pending_resume(tmp_path, capsys):
    jd = _task(tmp_path, state="failed")
    q = tmp_path / "run" / "drafting-queue"
    q.mkdir(parents=True)
    resume = q / f"{resume_mod.MARKER_PREFIX}01JOB.json"
    resume.write_text(json.dumps({"task_id": "01JOB", "reason": "run it"}))
    assert _cli(tmp_path) == 0
    assert not resume.exists(), "an ended job must not run again on an earlier resume request"
    assert "already ended failed" in capsys.readouterr().out
    assert smd_stop.read(jd) is None


@pytest.mark.parametrize("state", ["stopped_by_smd", "running"])
def test_a_stop_withdraws_a_pending_resume_in_every_state(tmp_path, capsys, state):
    """A resume now sets a stopped task back to failed, so a resume marker left
    behind by a stop would run the task the stop meant to end: a resume asked
    for a stopped task and then a stop again, or a resume written while the task
    ran and then a stop (bug review of the resume fix, 2026-11-21)."""
    _task(tmp_path, state=state)
    q = tmp_path / "run" / "drafting-queue"
    q.mkdir(parents=True)
    resume = q / f"{resume_mod.MARKER_PREFIX}01JOB.json"
    resume.write_text(json.dumps({"task_id": "01JOB", "reason": "run it"}))
    _cli(tmp_path, "--wait", "0")
    assert not resume.exists()
    assert "withdrew the pending resume request" in capsys.readouterr().out


def test_the_cli_refuses_an_unknown_task_and_a_path(tmp_path):
    (tmp_path / "run").mkdir()
    assert _cli(tmp_path) == 1
    argv = ["drafting", "../x", "--by", "s", "--why", "w", "--run-dir", str(tmp_path / "run")]
    assert stop.main(argv, euid=lambda: 0) == 1


def test_the_cli_knows_every_work_kind_that_runs_a_child():
    from tasks import work_kind_modules

    names = {n.removesuffix("_work_kind") for n in work_kind_modules.WORK_KINDS} - {
        "note"
    }  # the note kind runs no child
    assert names == set(stop.WORK_KINDS)
