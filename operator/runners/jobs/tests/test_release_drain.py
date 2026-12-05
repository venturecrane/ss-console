"""A release pauses a running job instead of waiting for it (``release_drain.py``).

The release tool writes the quiesce marker with ``drain: {lane: fingerprint}``.
A job of a lane that can pause, on a seat whose own fingerprint for the lane
equals the marker's, is asked to checkpoint (the Machine stop's
``.stop-request``), exits 76, stays claimed, writes no failed or held row, is
listed as paused in the lane heartbeat, waits while the marker stands, and
resumes when it goes. Every other case runs on exactly as before.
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

from jobs import (
    child as child_mod,
    job_lanes,
    daemon as daemon_mod,
    lane_fingerprint,
    quiesce,
    release_drain,
    stop_request,
)
from test_stop_cut_short import _chronology, _demand, _drafting, _states

FP = "a1b2c3"

#: The test child: its behaviour read from a file beside it.
CHILD = """
import pathlib, sys, time
mode = (pathlib.Path(__file__).parent / 'child-mode').read_text().strip()
jd = pathlib.Path(sys.argv[1])
if mode == 'checkpoint':
    end = time.time() + 20
    while time.time() < end:
        if (jd / '.stop-request').exists():
            sys.exit(76)
        time.sleep(0.05)
    sys.exit(9)
if mode == 'late':
    # A child whose next checkpoint comes after the release has gone.
    time.sleep(2.5)
    sys.exit(76 if (jd / '.stop-request').exists() else 0)
if mode == 'later':
    # Its next checkpoint comes after the release has gone and the Machine stop came.
    time.sleep(4.5)
    sys.exit(76 if (jd / '.stop-request').exists() else 0)
if mode == 'deaf':
    time.sleep(60)
"""


@pytest.fixture(autouse=True)
def _fingerprints(tmp_path, monkeypatch):
    p = tmp_path / "lane-fingerprints.json"
    p.write_text(json.dumps({"medchron": FP, "drafting": FP, "demand": FP, "records": FP, "casefile": FP}))
    monkeypatch.setenv(lane_fingerprint.ENV, str(p))
    return p


def _marker(lane: Any, drain: Any = None, until: float | None = None) -> None:
    doc: dict[str, Any] = {"until": until if until is not None else lane.clock() + 600, "by": "fleet", "reason": "r"}
    if drain is not None:
        doc["drain"] = drain
    (lane.run_dir / quiesce.NAME).write_text(json.dumps(doc))


def _with(lane: Any, tmp_path: Path, mode: str) -> list[str]:
    script = tmp_path / "release-child" / "child.py"
    script.parent.mkdir(exist_ok=True)
    script.write_text(CHILD)
    (script.parent / "child-mode").write_text(mode)
    own = lane.runner_cmd
    lane.runner_cmd = [os.environ.get("PYTHON", sys.executable), str(script)]
    return own


def _hb(lane: Any) -> dict[str, Any]:
    return json.loads((lane.run_dir / f"{lane.HEARTBEAT}.json").read_text())


# ---- the marker read -------------------------------------------------------------------
@pytest.mark.parametrize(
    ("case", "want"),
    [
        ("no_key", None),
        ("expired", None),
        ("other_lane", None),
        ("mismatch", None),
        ("own_none", None),
        ("own_file_missing", None),
        ("not_a_string", None),
        ("match", FP),
    ],
)
def test_the_marker_read(tmp_path, _fingerprints, case, want):
    d, _b, _s, _k = _chronology(tmp_path)
    drain: Any = {"medchron": FP}
    until = None
    if case == "no_key":
        drain = None
    elif case == "expired":
        until = d.clock() - 1
    elif case == "other_lane":
        drain = {"drafting": FP}
    elif case == "mismatch":
        drain = {"medchron": "ffff"}
    elif case == "own_none":
        _fingerprints.write_text(json.dumps({"drafting": FP}))
    elif case == "own_file_missing":
        _fingerprints.unlink()
    elif case == "not_a_string":
        drain = {"medchron": 7}
    _marker(d, drain, until)
    assert release_drain.wanted(d) == want


def test_a_lane_that_cannot_pause_never_drains(tmp_path):
    lane, _c, _s, _k = _demand(tmp_path)
    assert lane.DRAINS_FOR_RELEASE is False
    _marker(lane, {"demand": FP})
    assert release_drain.wanted(lane) is None


def test_which_lanes_pause():
    """The lanes whose checkpoints were read for this (the report names each)."""
    from jobs import casefile_lane, drafting_lane, litigation_lane, negotiation_lane, records_lane
    from jobs.demand_lane import DemandLane
    from jobs.medchron.lane import MedchronLane

    for cls in (MedchronLane, drafting_lane.DraftingLane, records_lane.RecordsLane, casefile_lane.CasefileLane):
        assert cls.DRAINS_FOR_RELEASE is True, cls
    for cls in (DemandLane, negotiation_lane.NegotiationLane, litigation_lane.LitigationLane):
        assert cls.DRAINS_FOR_RELEASE is False, cls


def test_every_lane_the_fleet_may_pause_says_on_the_seat_that_it_can():
    """The fleet's list (``operator/fleet/drain-lanes.yaml``) and the seat's
    marks agree: a lane the fleet names and the seat does not mark is never
    paused (``release_drain.wanted``), so the release would wait for nothing."""
    from pathlib import Path as _P

    import yaml

    from jobs import casefile_lane, drafting_lane, records_lane
    from jobs.medchron.lane import MedchronLane

    listed = yaml.safe_load((_P(__file__).resolve().parents[3] / "fleet" / "drain-lanes.yaml").read_text())["lanes"]
    marked = {c.LANE for c in (MedchronLane, drafting_lane.DraftingLane, records_lane.RecordsLane,
                                casefile_lane.CasefileLane) if c.DRAINS_FOR_RELEASE}  # fmt: skip
    assert set(listed) == marked


@pytest.mark.parametrize("body", ["", "not json", "[]", '{"medchron": ""}', '{"medchron": null}'])
def test_an_unusable_fingerprint_file_is_none(_fingerprints, body):
    _fingerprints.write_text(body)
    assert lane_fingerprint.own("medchron") is None


# ---- the lane, end to end, with a real child --------------------------------------------
def _start_paused(tmp_path: Path, make: Any) -> tuple[Any, Any, str, list[str]]:
    """A job claimed, its child running, then the release's marker: paused."""
    lane, client, submit, _skill = make(tmp_path)
    submit()
    own = _with(lane, tmp_path, "checkpoint")
    lane.stopping = lambda: False
    real = lane.poll_requests
    armed = {"done": False}

    def poll() -> None:  # the fleet writes its marker once the child is running
        if not armed["done"] and (lane.run_dir / job_lanes.LANE_CHILD_PID[lane.LANE]).exists():
            armed["done"] = True
            _marker(lane, {lane.LANE: FP})
        real()

    lane.poll_requests = poll
    assert lane.tick() == "interrupted"
    lane.poll_requests = real
    jid = next(d.name for d in lane.jobs.iterdir() if (d / "daemon.json").is_file())
    return lane, client, jid, own


