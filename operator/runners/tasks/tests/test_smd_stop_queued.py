"""SMD ends a task that never started, and an ended task's envelope never runs.

2026-11-06, the A&P seat: memo task 01M6PNY4 sat submitted in the drafting
queue, held ``task_for_workspace``, after its ask had been answered by hand. No
verb ended it: ``tasks.stop`` refused a task with no task dir, and ``claim_next``
never read the ledger row, so marking the row failed would not have stopped it
running the day the memo kind of work was proven. The way out was a hand-built root
script. Each test here fails on the code before this change:

* ``tasks stop`` on a queued or proof-held task moves its envelope out of the
  queue beside the stop, the kind records it ``failed`` / ``stopped_by_smd``
  and sets its kind hold aside, and it reads back; twice is safe;
* a parked task (claimed, not running) is ended the same way, from the kind's
  idle wait and from beside another task's running child;
* ``claim_next`` refuses and sets aside an envelope whose ledger row ended,
  even once its kind of work is proven; SMD's own resume of a failed task still runs.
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

import test_drafting_work_kind as drafting_t
import test_smd_task_stop as stop_t
import test_stop_cut_short as cut_t
from tasks import daemon as daemon_mod, work_kind_proof, resume as resume_mod, smd_stop, stop
from document_deliverables.seat.wire.broker_client import BrokerError

#: The CLI's kind name for each test kind's ``WORK_KIND``.
CLI_WORK_KIND = {"medchron": "medchron", "demand": "demand", "drafting": "drafting", "negotiation": "negotiation"}


def _cli(work_kind: Any, jid: str, *extra: str, sleep=lambda _s: None) -> int:
    name = CLI_WORK_KIND.get(work_kind.WORK_KIND, work_kind.WORK_KIND)
    argv = [name, jid, "--by", "scott", "--why", "answered by hand", "--run-dir", str(work_kind.run_dir), *extra]
    return stop.main(argv, euid=lambda: 0, clock=lambda: 100.0, sleep=sleep)


def _records(client: Any, jid: str) -> list[str]:
    return [s for j, s, _f in client.records if j == jid]


def _drafting(tmp_path: Path) -> tuple[Any, Any, str, str]:
    work_kind, client = drafting_t._work_kind(tmp_path)
    jid = drafting_t._submit(work_kind, client)
    env = json.loads((work_kind.queue / f"{jid}.json").read_text())
    return work_kind, client, jid, work_kind_proof.work_kind_key("drafting", env)


def _hold(work_kind: Any, client: Any, jid: str, key: str) -> None:
    """The incident's state: queued, noted ``task_for_workspace``, a hold marker."""
    (work_kind.run_dir / work_kind_proof.AUTHORED_NAME).write_text("schema: 1\nlanes: {}\nrevoked: []\n")
    assert work_kind.tick() is None
    assert client.records == [(jid, "submitted", {"reason": f"{work_kind_proof.HOLD_PREFIX}{key}"})]
    assert [h["task_id"] for h in work_kind_proof.holds(work_kind.run_dir)] == [jid]


def _prove(work_kind: Any, key: str) -> None:
    work_kind_proof.append_event(work_kind.run_dir, {"event": "proven", "key": key, "evidence": "vfy_x"})


