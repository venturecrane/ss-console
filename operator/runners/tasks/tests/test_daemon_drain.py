"""A Machine stop drains EVERY kind of work, the chronology among them (ADR 0103).

Every kind of work runs on its own thread, started from ``lanes.WORK_KINDS`` the same way;
the main thread only supervises, so the stop signal lands there and the exit is
``STOPPED_EXIT``, which the entrypoint does not respawn on (the 2026-10-15
wake_lost class). This runs the REAL ``daemon.main`` in its own process with
every kind of work really built and started: only each kind's ``tick`` is a test double,
one that holds a "task" until the stop and then takes a while to checkpoint it.
The parent sends SIGTERM, as the entrypoint supervisor does to
``SMD_TASKS_LOOP_PID``.

FALSIFIER: drop ``child_mod.join_lanes`` from ``main`` and the process exits
before the kinds' checkpoints land (they are daemon threads): no ``drained-*``
file is written. Start a kind of work anywhere but ``start_lanes`` and its
``started-*`` file never appears.
"""

from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from tasks import daemon, work_kind_modules, quiesce

#: What each kind of work double spends checkpointing after the stop, and the drain
#: budget the daemon is given (``SMD_DRAIN_SECONDS``).
CHECKPOINT_SECONDS = 0.5
DRAIN_SECONDS = 6.0

_CHILD = r"""
import inspect, json, os, sys, time
from pathlib import Path

from tasks import daemon, work_kind_modules

run = Path(sys.argv[1])
CHECKPOINT = float(sys.argv[2])


class Client:
    def _request(self, payload):
        return {}


def fake_tick(self):
    started = run / f"started-{self.WORK_KIND}"
    if started.exists():
        return None
    started.write_text("1")
    while not self.stopping():
        time.sleep(0.01)
    stopped_at = time.monotonic()
    time.sleep(CHECKPOINT)  # the lane's child checkpointing
    (run / f"drained-{self.WORK_KIND}").write_text(json.dumps({"after_stop": time.monotonic() - stopped_at}))
    return None


for name in work_kind_modules.WORK_KINDS:
    mod = work_kind_modules._module(name)
    for _n, cls in inspect.getmembers(mod, inspect.isclass):
        if cls.__module__ == mod.__name__ and cls.__dict__.get("WORK_KIND"):
            cls.tick = fake_tick

daemon.build = lambda: daemon.Daemon(
    run_dir=run, broker=Client(), runner_cmd=[], customer_slug="example", cgroup_root=run / "cg"
)
sys.exit(daemon.main([]))
"""

#: Every queued kind's queue env (the note kind of work has none, the chronology reads
#: ``<run_dir>/queue``), set as the entrypoint sets them for an authored kind of work.
QUEUE_ENVS = (
    "SMD_DEMAND_QUEUE_DIR",
    "SMD_DRAFTING_QUEUE_DIR",
    "SMD_LITIGATION_QUEUE_DIR",
    "SMD_NEGOTIATION_QUEUE_DIR",
)


def _work_kind_names() -> list[str]:
    import inspect

    out = []
    for name in work_kind_modules.WORK_KINDS:
        mod = work_kind_modules._module(name)
        out += [
            c.__dict__["WORK_KIND"]
            for _n, c in inspect.getmembers(mod, inspect.isclass)
            if c.__module__ == mod.__name__ and c.__dict__.get("WORK_KIND")
        ]
    return out


def _wait_for(pred, timeout: float) -> bool:
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if pred():
            return True
        time.sleep(0.05)
    return pred()