def _pause_notes(client: Any) -> list[str]:
    return [j for j, s, f in client.records if s == "running" and f == {"stage": release_drain.PAUSED_STAGE}]


def _moves(client: Any) -> list[str]:
    """The records that move a row's state: every one but the pause note."""
    return [s for _j, s, f in client.records if not (s == "running" and f == {"stage": release_drain.PAUSED_STAGE})]


@pytest.mark.parametrize("make", [_chronology, _drafting], ids=["chronology", "drafting"])
def test_the_paused_job_waits_under_the_marker_then_resumes(tmp_path, make):
    lane, client, jid, own = _start_paused(tmp_path, make)
    st = lane._daemon_state(jid)
    assert st.get("claimed") and st.get("state") not in daemon_mod.TERMINAL
    assert st[release_drain.FIELD]["fingerprint"] == FP and st[release_drain.FIELD]["lane"] == lane.LANE
    assert (lane.job_dir(jid) / stop_request.NAME).is_file()
    # No failed, no held: nothing the firm or triage reads as a failure. A lane
    # with progress notes adds exactly one: the pause, a note the broker applies
    # without a transition (``drafting_progress.is_note``; internal audit row).
    assert _moves(client) == ["running"]
    assert _pause_notes(client) == ([jid] if make is _drafting else [])
    assert not st.get("infra_requeues") and not st.get("wake")
    # While the marker stands: nothing resumes, and the heartbeat lists the pause.
    assert lane.tick() is None
    hb = _hb(lane)
    assert hb["running"] is None and hb["quiesced"] is True
    assert hb["paused_for_release"] == [{"job_id": jid, "lane": lane.LANE, "fingerprint": FP}]
    assert _moves(client) == ["running"]
    # The release ends: the marker goes, the job resumes on the real (fake) runner.
    (lane.run_dir / quiesce.NAME).unlink()
    lane.runner_cmd = own
    assert lane.tick() == "delivered"
    assert _moves(client) == ["running", "running", "delivered"]
    assert len(_pause_notes(client)) == (1 if make is _drafting else 0)
    st = lane._daemon_state(jid)
    assert not st.get(release_drain.FIELD) and not st.get("infra_requeues")
    assert not (lane.job_dir(jid) / stop_request.NAME).exists()
    lane.heartbeat(running=None)
    assert _hb(lane)["paused_for_release"] == []


