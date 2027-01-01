"""A work run's inputs on disk (2026-12-06, a practice task filled a small disk twice): a source's files are
laid out as hard links, not copies, and the run's folder is gone once its reply is settled; an OS error
while serving one task's call is that task's obstacle, never the runner's end."""

from __future__ import annotations

import errno
import os
import time
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import steps, store, work
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.worker import WorkerReply
from document_deliverables.runs.standins.worker import StandinWorker
from document_deliverables.runs.tests._support import claim, make_runtime, submit


class _Folder:
    """A Doorway whose one source is a folder on disk."""

    def __init__(self, folder: Path) -> None:
        self.folder = folder

    def read(self, target: str, query: dict[str, Any]) -> Any:
        return {"path": str(self.folder)}


def test_a_runs_inputs_are_links_to_the_source_and_its_folder_goes_once_settled(rt: Runtime, tmp_path: Path) -> None:
    source = tmp_path / "matter"
    source.mkdir()
    (source / "records.pdf").write_bytes(b"%PDF the record")
    seen: list[bool] = []

    def run(task: Any) -> WorkerReply:
        laid = Path(task["inputs_dir"]) / "matter" / "records.pdf"
        seen.append(os.stat(laid).st_ino == os.stat(source / "records.pdf").st_ino)
        (Path(task["out_dir"]) / "draft.docx").write_bytes(b"PK draft")
        return WorkerReply(ok=True, usage_micros=0)

    rt.ports.doorway = _Folder(source)  # type: ignore[assignment]
    rt.ports.worker = StandinWorker(run)
    task_id = submit(rt, "paper", {"topic": "t", "length": "l"})
    run = steps.begin_attempt(rt, claim(rt, task_id), "survey")
    reads = [{"source": "matter_files", "query": {}, "as": "matter"}]
    reply = work._run(rt, run, "1:1:survey:k:abc", {"brief": "b", "reads": reads, "timeout_s": 60}, 0)
    assert seen == [True]  # the same file, not a copy
    assert [f["name"] for f in reply.content["files"]] == ["draft.docx"]  # kept before the folder went
    assert not any((rt.state_dir / "work" / str(task_id)).iterdir())


def test_an_os_error_in_one_tasks_call_opens_its_help_and_the_runner_goes_on(tmp_path: Path, monkeypatch: Any) -> None:
    rt = make_runtime(tmp_path)
    broken = submit(rt, "paper", {"topic": "broken", "length": "l"})
    fine = submit(rt, "quick_answer", {"question": "fine"})
    real = steps.ctx_read

    def read(rt_: Runtime, run: Any, target: str, query: dict[str, Any]) -> Any:
        if run.task_id == broken:
            raise OSError(errno.ENOSPC, "No space left on device", "/home/ops/workrunner/x/matter.pdf")
        return real(rt_, run, target, query)

    monkeypatch.setattr(steps, "ctx_read", read)
    runner = Runner(rt)
    runner.start()
    deadline = time.monotonic() + 60
    try:
        while (
            store.task(rt.store.conn, broken)["state"] != "waiting_help"
            or store.task(rt.store.conn, fine)["state"] != "finished"
        ):
            assert time.monotonic() < deadline, "the jobs never reached their endings"
            runner.tick()  # an OSError escaping here would fail the test
            runner.wait_io(0.05)
    finally:
        runner.close()
    row = rt.store.conn.execute("SELECT stop_code, tried FROM help_requests WHERE job_id = ?", (broken,)).fetchone()
    assert (row[0], row[1]) == ("runner_defect", "io_failed:ENOSPC")  # the errno name, never the path


class _Failing:
    """An outside receiver whose act for one task fails with ``err``."""

    def __init__(self, inner: Any, broken: str, err: BaseException) -> None:
        self.inner, self.broken, self.err = inner, broken, err

    def __getattr__(self, name: str) -> Any:
        return getattr(self.inner, name)

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if idem_key.startswith(self.broken):
            raise self.err
        return self.inner.perform(idem_key, verb, target, payload)


def _two_papers(tmp_path: Path, err: BaseException) -> tuple[Runtime, int]:
    """Two paper tasks to their filing, the first one's act failing with ``err``; returns (rt, broken)."""
    rt = make_runtime(tmp_path)
    rt.ports.library.seed("report", ("example-report-1",))  # type: ignore[attr-defined]
    broken = submit(rt, "paper", {"topic": "broken", "length": "l"})
    fine = submit(rt, "paper", {"topic": "fine", "length": "l"})
    rt.ports.doorway = _Failing(rt.ports.doorway, f"{broken}:", err)  # type: ignore[assignment]
    runner = Runner(rt)
    runner.start()
    deadline = time.monotonic() + 30
    try:
        while (
            store.task(rt.store.conn, broken)["state"] != "waiting_help"
            or store.task(rt.store.conn, fine)["state"] != "finished"
        ):
            assert time.monotonic() < deadline, "the jobs never reached their endings"
            runner.tick()
            runner.wait_io(0.05)
    finally:
        runner.close()
    return rt, broken


def test_a_disk_fault_while_the_tick_sends_an_act_is_that_tasks_defect_not_a_skipped_phase(rt: Runtime) -> None:
    """The tick's own sending phase meets a receiver that fails on its own disk (its record unreadable): the
    fault is that task's, raised as its defect (help, io_failed:<errno>), never swallowed as a phase with no
    task to blame, which left the act pending and the runner never idle."""
    from document_deliverables.runs.core import effects
    from document_deliverables.runs.core.runner import defect_detail
    from document_deliverables.runs.core.runtime import RunnerDefect

    task_id = submit(rt, "paper", {"topic": "t", "length": "l"})
    site = effects.ActSite(task_id, 1, "file", "h" * 16, ("file_note",))
    with rt.store.tx() as conn:
        effects.stage_acts(rt, conn, site, [{"key": "file_note", "target": "notes", "payload": {}}], now=rt.now())

    class _Unreadable:
        def perform(self, *_a: Any) -> dict[str, Any]:
            raise OSError(errno.EIO, "Input/output error", "/home/ops/workrunner/x/filed.json")

    rt.ports.doorway = _Unreadable()  # type: ignore[assignment]
    try:
        effects.send_outbox(rt)
        raised: BaseException | None = None
    except RunnerDefect as exc:
        raised = exc
    assert isinstance(raised, RunnerDefect) and raised.task_id == task_id
    assert defect_detail(raised) == "io_failed:EIO"


def test_an_act_its_receiver_cannot_do_or_know_is_unknown_at_once_and_help_is_asked_once(tmp_path: Path) -> None:
    from document_deliverables.runs.ports.errors import NotSupported

    rt, broken = _two_papers(tmp_path, NotSupported("the task's folder is not known"))
    conn = rt.store.conn
    codes = [r[0] for r in conn.execute("SELECT stop_code FROM help_requests WHERE job_id = ?", (broken,))]
    states = [r[0] for r in conn.execute("SELECT state FROM effects WHERE job_id = ? AND act = 'act'", (broken,))]
    assert codes == ["effect_unknown"] and states == ["unknown"]
