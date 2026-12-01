"""The finisher's daemon half, review round 2 (2026-12-01): its lock holds
against another process, the file it hands out is proven by the lane's own
base round trip before anything is recorded, and the reader is paid once per
reading. The world is ``test_finisher_finish.py``'s. Every name and matter is
invented."""

from __future__ import annotations

import json

import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import pytest
from test_finisher_finish import JOB, MET, _fin, _kw, _marker_path, world  # noqa: F401 - world is the fixture

from jobs.drafting.finisher import finish, flight, handback


# ---- the lock ---------------------------------------------------------------------------------
HOLDER = """
import fcntl, os, sys, time
fd = os.open(sys.argv[1], os.O_RDONLY)
fcntl.flock(fd, fcntl.LOCK_EX)
open(sys.argv[2], "w").close()
while not os.path.exists(sys.argv[3]):
    time.sleep(0.01)
"""


class _Queue:
    def __init__(self, queue: Path) -> None:
        self.queue = queue


def test_the_lock_holds_against_another_process(tmp_path: Path) -> None:
    """``hand_delivery`` runs in a process of its own: while another process
    holds the lock, a guard here waits. It creates no file in the queue.
    MUTATION: a thread lock (the old ``threading.RLock``) and the guard enters
    at once."""
    queue = tmp_path / "queue"
    queue.mkdir()
    (queue / "01JOB.json").write_text("{}")
    before = sorted(p.name for p in queue.iterdir())
    held, release = tmp_path / "held", tmp_path / "release"
    argv = [sys.executable, "-c", HOLDER, str(queue), str(held), str(release)]
    proc = subprocess.Popen(argv)  # noqa: S603 - this test's own script and tmp paths, no outside input
    try:
        end = time.monotonic() + 10
        while not held.exists() and time.monotonic() < end:
            time.sleep(0.01)
        assert held.exists()
        entered: list[float] = []

        def take() -> None:
            with flight.guard(_Queue(queue), "01JOB"):
                entered.append(time.monotonic())

        t = threading.Thread(target=take)
        t.start()
        time.sleep(0.4)
        assert entered == []  # the other process holds it
        released = time.monotonic()
        release.write_text("")
        t.join(10)
        assert entered and entered[0] >= released
    finally:
        release.write_text("")
        proc.wait(10)
    assert sorted(p.name for p in queue.iterdir()) == before


def test_the_lock_excludes_two_threads_of_one_process(tmp_path: Path) -> None:
    queue = tmp_path / "queue"
    queue.mkdir()
    d, inside, most = _Queue(queue), [0], [0]

    def take() -> None:
        for _ in range(20):
            with flight.guard(d, "01JOB"):
                inside[0] += 1
                most[0] = max(most[0], inside[0])
                time.sleep(0.001)
                inside[0] -= 1

    ts = [threading.Thread(target=take) for _ in range(4)]
    [t.start() for t in ts]
    [t.join(10) for t in ts]
    assert most[0] == 1


def test_a_queue_not_yet_made_takes_no_lock_and_makes_no_directory(tmp_path: Path) -> None:
    d = _Queue(tmp_path / "none")
    with flight.guard(d, "01JOB"):
        pass
    assert not (tmp_path / "none").exists()


# ---- the base proof at inputs ---------------------------------------------------------------
def test_a_base_that_does_not_read_back_is_refused_at_inputs_with_nothing_kept(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hand-back pins the file handed out as the lane's base, past its
    ``revise-base`` proof, so ``inputs`` runs that proof (the lane's own
    function, with the firm's rules) before it records anything: a file that
    does not read back is refused ``revise_base_unproven`` and nothing is kept.
    MUTATION: drop ``_prove_base`` from ``finish.inputs`` and the file is handed
    out and pinned unproven."""
    from jobs.drafting.revise import basefile

    lane, seat = world
    calls: list[str] = []
    real = basefile.base_unproven

    def moved(filed: Path, rules: Any, out: Path) -> tuple[str, list[str]]:
        md, why = real(filed, rules, out)
        calls.append(md)
        assert why == []  # the real proof passes this file; the seat's file moves an element
        return md, ["1 element(s) moved on a round trip"]

    monkeypatch.setattr(basefile, "base_unproven", moved)
    with pytest.raises(finish.Stop) as exc:
        finish.inputs(lane, JOB, **_kw(seat))
    assert exc.value.error == "revise_base_unproven" and calls
    here = lane.job_dir(JOB) / "finisher"
    assert [p.name for p in here.iterdir() if p.is_file()] == []  # no inputs.json, base or notes kept
    assert not _marker_path(lane).exists()


# ---- the reader, paid once ------------------------------------------------------------------
def test_a_hand_back_cut_short_before_its_record_reuses_the_readers_verdict(
    world: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The hand-back stops after the reader passed it and before its record
    (the seat stopped mid-write); the same rows again are read once in all.
    MUTATION: drop the kept verdict in ``reading.read_once`` and the reader is
    paid twice for one reading."""
    lane, seat = world
    reads: list[str] = []

    def counted(_d: Any, _j: str) -> Any:
        def ask(stage: str, system: str, user: str, max_tokens: int) -> str:
            reads.append(stage)
            return MET

        return ask

    finish.inputs(lane, JOB, **_kw(seat))
    real = handback._pin
    monkeypatch.setattr(handback, "_pin", lambda *a: (_ for _ in ()).throw(OSError("the seat stopped")))
    with pytest.raises(OSError):
        _fin(lane, seat, ask_factory=counted)
    assert len(reads) == 1 and not (lane.job_dir(JOB) / "finisher" / handback.RECORD).exists()
    monkeypatch.setattr(handback, "_pin", real)
    got = _fin(lane, seat, ask_factory=counted)
    assert got["outcome"] == "handed_back" and _marker_path(lane).is_file()
    assert len(reads) == 1  # one reading, paid once


def test_a_reading_that_did_not_happen_is_never_kept(world: Any) -> None:
    lane, seat = world
    finish.inputs(lane, JOB, **_kw(seat))

    def broken(_d: Any, _j: str) -> Any:
        raise OSError("no firm config")

    with pytest.raises(finish.Stop):
        _fin(lane, seat, ask_factory=broken)
    assert not list((lane.job_dir(JOB) / "finisher").glob("*/reader.json"))
    got = _fin(lane, seat)
    assert got["outcome"] == "handed_back"
    assert json.loads(next((lane.job_dir(JOB) / "finisher").glob("*/reader.json")).read_text()) == []