def test_a_paused_job_resumes_at_boot_once_the_marker_is_gone(tmp_path):
    """The release restarted the seat and cleared its marker: the new daemon resumes it."""
    lane, client, jid, own = _start_paused(tmp_path, _chronology)
    (lane.run_dir / quiesce.NAME).unlink()
    lane.runner_cmd = own
    lane.release_drains.clear()  # a fresh process remembers nothing in memory
    assert lane.tick() == "delivered"
    assert _states(client)[-1] == "delivered"


@pytest.mark.parametrize("why", ["mismatch", "no_drain"])
def test_without_a_matching_drain_the_job_runs_on_and_the_release_waits(tmp_path, why):
    lane, client, submit, _skill = _chronology(tmp_path)
    submit()
    _with(lane, tmp_path, "late")
    lane.stopping = lambda: False
    real = lane.poll_requests

    def poll() -> None:
        if (lane.run_dir / job_lanes.LANE_CHILD_PID[lane.LANE]).exists():
            _marker(lane, {"medchron": "ffff"} if why == "mismatch" else None)
        real()

    lane.poll_requests = poll
    assert lane.tick() != "interrupted"  # exit 0: the child ran to its own end
    jid = next(d.name for d in lane.jobs.iterdir() if (d / "daemon.json").is_file())
    assert not (lane.job_dir(jid) / stop_request.NAME).exists()
    assert not lane._daemon_state(jid).get(release_drain.FIELD)


# ---- run_child itself, with a small lane ----------------------------------------------------
class _Lane:
    """What run_child reads of a lane, and nothing else."""

    LANE = "medchron"
    DRAINS_FOR_RELEASE = True
    heartbeat_seconds = 30.0

    def __init__(self, run_dir: Path) -> None:
        self.run_dir = run_dir
        self._quiesce_logged: set[str] = set()
        self.release_drains: dict[str, str] = {}
        self.drain_seconds = 1.0
        self.stopping = lambda: False
        self.polls = 0
        self.on_poll: Any = None

    def clock(self) -> float:
        return time.time()

    def poll_requests(self) -> None:
        self.polls += 1
        if self.on_poll is not None:
            self.on_poll(self.polls)

    def _beat(self, job_id: str, stop: threading.Event) -> None:
        stop.wait()


def _run(tmp_path: Path, lane: _Lane, mode: str) -> tuple[int, Path]:
    jd = tmp_path / "jobs" / "J1"
    jd.mkdir(parents=True)
    script = tmp_path / "rc" / "child.py"
    script.parent.mkdir()
    script.write_text(CHILD)
    (script.parent / "child-mode").write_text(mode)
    with (tmp_path / "log").open("a") as log:
        code, _ = child_mod.run_child(
            lane, "J1", [sys.executable, str(script), str(jd)], cwd=jd, env=dict(os.environ), log=log,
            pidfile=tmp_path / "child.pid", preexec=None,
        )  # fmt: skip
    return code, jd


def test_the_request_is_written_once_while_the_drain_stands(tmp_path, monkeypatch):
    lane = _Lane(tmp_path)
    _marker(lane, {"medchron": FP})
    writes: list[Path] = []
    real = child_mod.request_stop
    monkeypatch.setattr(child_mod, "request_stop", lambda jd, chown=None: (writes.append(jd), real(jd)))
    code, _jd = _run(tmp_path, lane, "late")
    assert code == 76 and len(writes) == 1 and lane.polls >= 2
    assert lane.release_drains == {"J1": FP}


def test_a_drain_that_goes_before_the_child_took_it_is_withdrawn(tmp_path):
    lane = _Lane(tmp_path)
    _marker(lane, {"medchron": FP})
    lane.on_poll = lambda n: (lane.run_dir / quiesce.NAME).unlink(missing_ok=True) if n == 1 else None
    code, jd = _run(tmp_path, lane, "late")
    assert code == 0  # the child found no request at its next checkpoint: it was never stopped
    assert not (jd / stop_request.NAME).exists()


