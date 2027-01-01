"""What a step keeps never fills the volume (2026-12-07): a chronology's exhibits filled a workspace volume and
the keep failed as "kept file could not be stored: OSError", a refused call the step failed on. Now a keep that
would pass the spare, or meets a full disk while it writes, defers the task (``no_space``): not an attempt,
nothing half written, the sitting ended so the driver holds it ``no_space``.
"""

from __future__ import annotations

import base64
import errno
import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from document_deliverables.runs.core import kept, steps, store, work
from document_deliverables.runs.core.runtime import Runtime, StepRun
from document_deliverables.runs.ports.errors import WorkDeferred
from document_deliverables.runs.tests._support import claim, submit
from document_deliverables.support import sitting_end


def _run(rt: Runtime) -> StepRun:
    task = submit(rt, "lookup", {"wanted": "w", "turns": ["finish"], "note": "n"})
    return steps.begin_attempt(rt, claim(rt, task), "survey")


def _free(monkeypatch: pytest.MonkeyPatch, room: int) -> None:
    usage = SimpleNamespace(total=1 << 40, used=0, free=kept.KEEP_SPARE_BYTES + room)
    monkeypatch.setattr(kept.shutil, "disk_usage", lambda _path: usage)


def _nothing_kept(rt: Runtime, run: StepRun) -> bool:
    folder = rt.state_dir / "kept" / str(run.task_id)
    return not folder.exists() or list(folder.iterdir()) == []


