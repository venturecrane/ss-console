"""A file the root daemon writes into a job dir must be readable by the
jobs-uid child, whatever the daemon's umask (``jobs/child_file.py``)."""

from __future__ import annotations

import json
import os
import stat

from jobs.child_file import write_for_child
from jobs.medchron import redo_live


def test_the_answer_is_readable_by_others_under_the_daemons_umask(tmp_path):
    job = tmp_path / "jobs" / "J1"
    job.mkdir(parents=True)
    (job / redo_live.ASK).write_text(json.dumps({"nonce": "n1"}), encoding="utf-8")
    old = os.umask(0o027)  # the seat entrypoint's umask, which the daemon inherits
    try:
        assert redo_live.answer(tmp_path / "jobs", lambda _id: "none") == 1
    finally:
        os.umask(old)
    ans = job / redo_live.ANSWER
    assert stat.S_IMODE(ans.stat().st_mode) == 0o644  # was 0o640: the child could not read it
    assert json.loads(ans.read_text(encoding="utf-8")) == {"nonce": "n1", "newer": "none"}
    assert not (job / (redo_live.ANSWER + ".tmp")).exists()


def test_a_plain_write_under_that_umask_is_not_readable_by_others(tmp_path):
    """The falsifier: what the answer was before, so the test above can fail."""
    old = os.umask(0o027)
    try:
        (tmp_path / "f").write_text("x", encoding="utf-8")
        write_for_child(tmp_path / "g", "x")
    finally:
        os.umask(old)
    assert stat.S_IMODE((tmp_path / "f").stat().st_mode) & 0o004 == 0
    assert stat.S_IMODE((tmp_path / "g").stat().st_mode) == 0o644
