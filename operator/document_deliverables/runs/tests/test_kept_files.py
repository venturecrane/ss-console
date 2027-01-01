"""Kept files refuse what no row reaches: another task's reference, bytes changed on disk, a planted link."""

from __future__ import annotations

import base64
import os
from pathlib import Path

import pytest

from document_deliverables.runs.core import cli, kept, steps
from document_deliverables.runs.core.runtime import CtxRefused, Runtime, StepRun
from document_deliverables.runs.ports.errors import WorkDeferred
from document_deliverables.runs.tests._support import claim, submit

_INPUTS = {"wanted": "w", "turns": ["finish"], "note": "n"}


def _run(rt: Runtime) -> StepRun:
    task = submit(rt, "lookup", dict(_INPUTS))
    return steps.begin_attempt(rt, claim(rt, task), "survey")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def test_kept_files_refuse_another_task_changed_bytes_and_a_link(rt: Runtime) -> None:
    mine, other = _run(rt), _run(rt)
    ref = kept.ctx_keep(rt, mine, "a.txt", _b64(b"held bytes"))
    assert kept.ctx_keep(rt, mine, "b.txt", _b64(b"held bytes"))["sha256"] == ref["sha256"]
    task_dir = rt.state_dir / "kept" / str(mine.task_id)
    assert [p.name for p in task_dir.iterdir()] == [ref["sha256"]]  # the same bytes, stored once
    assert base64.b64decode(kept.ctx_kept(rt, mine, dict(ref))) == b"held bytes"

    with pytest.raises(CtxRefused, match="kept no file"):
        kept.ctx_kept(rt, other, dict(ref))

    path = task_dir / ref["sha256"]
    path.write_bytes(b"held bytez")
    with pytest.raises(CtxRefused, match="no longer matches"):
        kept.ctx_kept(rt, mine, dict(ref))

    outside = rt.state_dir / "outside.txt"
    outside.write_bytes(b"held bytes")
    path.unlink()
    os.symlink(outside, path)
    with pytest.raises(CtxRefused, match="cannot be read safely"):
        kept.ctx_kept(rt, mine, dict(ref))
    # Keeping again replaces the link with the file itself and never writes through it.
    kept.ctx_keep(rt, mine, "a.txt", _b64(b"held bytes"))
    assert not path.is_symlink() and outside.read_bytes() == b"held bytes"
    assert base64.b64decode(kept.ctx_kept(rt, mine, dict(ref))) == b"held bytes"


def test_a_failed_write_leaves_no_partial_file(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    """Review F1: a disk that fills mid-write leaves nothing behind under the task. Since 2026-12-07 it defers
    the task (``no_space``, test_kept_room.py) rather than failing the step's call; any other write error is
    still a refused call."""
    run = _run(rt)

    def full(fd: int) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(kept.os, "fsync", full)
    with pytest.raises(WorkDeferred, match="no_space"):
        kept.ctx_keep(rt, run, "a.txt", _b64(b"bytes"))
    assert list((rt.state_dir / "kept" / str(run.task_id)).iterdir()) == []

    def denied(fd: int) -> None:
        raise OSError(13, "Permission denied")

    monkeypatch.setattr(kept.os, "fsync", denied)
    with pytest.raises(CtxRefused, match="could not be stored"):
        kept.ctx_keep(rt, run, "a.txt", _b64(b"bytes"))
    assert list((rt.state_dir / "kept" / str(run.task_id)).iterdir()) == []


def test_purge_and_probe_a_task_safe_against_links(rt: Runtime, tmp_path: Path) -> None:
    """Review F2: purge removes the task's kept files and directory, probe counts what remains (non-zero
    exit while any does), and a link planted as a task's directory is refused, never followed or counted 0."""
    run, other = _run(rt), _run(rt)
    kept.ctx_keep(rt, run, "a.txt", _b64(b"one"))
    kept.ctx_keep(rt, run, "b.txt", _b64(b"two"))
    kept.ctx_keep(rt, other, "c.txt", _b64(b"three"))
    state = str(rt.state_dir)
    assert cli.main(["--state-dir", state, "probe-kept", "--job", str(run.task_id)]) == 1
    assert kept.purge_task(rt.state_dir, run.task_id) == 2
    assert not (rt.state_dir / "kept" / str(run.task_id)).exists()
    assert cli.main(["--state-dir", state, "probe-kept", "--job", str(run.task_id)]) == 0
    assert kept.probe_task(rt.state_dir, other.task_id) == 1  # another task's files are untouched

    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep-me").write_bytes(b"x")
    (rt.state_dir / "kept" / "999").symlink_to(outside)
    with pytest.raises(OSError):
        kept.probe_task(rt.state_dir, 999)
    with pytest.raises(OSError):
        kept.purge_task(rt.state_dir, 999)
    assert (outside / "keep-me").exists()
