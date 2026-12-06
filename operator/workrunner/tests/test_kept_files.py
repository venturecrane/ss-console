"""Kept files refuse what no row reaches: another job's reference, bytes changed on disk, a planted link."""

from __future__ import annotations

import base64
import os

import pytest

from workrunner.core import kept, steps
from workrunner.core.runtime import CtxRefused, Runtime, StepRun
from workrunner.tests._support import claim, submit

_INPUTS = {"wanted": "w", "turns": ["finish"], "note": "n"}


def _run(rt: Runtime) -> StepRun:
    job = submit(rt, "lookup", dict(_INPUTS))
    return steps.begin_attempt(rt, claim(rt, job), "survey")


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def test_kept_files_refuse_another_job_changed_bytes_and_a_link(rt: Runtime) -> None:
    mine, other = _run(rt), _run(rt)
    ref = kept.ctx_keep(rt, mine, "a.txt", _b64(b"held bytes"))
    assert kept.ctx_keep(rt, mine, "b.txt", _b64(b"held bytes"))["sha256"] == ref["sha256"]
    job_dir = rt.state_dir / "kept" / str(mine.job_id)
    assert [p.name for p in job_dir.iterdir()] == [ref["sha256"]]  # the same bytes, stored once
    assert base64.b64decode(kept.ctx_kept(rt, mine, dict(ref))) == b"held bytes"

    with pytest.raises(CtxRefused, match="kept no file"):
        kept.ctx_kept(rt, other, dict(ref))

    path = job_dir / ref["sha256"]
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
