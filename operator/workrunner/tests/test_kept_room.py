"""What a step keeps never fills the volume (2026-12-07): a chronology's exhibits filled a workspace volume and
the keep failed as "kept file could not be stored: OSError", a refused call the step failed on. Now a keep that
would pass the spare, or meets a full disk while it writes, defers the job (``no_space``): not an attempt,
nothing half written, the sitting ended so the driver holds it ``no_space``.
"""

from __future__ import annotations

import base64
import errno
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from workrunner.core import kept, steps, store, work
from workrunner.core.runtime import Runtime, StepRun
from workrunner.ports.errors import WorkDeferred
from workrunner.tests._support import claim, submit
from workrunner_adapters import sitting_end


def _run(rt: Runtime) -> StepRun:
    job = submit(rt, "lookup", {"wanted": "w", "turns": ["finish"], "note": "n"})
    return steps.begin_attempt(rt, claim(rt, job), "survey")


def _free(monkeypatch: pytest.MonkeyPatch, room: int) -> None:
    usage = SimpleNamespace(total=1 << 40, used=0, free=kept.KEEP_SPARE_BYTES + room)
    monkeypatch.setattr(kept.shutil, "disk_usage", lambda _path: usage)


def _nothing_kept(rt: Runtime, run: StepRun) -> bool:
    folder = rt.state_dir / "kept" / str(run.job_id)
    return not folder.exists() or list(folder.iterdir()) == []


def test_a_kept_file_past_the_room_left_defers_the_job_before_a_byte_is_copied(
    rt: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _run(rt)
    (Path(kept.ctx_scratch(rt, run)) / "exhibit.pdf").write_bytes(b"x" * 5_000)
    _free(monkeypatch, 4_000)
    with pytest.raises(WorkDeferred, match="no_space"):
        kept.ctx_keep_file(rt, run, "Exhibit 1.pdf", "exhibit.pdf")
    assert _nothing_kept(rt, run)
    _free(monkeypatch, 6_000)
    assert kept.ctx_keep_file(rt, run, "Exhibit 1.pdf", "exhibit.pdf")["size"] == 5_000


def test_bytes_kept_past_the_room_left_defer_the_job(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(rt)
    _free(monkeypatch, 10)
    with pytest.raises(WorkDeferred, match="no_space"):
        kept.ctx_keep(rt, run, "a.txt", base64.b64encode(b"x" * 100).decode())
    assert _nothing_kept(rt, run)


def test_a_full_disk_mid_copy_defers_the_job_and_leaves_no_partial(
    rt: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    run = _run(rt)
    (Path(kept.ctx_scratch(rt, run)) / "exhibit.pdf").write_bytes(b"x" * 5_000)

    def full(*_a: Any, **_kw: Any) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")

    monkeypatch.setattr(kept.os, "fsync", full)
    with pytest.raises(WorkDeferred, match="no_space"):
        kept.ctx_keep_file(rt, run, "Exhibit 1.pdf", "exhibit.pdf")
    assert _nothing_kept(rt, run)


def test_a_no_space_deferral_ends_the_sitting_and_the_driver_holds_it(rt: Runtime) -> None:
    run = _run(rt)
    run.deferred = "no_space"
    assert work.on_deferred(rt, run) == "release"
    assert run.job_id in rt.out_of_time  # this runner never claims it again: the sitting ends
    assert work.deferral(rt.store.conn, run.job_id)["code"] == "no_space"  # type: ignore[index]
    assert sitting_end.deferred_ending(rt.store.conn, run.job_id, "exhibits_3", "exhibits_3") == "no_space"
    assert str(store.job(rt.store.conn, run.job_id)["state"]) == "queued"
