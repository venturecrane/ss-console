"""A work run's inputs on disk (2026-12-06, a practice job filled a small disk twice): a source's files are
laid out as hard links, not copies, and the run's folder is gone once its reply is settled; an OS error
while serving one job's call is that job's obstacle, never the runner's end."""

from __future__ import annotations

import errno
import os
import time
from pathlib import Path
from typing import Any

from workrunner.core import steps, store, work
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.worker import WorkerReply
from workrunner.standins.worker import StandinWorker
from workrunner.tests._support import claim, make_runtime, submit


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

    def job(task: Any) -> WorkerReply:
        laid = Path(task["inputs_dir"]) / "matter" / "records.pdf"
        seen.append(os.stat(laid).st_ino == os.stat(source / "records.pdf").st_ino)
        (Path(task["out_dir"]) / "draft.docx").write_bytes(b"PK draft")
        return WorkerReply(ok=True, usage_micros=0)

    rt.ports.doorway = _Folder(source)  # type: ignore[assignment]
    rt.ports.worker = StandinWorker(job)
    job_id = submit(rt, "paper", {"topic": "t", "length": "l"})
    run = steps.begin_attempt(rt, claim(rt, job_id), "survey")
    reads = [{"source": "matter_files", "query": {}, "as": "matter"}]
    reply = work._run(rt, run, "1:1:survey:k:abc", {"brief": "b", "reads": reads, "timeout_s": 60}, 0)
    assert seen == [True]  # the same file, not a copy
    assert [f["name"] for f in reply.content["files"]] == ["draft.docx"]  # kept before the folder went
    assert not any((rt.state_dir / "work" / str(job_id)).iterdir())


def test_an_os_error_in_one_jobs_call_opens_its_help_and_the_runner_goes_on(tmp_path: Path, monkeypatch: Any) -> None:
    rt = make_runtime(tmp_path)
    broken = submit(rt, "paper", {"topic": "broken", "length": "l"})
    fine = submit(rt, "quick_answer", {"question": "fine"})
    real = steps.ctx_read

    def read(rt_: Runtime, run: Any, target: str, query: dict[str, Any]) -> Any:
        if run.job_id == broken:
            raise OSError(errno.ENOSPC, "No space left on device", "/home/ops/workrunner/x/matter.pdf")
        return real(rt_, run, target, query)

    monkeypatch.setattr(steps, "ctx_read", read)
    runner = Runner(rt)
    runner.start()
    deadline = time.monotonic() + 60
    try:
        while (
            store.job(rt.store.conn, broken)["state"] != "waiting_help"
            or store.job(rt.store.conn, fine)["state"] != "finished"
        ):
            assert time.monotonic() < deadline, "the jobs never reached their endings"
            runner.tick()  # an OSError escaping here would fail the test
            runner.wait_io(0.05)
    finally:
        runner.close()
    row = rt.store.conn.execute("SELECT stop_code, tried FROM help_requests WHERE job_id = ?", (broken,)).fetchone()
    assert (row[0], row[1]) == ("runner_defect", "io_failed:ENOSPC")  # the errno name, never the path