def test_a_drain_starts_no_terminate_timer_and_a_later_machine_stop_times_from_itself(tmp_path):
    """FALSIFIER: sharing ``requested_at`` with the drain would terminate the
    child the moment the Machine stop arrived (the drain is older than the budget)."""
    lane = _Lane(tmp_path)
    lane.drain_seconds = 1.0
    _marker(lane, {"medchron": FP})
    stop_at = time.monotonic() + 2.5
    lane.stopping = lambda: time.monotonic() >= stop_at
    t0 = time.monotonic()
    code, jd = _run(tmp_path, lane, "deaf")
    ended = time.monotonic()
    assert code != 0  # terminated: a deaf child
    assert ended - t0 >= 2.5 + 0.9  # the 1 s budget ran from the Machine stop, not from the drain
    assert ended - t0 < 15


def test_a_machine_stop_keeps_its_request_when_the_drain_goes(tmp_path):
    lane = _Lane(tmp_path)
    lane.drain_seconds = 30.0
    _marker(lane, {"medchron": FP})

    def poll(n: int) -> None:
        if n == 2:
            lane.stopping = lambda: True
        if n == 3:
            (lane.run_dir / quiesce.NAME).unlink(missing_ok=True)

    lane.on_poll = poll
    code, jd = _run(tmp_path, lane, "late")
    assert code == 76 and (jd / stop_request.NAME).is_file()


def test_a_withdrawn_drain_is_forgotten_so_a_later_machine_stop_is_no_pause(tmp_path):
    """FALSIFIER: kept, ``settle`` recorded a Machine stop's 76 as a release pause."""
    lane = _Lane(tmp_path)
    lane.drain_seconds = 30.0
    _marker(lane, {"medchron": FP})

    def poll(n: int) -> None:
        if n == 2:
            (lane.run_dir / quiesce.NAME).unlink(missing_ok=True)
        if n == 3:
            lane.stopping = lambda: True

    lane.on_poll = poll
    code, _jd = _run(tmp_path, lane, "later")
    assert code == 76 and lane.release_drains == {}


# ---- review fixes: no stale pause ---------------------------------------------------------
class _Settled:
    """What ``settle`` reads of a lane."""

    LANE = "medchron"

    def __init__(self, root: Path) -> None:
        self.root = root
        self.release_drains = {"J1": FP}
        self.state: dict[str, Any] = {"state": "running"}

    def job_dir(self, job_id: str) -> Path:
        return self.root / job_id

    def _daemon_state(self, job_id: str) -> dict[str, Any]:
        return self.state

    def _write_state(self, job_id: str, **kw: Any) -> None:
        self.state.update(kw)

    def _note_paused(self, job_id: str) -> None:
        self.state["noted"] = True

    def clock(self) -> float:
        return 1.0


@pytest.mark.parametrize("request_stands", [True, False])
def test_a_pause_is_recorded_only_while_its_request_stands(tmp_path, request_stands):
    """FALSIFIER: without the check, a request withdrawn before the exit still read as a pause."""
    d = _Settled(tmp_path)
    (tmp_path / "J1").mkdir()
    if request_stands:
        (tmp_path / "J1" / stop_request.NAME).write_text("1")
    release_drain.settle(d, "J1", cut_short=True, terminal=daemon_mod.TERMINAL)
    assert bool(d.state.get(release_drain.FIELD)) is request_stands
    assert d.release_drains == {}


def test_a_paused_job_whose_next_turn_defers_is_no_longer_paused(tmp_path):
    """FALSIFIER: only ``start_run`` cleared it, so a deferral kept the seat busy for the release."""
    lane, _client, jid, _own = _start_paused(tmp_path, _chronology)
    (lane.run_dir / quiesce.NAME).unlink()
    lane.run_job = lambda job_id: "deferred"
    assert lane.tick() == "deferred"
    assert not lane._daemon_state(jid).get(release_drain.FIELD)
    lane.heartbeat(running=None)
    assert _hb(lane)["paused_for_release"] == []


def test_a_job_dir_listing_that_fails_does_not_stop_the_heartbeat():
    class Jobs:
        def is_dir(self) -> bool:
            return True

        def iterdir(self) -> Any:
            raise PermissionError("denied")

    class D:
        LANE = "medchron"
        jobs = Jobs()

    assert release_drain.listed(D(), daemon_mod.TERMINAL) == []


def test_a_withdrawal_that_cannot_unlink_leaves_the_child_running(tmp_path, monkeypatch):
    lane = _Lane(tmp_path)
    lane.release_drains["J1"] = FP
    jd = tmp_path / "J1"
    jd.mkdir()
    real = Path.unlink

    def refuse(self: Path, missing_ok: bool = False) -> None:
        if self.name == stop_request.NAME:
            raise PermissionError("denied")
        real(self, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", refuse)
    assert child_mod.watch_release(lane, "J1", jd, True, machine=False) is False
    assert lane.release_drains == {}
