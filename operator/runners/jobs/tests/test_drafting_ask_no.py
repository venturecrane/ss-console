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


def test_a_job_with_no_subject_drafts_from_the_request_verbatim(tmp_path) -> None:
    """FALSIFIER: always add the note and every job's request moves."""
    job = _job(tmp_path)
    assert job.subject == "" and job.request_text == json.loads((job.job_dir / "job.json").read_text())["request_text"]


def test_a_memo_with_a_subject_is_told_which_one_it_is(tmp_path) -> None:
    """r140: the second job drafted from the same full request. FALSIFIER: drop
    ``one_of_two`` and both memos draft the same document."""
    job = _job(tmp_path, document_class="memo", subject="the  comparative fault allocation")
    assert job.request_text.endswith(
        "This document is the one on the comparative fault allocation; "
        "the email's other documents of this kind are drafted separately."
    )


def test_a_set_with_a_subject_is_served_only_to_that_party(tmp_path) -> None:
    """The "only to" line is the scope ``parties`` already reads. FALSIFIER:
    drop it and a set to two parties serves both from each job."""
    from jobs.drafting import parties

    job = _job(tmp_path, document_class="discovery_set", subject="the bus company")
    assert job.request_text.endswith("Serve these sets only to the bus company.")
    cands = parties.candidates(["Metro School District", "Valley Bus Company"])
    assert [c.text for c in parties._scope(job.request_text, cands) or []] == ["Valley Bus Company"]


@pytest.mark.parametrize("bad", [7, "x" * 201])
def test_a_malformed_subject_is_refused(tmp_path, bad) -> None:
    with pytest.raises(job_mod.DraftingJobError):
        _job(tmp_path, subject=bad)