# ---- rule 1: the stop works on a queued and a held task ---------------------------------
def test_stop_ends_a_task_held_for_its_work_kind_proof_and_it_never_runs(tmp_path, real_work_kind_gate, capsys):
    work_kind, client, jid, key = _drafting(tmp_path)
    _hold(work_kind, client, jid, key)

    def work_kind_polls(_s: float) -> None:  # the kind's idle wait, a second later
        smd_stop.take_unclaimed(work_kind)

    assert _cli(work_kind, jid, sleep=work_kind_polls) == 0
    out = capsys.readouterr().out
    assert "before: queued" in out and "after: state=stopped_by_smd by=scott why=answered by hand" in out
    assert "ledger_recorded=True" in out
    jd = work_kind.task_dir(jid)
    assert not (work_kind.queue / f"{jid}.json").exists() and (jd / smd_stop.ENVELOPE).is_file()
    # A task that never ran made no paid call: its spend is $0, priced without a rate card (2026-11-24).
    assert client.records[-1] == (jid, "failed", {"reason": "stopped_by_smd: by scott: answered by hand", "cents": 0})
    st = work_kind._daemon_state(jid)
    assert st["state"] == "stopped_by_smd" and not st.get("claimed") and not st.get("wake")
    assert work_kind_proof.holds(work_kind.run_dir) == [], "the hold is set aside, not left waiting on a proof"
    assert json.loads((jd / smd_stop.HOLD_KEPT).read_text())["task_id"] == jid
    # The kind of work is proven: the task still never runs, and nothing more is recorded.
    _prove(work_kind, key)
    n = len(client.records)
    assert work_kind.tick() is None
    assert len(client.records) == n and "running" not in _records(client, jid)
    assert not (work_kind.run_dir / "drafting-tasks" / jid / "job.json").exists(), "no child input was ever written"
    # Twice is safe: it reads the stop back.
    assert _cli(work_kind, jid) == 0
    assert "already stopped by scott" in capsys.readouterr().out
    assert len(client.records) == n


@cut_t.WORK_KINDS
def test_stop_ends_a_queued_task_on_every_work_kind(tmp_path, make):
    work_kind, client, submit, _skill = make(tmp_path)
    jid = submit()
    assert _cli(work_kind, jid, "--wait", "0") == 3  # written; the kind of work has not polled yet
    assert not (work_kind.queue / f"{jid}.json").exists()
    assert work_kind.tick() is None, "the stopped job is never claimed"
    assert _records(client, jid) == ["failed"]
    assert work_kind._daemon_state(jid)["state"] == "stopped_by_smd"
    assert _cli(work_kind, jid) == 0


def test_a_claim_racing_the_stop_still_finds_the_stop(tmp_path):
    """The marker is written before the envelope moves: a kind of work that claimed
    the envelope a moment earlier is refused at its child's start."""
    work_kind, client, jid, _key = _drafting(tmp_path)
    assert work_kind.claim_next() == jid  # the kind of work won the race
    assert smd_stop.stop_queued(work_kind.queue, work_kind.task_dir(jid), by="scott", why="dup", at=1.0) is False
    work_kind.queue.joinpath(f"{jid}.json").write_text("{}")  # the envelope seen by the CLI an instant before
    assert smd_stop.stop_queued(work_kind.queue, work_kind.task_dir(jid), by="scott", why="dup", at=1.0) is True
    stop_t._spin(work_kind, tmp_path)
    work_kind.tick()
    assert not (work_kind.task_dir(jid) / "child-ran").exists()
    assert work_kind._daemon_state(jid)["state"] == "stopped_by_smd"
    assert smd_stop.read(work_kind.task_dir(jid))["at"] == 1.0
    work_kind.queue.joinpath(f"{jid}.json").write_text("{}")
    assert smd_stop.stop_queued(work_kind.queue, work_kind.task_dir(jid), by="other", why="again", at=2.0) is True
    assert smd_stop.read(work_kind.task_dir(jid))["by"] == "scott", "a second stop keeps the first request"
    assert work_kind._daemon_state(jid)["state"] == "stopped_by_smd", "a second stop never reopens an ended one"
    assert not (work_kind.queue / f"{jid}.json").exists()


def test_stop_ends_a_parked_task_that_the_work_kind_would_never_reach(tmp_path, capsys):
    """A runner-held task is claimed and parked: no tick runs it, so a stop
    left for its child would wait forever."""
    work_kind, client, jid, _key = _drafting(tmp_path)
    assert work_kind.claim_next() == jid
    work_kind._write_state(jid, state="held", wake={"pending": True, "task": "tell the firm"})
    client.rows[jid]["state"] = "held"
    assert jid not in work_kind._in_progress()

    def work_kind_polls(_s: float) -> None:
        smd_stop.take_unclaimed(work_kind)

    assert _cli(work_kind, jid, sleep=work_kind_polls) == 0
    st = work_kind._daemon_state(jid)
    assert st["state"] == "stopped_by_smd" and st["wake"] is None, "no DELIVER turn reaches the firm"
    assert _records(client, jid)[-1] == "failed"


