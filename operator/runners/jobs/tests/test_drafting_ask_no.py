"""An email's second document of one class on a matter (the broker's
``ask_no``, ss-console ``workspace_broker/drafting_ask.py``, 2026-12-03).

Two memos from one email file into two folders; their file names carry the
broker's number, never the model's words. Each test fails if the line it
defends is removed."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from drafting_testkit import make_job
from jobs.drafting import job as job_mod


def _job(tmp_path: Path, **extra) -> job_mod.DraftingJob:
    jd = make_job(tmp_path / "job")
    doc = json.loads((jd / "job.json").read_text())
    (jd / "job.json").write_text(json.dumps({**doc, **extra}))
    return job_mod.load(jd)


def test_a_first_job_reads_as_before(tmp_path) -> None:
    """Example 6, the runner's half: no ``ask_no``, nothing changes.
    FALSIFIER: number every job and every file name moves."""
    job = _job(tmp_path)
    assert job.ask_no == 0 and job.numbered("Memo") == "Memo"


def test_the_second_job_is_numbered_by_code(tmp_path) -> None:
    """FALSIFIER: drop ``numbered`` from ``finish._names`` and two memos from
    one email file under the same names."""
    job = _job(tmp_path, ask_no=1)
    assert job.ask_no == 1 and job.numbered("Memo") == "Memo 2"


@pytest.mark.parametrize("bad", [-1, True, "1", 1.5])
def test_a_malformed_number_is_refused(tmp_path, bad) -> None:
    with pytest.raises(job_mod.DraftingJobError):
        _job(tmp_path, ask_no=bad)
