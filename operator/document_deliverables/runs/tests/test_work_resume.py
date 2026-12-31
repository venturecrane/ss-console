"""A work run cut short goes on from what it had written, never from an empty folder (core/resume.py, 2026-12-11).

A made-up kind with two runs in one step (a draft, then a check) is driven in-process on the manual clock.
The worker stand-in writes part of its work and stops at the usage limit, or finishes; each value is
invented and no model is called.
"""

from __future__ import annotations

from pathlib import Path

from document_deliverables.runs.core import resume
from document_deliverables.runs.ports.worker import RESUME_NOTE, WorkerReply, WorkTask
from document_deliverables.runs.tests.test_work_limits import Harness

LIMIT = "usage_limit"


class Partial(Harness):
    """The stand-in worker: each run of a key writes its next part into the out folder; a run named in
    ``stops`` stops at the usage limit after writing its part."""

    def __init__(self, tmp: Path, keys: tuple[str, ...], stops: dict[str, int]) -> None:
        super().__init__(tmp, keys, {})
        self.stops = stops
        self.seen: list[tuple[str, list[str], bool]] = []

    def _task(self, task: WorkTask) -> WorkerReply:
        brief = task["brief"].replace(RESUME_NOTE, "").split()
        key = brief[-1]
        out = Path(task["out_dir"])
        had = sorted(p.name for p in out.iterdir())
        self.seen.append((key, had, RESUME_NOTE in task["brief"]))
        self.runs.append(key)
        (out / f"{key}-part-{len(had) + 1}.txt").write_text("written")
        if self.stops.get(key, 0) > 0:
            self.stops[key] -= 1
            return WorkerReply(ok=False, usage_micros=5, error_code=LIMIT)
        return WorkerReply(ok=True, usage_micros=10)


def test_a_run_stopped_at_the_usage_limit_goes_on_from_what_it_wrote(tmp_path: Path) -> None:
    h = Partial(tmp_path, ("draft",), {"draft": 1})
    try:
        assert h.drive() == "queued"
        assert h.wait_out() == "finished"
    finally:
        h.close()
    assert h.seen == [("draft", [], False), ("draft", ["draft-part-1.txt"], True)]
    assert not list((tmp_path / "work").rglob("resume-*"))  # nothing left once the run finished


def test_a_stopped_run_never_redoes_a_finished_run_of_its_step(tmp_path: Path) -> None:
    """A variation the change was not built from: the step's first run finished, its second stopped twice."""
    h = Partial(tmp_path, ("draft", "check"), {"check": 2})
    try:
        assert h.drive() == "queued"
        assert h.wait_out() == "queued"
        assert h.wait_out() == "finished"
    finally:
        h.close()
    assert h.runs == ["draft", "check", "check", "check"]  # the finished draft replays, never runs again
    assert [s for s in h.seen if s[0] == "check"] == [
        ("check", [], False),
        ("check", ["check-part-1.txt"], True),
        ("check", ["check-part-1.txt", "check-part-2.txt"], True),
    ]


def test_a_run_that_came_back_as_its_answer_leaves_nothing_to_resume(tmp_path: Path) -> None:
    class Run:
        task_id = 7

    class Rt:
        state_dir = tmp_path

    out = tmp_path / "out"
    out.mkdir()
    (out / "half.docx").write_bytes(b"PK")
    resume.settle(Rt, Run, "k", out, "timeout")  # type: ignore[arg-type]
    fresh = tmp_path / "fresh"
    fresh.mkdir()
    assert resume.take(Rt, Run, "k", fresh) and (fresh / "half.docx").read_bytes() == b"PK"  # type: ignore[arg-type]
    resume.settle(Rt, Run, "k", out, None)  # type: ignore[arg-type]
    again = tmp_path / "again"
    again.mkdir()
    assert not resume.take(Rt, Run, "k", again) and list(again.iterdir()) == []  # type: ignore[arg-type]
    assert resume.briefed("do it", True).endswith(RESUME_NOTE + "\n") and resume.briefed("do it", False) == "do it"