def test_a_stop_the_broker_cannot_record_is_retried_and_never_runs(tmp_path):
    work_kind, client, jid, _key = _drafting(tmp_path)
    real = client._request
    down = {"on": True}

    def flaky(req: dict) -> dict:
        if down["on"] and req["action"] == "drafting_task_record":
            raise BrokerError("broker refused: busy: db locked")
        return real(req)

    client._request = flaky
    assert smd_stop.stop_queued(work_kind.queue, work_kind.task_dir(jid), by="scott", why="dup", at=1.0)
    assert smd_stop.take_unclaimed(work_kind) == []
    assert work_kind._daemon_state(jid)["state"] == "submitted", "not closed while the ledger still says it is live"
    assert work_kind.tick() is None and "running" not in _records(client, jid)
    down["on"] = False
    work_kind.clock = lambda: 1_000_000.0 + smd_stop.RETRY_SECONDS + 1
    assert smd_stop.take_unclaimed(work_kind) == [jid]
    assert _records(client, jid) == ["failed"]


def test_the_work_kind_records_a_stop_from_its_idle_wait(tmp_path):
    work_kind, client, jid, _key = _drafting(tmp_path)
    smd_stop.stop_queued(work_kind.queue, work_kind.task_dir(jid), by="scott", why="dup", at=1.0)
    work_kind.tick = lambda: None  # only the wait between ticks runs
    deadline = time.monotonic() + 15

    def done() -> bool:
        return work_kind._daemon_state(jid).get("state") == "stopped_by_smd" or time.monotonic() > deadline

    work_kind.run_forever(done, poll_seconds=3)
    assert work_kind._daemon_state(jid)["state"] == "stopped_by_smd"
    assert _records(client, jid) == ["failed"]


def test_the_work_kind_records_a_stop_beside_another_tasks_running_child(tmp_path, monkeypatch):
    """The kind thread sits in one child's wait for as long as that task runs;
    a stop of a queued task must not wait for it."""
    monkeypatch.setenv(smd_stop.GRACE_ENV, "0.3")
    work_kind, client = drafting_t._work_kind(tmp_path)
    a = drafting_t._submit(work_kind, client, "01DRAFTJ0B000000000000000A")
    b = drafting_t._submit(work_kind, client, "01DRAFTJ0B000000000000000B")
    stop_t._spin(work_kind, tmp_path)
    work_kind.stopping = lambda: False

    def go() -> None:
        deadline = time.monotonic() + 20
        try:
            while not (work_kind.task_dir(a) / "child-ran").is_file() and time.monotonic() < deadline:
                time.sleep(0.02)
            smd_stop.stop_queued(work_kind.queue, work_kind.task_dir(b), by="scott", why="dup", at=1.0)
            while work_kind._daemon_state(b).get("state") != "stopped_by_smd" and time.monotonic() < deadline:
                time.sleep(0.05)
        finally:  # always end the spinning child, whatever the code under test did
            smd_stop.request(work_kind.task_dir(a), by="scott", why="end the test", at=1.0)

    t = threading.Thread(target=go, daemon=True)
    t.start()
    work_kind.tick()
    t.join()
    assert work_kind._daemon_state(b)["state"] == "stopped_by_smd"
    order = [(j, s) for j, s, _f in client.records if s == "failed"]
    assert order[0] == (b, "failed"), "the queued job was recorded while the other child ran"
    assert _records(client, a).count("failed") == 1, "the running job is the lane's own to record, once"