def test_sigterm_drains_every_work_kind_and_exits_stopped(tmp_path: Path) -> None:
    names = _work_kind_names()
    assert len(names) == len(work_kind_modules.WORK_KINDS) == 5 and "medchron" in names
    run = tmp_path / "run"
    run.mkdir()
    env = {k: v for k, v in os.environ.items() if k not in (work_kind_modules.AUTHORED_ENV,)}
    env.update({q: str(tmp_path / q.lower()) for q in QUEUE_ENVS})
    env.update(SMD_DRAIN_SECONDS=str(DRAIN_SECONDS), SMD_TASKS_POLL_SECONDS="0.05", SMD_TASKS_LOG_LEVEL="WARNING")
    for q in QUEUE_ENVS:
        Path(env[q]).mkdir()
    proc = subprocess.Popen(  # noqa: S603 - argv is this interpreter and a literal script; no untrusted input
        [sys.executable, "-c", _CHILD, str(run), str(CHECKPOINT_SECONDS)],
        cwd=tempfile.gettempdir(),
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        up = _wait_for(lambda: all((run / f"started-{n}").exists() for n in names), 60)
        assert up, f"lanes not all started: {sorted(p.name for p in run.iterdir())}"
        proc.send_signal(signal.SIGTERM)
        t0 = time.monotonic()
        _out, err = proc.communicate(timeout=DRAIN_SECONDS + 30)
        took = time.monotonic() - t0
    finally:
        if proc.poll() is None:
            proc.kill()
    assert proc.returncode == daemon.STOPPED_EXIT == 130, err[-2000:]
    # Every kind's checkpoint landed before the process exited, inside the budget.
    for n in names:
        drained = run / f"drained-{n}"
        assert drained.is_file(), f"{n} was cut off mid-checkpoint"
        assert json.loads(drained.read_text())["after_stop"] < DRAIN_SECONDS
    assert CHECKPOINT_SECONDS <= took < DRAIN_SECONDS


def test_a_live_quiesce_stops_every_work_kind_claiming(tmp_path: Path, monkeypatch) -> None:
    """The quiesce file (``quiesce.py``) the supervisor writes on a Machine stop:
    every kind of work, each built the way ``start_lanes`` builds it, claims nothing
    while it is live, and the envelope stays queued."""
    for q in QUEUE_ENVS:
        (tmp_path / q.lower()).mkdir()
        monkeypatch.setenv(q, str(tmp_path / q.lower()))
    base = daemon.Daemon(run_dir=tmp_path, broker=object(), runner_cmd=[], customer_slug="example")
    (tmp_path / quiesce.NAME).write_text(json.dumps({"until": time.time() + 600, "by": "machine-stop", "reason": "t"}))
    built = []
    for name in work_kind_modules.WORK_KINDS:
        work_kind = work_kind_modules._module(name).build_work_kind(base)
        assert work_kind is not None, name
        work_kind.queue.mkdir(parents=True, exist_ok=True)
        env = work_kind.queue / "01JQUIESCED0000000000000000.json"
        env.write_text("{}")
        assert quiesce.active(work_kind) and work_kind.claim_next() is None, work_kind.WORK_KIND
        assert env.is_file(), f"{work_kind.WORK_KIND} moved a queued envelope while quiesced"
        built.append(work_kind.WORK_KIND)
    assert len(set(built)) == len(work_kind_modules.WORK_KINDS)


def test_a_boot_under_a_surviving_release_marker_claims_and_resumes_nothing(tmp_path: Path, monkeypatch) -> None:
    """2026-11-19 and 11-22: a fleet release restarts the seat with its marker
    standing (the supervisor keeps a live fleet marker across the stop), so the
    new boot's first tick of every claiming kind of work must start no child: not the
    queued envelope, and not the claimed task a restart interrupted. They wait
    for the release to clear its marker. FALSIFIER: drop the quiesce test from
    ``_in_progress`` and the claimed task is run on this tick."""
    for q in QUEUE_ENVS:
        (tmp_path / q.lower()).mkdir()
        monkeypatch.setenv(q, str(tmp_path / q.lower()))
    base = daemon.Daemon(run_dir=tmp_path, broker=object(), runner_cmd=[], customer_slug="example")
    marker = {"until": time.time() + 1800, "by": "fleet:ops@laptop", "reason": "fleet release", "set_at": time.time()}
    (tmp_path / quiesce.NAME).write_text(json.dumps(marker))
    ticked = []
    for name in work_kind_modules.WORK_KINDS:
        work_kind = work_kind_modules._module(name).build_work_kind(base)
        assert work_kind is not None, name
        if not work_kind.CLAIMS:
            continue
        started: list[str] = []
        # Only the steps that would talk to the broker are stood in for; the
        # claim and resume decisions are the kind's own.
        monkeypatch.setattr(work_kind, "run_task", lambda task_id, _s=started: _s.append(task_id) or "done")
        monkeypatch.setattr(work_kind, "dispatch_wakes", lambda: None)
        monkeypatch.setattr(work_kind, "wipe_expired", lambda: [])
        monkeypatch.setattr(work_kind, "poll_requests", lambda: None)
        work_kind.queue.mkdir(parents=True, exist_ok=True)
        env = work_kind.queue / "01JQUEUED00000000000000000.json"
        env.write_text("{}")
        claimed = work_kind.task_dir("01JCLAIMED0000000000000000")
        claimed.mkdir(parents=True, exist_ok=True)
        (claimed / "daemon.json").write_text(json.dumps({"state": "running", "claimed": True, "attempts": 1}))
        assert work_kind.tick() is None, work_kind.WORK_KIND
        assert started == [], f"{work_kind.WORK_KIND} started {started} under a live release marker"
        assert env.is_file(), f"{work_kind.WORK_KIND} claimed a queued envelope under a live release marker"
        assert json.loads((claimed / "daemon.json").read_text())["state"] == "running", work_kind.WORK_KIND
        ticked.append(work_kind.WORK_KIND)
    assert "medchron" in ticked and len(ticked) >= 2
