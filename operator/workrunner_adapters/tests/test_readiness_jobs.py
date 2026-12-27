"""``--jobs``: the sweep replays exactly the job ids given, from any source, with no per-kind pick.

For proving a fix on the exact requests that ended one way in an earlier sweep (the A&P monitor's evidence for
#4617: the jobs that ended ``help_format_role_ambiguous``). Ids only on the command line, never client text.
Every job and request here is invented (test_readiness_sweep.py's fake workspace).
"""

from __future__ import annotations

from pathlib import Path

import pytest

from workrunner_adapters import readiness_sweep
from workrunner_adapters.tests.test_readiness_sweep import (
    CRASH,
    KEPT,
    REACH,
    STOP,
    UPDATE,
    WorkspaceSeat,
    _record,
    _where,
    stand_in,  # noqa: F401 - the fixture this file's tests ask for by name
)


@pytest.mark.usefixtures("stand_in")
def test_exactly_the_given_jobs_are_replayed_and_a_missing_id_is_named(tmp_path: Path) -> None:
    _record(tmp_path)
    where = _where(tmp_path)
    jobs = [CRASH, KEPT, "01JNOSUCHJOBNOSUCHJOBNOSUC"]
    report = readiness_sweep.run(where, WorkspaceSeat(), tmp_path / "out", timeout_s=300.0, jobs=jobs)
    assert set(report["kinds"]) == {"medical_chronology", UPDATE}  # only the kinds of the jobs given
    replayed = {r["job"] for k in report["kinds"].values() for r in k["replays"]}
    assert replayed == {CRASH, KEPT}  # a job of the same kind not named is not run
    assert not replayed & {REACH, STOP} and report["jobs_not_found"] == ["01JNOSUCHJOBNOSUCHJOBNOSUC"]


def test_jobs_take_ids_only_and_the_worker_is_the_stub(tmp_path: Path) -> None:
    with pytest.raises(SystemExit, match="job ids only"):
        readiness_sweep.main(["--firm", "fake-firm", "--out", str(tmp_path / "o"), "--jobs", "please draft it"],
                             seat_of=lambda *_a: WorkspaceSeat())  # fmt: skip
    parser = readiness_sweep.build_parser()
    assert parser.parse_args(["--firm", "f", "--out", "o", "--worker", "stub"]).worker == "stub"
    with pytest.raises(SystemExit):
        parser.parse_args(["--firm", "f", "--out", "o", "--worker", "walled"])