# ---- rule 2: an ended task's envelope never runs ---------------------------------------
@pytest.mark.parametrize("ledger", ["failed", "delivered"])
def test_claim_sets_aside_an_envelope_whose_ledger_row_ended(tmp_path, real_work_kind_gate, ledger, caplog):
    """The row was marked ended by hand while the envelope sat held; the kind of work
    is proven later. The hold must not release it into a run."""
    work_kind, client, jid, key = _drafting(tmp_path)
    _hold(work_kind, client, jid, key)
    client.rows[jid]["state"] = ledger
    _prove(work_kind, key)
    n = len(client.records)
    assert work_kind.tick() is None
    assert len(client.records) == n, "nothing recorded: no running, no released note"
    assert not (work_kind.queue / f"{jid}.json").exists()
    assert (work_kind.queue / smd_stop.ENDED_DIR / f"{jid}.json").is_file()
    assert not work_kind.task_dir(jid).exists()
    assert work_kind_proof.holds(work_kind.run_dir) == []
    assert (work_kind.run_dir / work_kind_proof.HOLDS_DIR / smd_stop.ENDED_DIR / f"drafting-{jid}.json").is_file()
    said = [r.getMessage() for r in caplog.records if jid in r.getMessage() and "not claimed" in r.getMessage()]
    assert len(said) == 1 and f"its ledger row is {ledger}" in said[0]


def test_claim_sets_aside_an_envelope_whose_task_dir_carries_a_stop(tmp_path):
    """Even while the broker cannot record the stop (the row still looks live)."""
    work_kind, client, jid, _key = _drafting(tmp_path)
    real = client._request

    def no_record(req: dict) -> dict:
        if req["action"] == "drafting_task_record":
            raise BrokerError("broker refused: busy: db locked")
        return real(req)

    client._request = no_record
    work_kind.task_dir(jid).mkdir(parents=True)
    smd_stop.request(work_kind.task_dir(jid), by="scott", why="dup", at=1.0)
    assert work_kind.claim_next() is None
    assert client.rows[jid]["state"] == "submitted"
    assert (work_kind.queue / smd_stop.ENDED_DIR / f"{jid}.json").is_file()


def test_smd_resume_of_a_failed_task_still_runs(tmp_path):
    """The resume re-queues while the row still says failed: not stale."""
    work_kind, client, jid, _key = _drafting(tmp_path)
    assert work_kind.tick() == "delivered"
    client.rows[jid]["state"] = "failed"
    work_kind._write_state(jid, state="failed")
    (work_kind.queue / f"{resume_mod.MARKER_PREFIX}{jid}.json").write_text(
        json.dumps({"task_id": jid, "reason": "fixed"})
    )
    assert resume_mod.take_requests(work_kind) == [jid]
    assert work_kind.claim_next() == jid


def test_smd_resume_of_a_task_smd_stopped_runs(tmp_path):
    """A task SMD stopped carries ``stopped_by_smd`` in its daemon state. The
    resume must leave that state, or ``stale_envelope`` sets the re-queued
    envelope aside and the task never runs (A&P 2026-11-21)."""
    work_kind, client, jid, _key = _drafting(tmp_path)
    assert work_kind.tick() == "delivered"
    client.rows[jid]["state"] = "failed"
    work_kind._write_state(jid, state=smd_stop.STATE, finished_at=5.0)
    (work_kind.queue / f"{resume_mod.MARKER_PREFIX}{jid}.json").write_text(
        json.dumps({"task_id": jid, "reason": "Captain resumed"})
    )
    assert resume_mod.take_requests(work_kind) == [jid]
    assert work_kind._daemon_state(jid)["state"] == "failed"
    assert work_kind.claim_next() == jid
    assert not (work_kind.queue / smd_stop.ENDED_DIR / f"{jid}.json").exists()


def test_a_resume_of_a_stopped_task_is_refused_by_the_ledger_rule_once_it_has_ended_again(tmp_path):
    """A failed row whose task dir has ended (finished_at set) is not a resume."""
    work_kind, client, jid, _key = _drafting(tmp_path)
    assert work_kind.tick() == "delivered"
    client.rows[jid]["state"] = "failed"
    work_kind._write_state(jid, state="failed", resumes=1, finished_at=5.0)
    (work_kind.queue / f"{jid}.json").write_text(json.dumps(drafting_t.envelope(jid)))
    assert work_kind.claim_next() is None
    assert (work_kind.queue / smd_stop.ENDED_DIR / f"{jid}.json").is_file()