def test_a_kept_file_past_the_room_left_defers_the_task_before_a_byte_is_copied(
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


def test_bytes_kept_past_the_room_left_defer_the_task(rt: Runtime, monkeypatch: pytest.MonkeyPatch) -> None:
    run = _run(rt)
    _free(monkeypatch, 10)
    with pytest.raises(WorkDeferred, match="no_space"):
        kept.ctx_keep(rt, run, "a.txt", base64.b64encode(b"x" * 100).decode())
    assert _nothing_kept(rt, run)


def test_a_full_disk_mid_copy_defers_the_task_and_leaves_no_partial(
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
    assert run.task_id in rt.out_of_time  # this runner never claims it again: the sitting ends
    assert work.deferral(rt.store.conn, run.task_id)["code"] == "no_space"  # type: ignore[index]
    assert sitting_end.deferred_ending(rt.store.conn, run.task_id, "exhibits_3", "exhibits_3") == "no_space"
    assert str(store.task(rt.store.conn, run.task_id)["state"]) == "queued"


def test_a_resume_after_no_space_keeps_each_part_once_and_needs_room_only_for_the_new(
    rt: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review 2026-12-07: a resume re-kept every part already kept, used up the room SMD freed, and deferred
    # again at the same place, forever. A file already kept by its sha256 is neither copied nor asked room for.
    run = _run(rt)
    folder = Path(kept.ctx_scratch(rt, run))
    (folder / "part-1.pdf").write_bytes(b"1" * 5_000)
    (folder / "part-2.pdf").write_bytes(b"2" * 3_000)
    budget = {"room": 7_000}

    def disk(_path: object) -> SimpleNamespace:
        held = sum(p.stat().st_size for p in (rt.state_dir / "kept" / str(run.task_id)).glob("*"))
        return SimpleNamespace(total=1 << 40, used=0, free=kept.KEEP_SPARE_BYTES + budget["room"] - held)

    monkeypatch.setattr(kept.shutil, "disk_usage", disk)
    kept.ctx_keep_file(rt, run, "Exhibit 1 - Ortho (part 1).pdf", "part-1.pdf")
    with pytest.raises(WorkDeferred, match="no_space"):
        kept.ctx_keep_file(rt, run, "Exhibit 1 - Ortho (part 2).pdf", "part-2.pdf")
    budget["room"] += 1_000  # SMD frees exactly what part 2 still needs
    kept.ctx_keep_file(rt, run, "Exhibit 1 - Ortho (part 1).pdf", "part-1.pdf")  # the resume keeps part 1 again
    kept.ctx_keep_file(rt, run, "Exhibit 1 - Ortho (part 2).pdf", "part-2.pdf")
    stored = sorted(p.stat().st_size for p in (rt.state_dir / "kept" / str(run.task_id)).iterdir())
    assert stored == [3_000, 5_000]  # one copy of each part


def test_a_paid_runs_file_on_a_full_volume_holds_the_step_and_the_resume_keeps_it_without_paying_again(
    rt: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Review 2026-12-07, finding 5: a work run's file met a full volume and came back as "work file could not
    # be stored: OSError" in files_refused, and the kind failed or retried on a missing file. The paid reply
    # is still settled (2026-12-06), the step defers ``no_space`` without counting an attempt, and the
    # resume replays the reply free and keeps the file before the kind sees it.
    from document_deliverables.runs.core import executor
    from document_deliverables.runs.ports.worker import WorkerReply
    from document_deliverables.runs.standins.worker import StandinWorker

    runs: list[int] = []
    draft = b"PK the draft" * 400

    def run(task: Any) -> WorkerReply:
        runs.append(1)
        (Path(task["out_dir"]) / "draft.docx").write_bytes(draft)
        return WorkerReply(ok=True, usage_micros=250)

    rt.ports.worker = StandinWorker(run)
    task_id = submit(rt, "paper", {"topic": "t", "length": "l"})
    claimed = claim(rt, task_id, cursor="gather")
    attempts = int(store.task(rt.store.conn, task_id)["attempt"])
    run = steps.begin_attempt(rt, claimed, "gather")
    full = {"on": True}
    real_copy = kept._copy_at

    def copy(dir_fd: int, name: str, source: Any) -> None:
        if full["on"]:
            raise OSError(errno.ENOSPC, "No space left on device")
        real_copy(dir_fd, name, source)

    monkeypatch.setattr(kept, "_copy_at", copy)
    ask = {"name": "work", "args": {"call_key": "draft", "brief": "draft it", "reads": [], "timeout_s": 60}}
    assert executor.serve(rt, run, ask).get("raise") == "deferred"  # the kind never sees a missing file
    assert run.deferred == "no_space" and runs == [1]
    settled = rt.store.conn.execute(
        "SELECT COUNT(*) FROM calls WHERE job_id = ? AND settled IS NOT NULL", (task_id,)
    ).fetchone()[0]
    assert settled == 1  # paid for and settled, whatever became of its file
    assert work.on_deferred(rt, run) == "release"
    assert int(store.task(rt.store.conn, task_id)["attempt"]) == attempts  # not counted as an attempt
    assert run.task_id in rt.out_of_time  # the sitting ends
    assert sitting_end.deferred_ending(rt.store.conn, task_id, "gather", "gather") == "no_space"

    full["on"] = False  # SMD frees the volume; the next sitting claims the task at the same step
    again = steps.begin_attempt(rt, claim(rt, task_id), "gather")
    reply = executor.serve(rt, again, ask)["ok"]
    assert runs == [1]  # replayed from the calls table, never run or paid again
    assert reply["content"]["files_refused"] == []
    (ref,) = reply["content"]["files"]
    assert ref["name"] == "draft.docx"
    assert kept.read_kept(rt.state_dir, task_id, ref) == draft


def test_a_resume_with_no_room_yet_defers_again_and_a_file_lost_meanwhile_is_named_refused(
    rt: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    from document_deliverables.runs.core import executor
    from document_deliverables.runs.ports.worker import WorkerReply
    from document_deliverables.runs.standins.worker import StandinWorker

    def run(task: Any) -> WorkerReply:
        (Path(task["out_dir"]) / "a.docx").write_bytes(b"a" * 3_000)
        (Path(task["out_dir"]) / "b.docx").write_bytes(b"b" * 3_000)
        return WorkerReply(ok=True, usage_micros=250)

    rt.ports.worker = StandinWorker(run)
    task_id = submit(rt, "paper", {"topic": "t", "length": "l"})
    ask = {"name": "work", "args": {"call_key": "draft", "brief": "draft it", "reads": [], "timeout_s": 60}}
    _free(monkeypatch, 1_000)  # room for neither file
    run = steps.begin_attempt(rt, claim(rt, task_id, cursor="gather"), "gather")
    assert executor.serve(rt, run, ask).get("raise") == "deferred"
    work.on_deferred(rt, run)
    again = steps.begin_attempt(rt, claim(rt, task_id), "gather")
    assert executor.serve(rt, again, ask).get("raise") == "deferred"  # still no room: held again
    assert again.deferred == "no_space"
    work.on_deferred(rt, again)
    lost = rt.state_dir / "kept" / str(task_id) / (".pending-" + hashlib.sha256(b"b" * 3_000).hexdigest())
    lost.unlink()  # gone before the resume
    _free(monkeypatch, 10_000)
    third = steps.begin_attempt(rt, claim(rt, task_id), "gather")
    content = executor.serve(rt, third, ask)["ok"]["content"]
    assert [f["name"] for f in content["files"]] == ["a.docx"]
    assert [f["name"] for f in content["files_refused"]] == ["b.docx"]
    assert not list((rt.state_dir / "kept" / str(task_id)).glob(".pending-*"))