@cut_t.WORK_KINDS
@pytest.mark.parametrize("ended", ["held", "delivered", "failed"])
def test_claim_sets_aside_an_envelope_whose_task_already_ended_on_the_seat(tmp_path, make, ended, caplog):
    """The daemon state decides, whatever the row says (2026-12-13): an attempt that ended (its final state
    and ``finished_at``) with an envelope still queued, the row still live, is never claimed on any kind."""
    work_kind, client, submit, _skill = make(tmp_path)
    jid = submit()
    work_kind.task_dir(jid).mkdir(parents=True)
    work_kind._write_state(jid, state=ended, claimed=False, finished_at=5.0)
    n = len(client.records)
    assert work_kind.claim_next() is None
    assert len(client.records) == n, "nothing recorded"
    assert not (work_kind.queue / f"{jid}.json").exists()
    assert (work_kind.queue / smd_stop.ENDED_DIR / f"{jid}.json").is_file()
    st = work_kind._daemon_state(jid)
    assert st["state"] == ended and not st.get("claimed")
    said = [r.getMessage() for r in caplog.records if jid in r.getMessage() and "not claimed" in r.getMessage()]
    assert len(said) == 1 and f"already ended {ended}" in said[0]


@cut_t.WORK_KINDS
def test_smd_resume_of_a_held_task_still_runs(tmp_path, make):
    """A resume clears ``finished_at``: the task's attempt is open again, so the claim takes it."""
    work_kind, client, submit, _skill = make(tmp_path)
    jid = submit()
    work_kind.task_dir(jid).mkdir(parents=True)
    work_kind._write_state(jid, state="held", claimed=False, finished_at=5.0, resumes=1)
    work_kind._write_state(jid, finished_at=None)
    assert work_kind.claim_next() == jid


def test_set_aside_envelopes_and_holds_are_pruned_after_the_terminal_window(tmp_path, real_work_kind_gate):
    """They hold a firm's request text: gone means gone. The window is the
    terminal workdir's (``wipe_hours``) and starts when the file is set aside."""
    from tasks import retention

    work_kind, client, jid, key = _drafting(tmp_path)
    now = time.time()
    work_kind.clock = lambda: now
    _hold(work_kind, client, jid, key)
    client.rows[jid]["state"] = "failed"
    _prove(work_kind, key)
    assert work_kind.tick() is None
    ended = work_kind.queue / smd_stop.ENDED_DIR / f"{jid}.json"
    hold = work_kind.run_dir / retention.HOLDS_SET_ASIDE / f"drafting-{jid}.json"
    assert ended.is_file() and hold.is_file()
    (work_kind.queue / "q1.json").write_text("{}")  # no ledger row: quarantined
    assert work_kind.tick() is None
    quarantined = work_kind.queue / "quarantine" / "q1.json"
    assert quarantined.is_file()
    other = work_kind.run_dir / retention.HOLDS_SET_ASIDE / "demand-01X.json"  # another kind's, not ours to prune
    other.write_text("{}")
    work_kind.wipe_expired()
    assert ended.is_file() and hold.is_file() and quarantined.is_file(), "inside the window: kept"
    old = now - work_kind.wipe_hours * 3600 - 60
    for p in (ended, hold, quarantined, other):
        os.utime(p, (old, old))
    work_kind.wipe_expired()
    assert not ended.exists() and not hold.exists() and not quarantined.exists()
    assert other.exists()
    assert retention.HOLDS_SET_ASIDE == f"{work_kind_proof.HOLDS_DIR}/{smd_stop.ENDED_DIR}"
    assert smd_stop.ENDED_DIR in retention.SET_ASIDE_DIRS


def test_the_sweep_and_the_daemon_agree_on_what_has_ended():
    assert smd_stop._ended_states() == daemon_mod.TERMINAL
    assert smd_stop.STATE in daemon_mod.TERMINAL


if __name__ == "__main__":  # pragma: no cover
    sys.exit(pytest.main([os.path.abspath(__file__)]))
