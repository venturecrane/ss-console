"""A full volume while a page's picture or an exhibit's cut is made holds the sitting; it never ends the run.

On a workspace, 2026-12-07 7:41 PM: a second practice chronology on the same volume died with NoSpace raised
from ``page_image`` once the first run had filled the disk; its run ended instead of being held and resumable.
Both Doorways that make these files (the seat's and a practice case folder's) are served here through the
runner's own serve: the step defers ``no_space``, no attempt is counted, the sitting ends held ``no_space``,
and once the volume has room again the next sitting goes on from the same step.
"""

from __future__ import annotations

import errno
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.runs.core import executor, steps, store, work
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.tests._support import claim, make_runtime, submit
from document_deliverables.support import chron_records, sitting_end
from document_deliverables.support.case_folder import CaseDoorway
from document_deliverables.support.chron_doorway import ChronDoorway
from document_deliverables.support.tests.chron_fakes import FakeTools, fake_pdf


def _records(tmp: Path) -> Path:
    matter = tmp / "matter"
    matter.mkdir()
    (matter / "f1 Ortho.pdf").write_bytes(fake_pdf("page 1", "page 2", "page 3"))
    chron_records.lay_out(matter, tmp / "records", FakeTools())
    return tmp / "records"


def _chron(tmp: Path, records: Path, tools: Any) -> Any:
    return ChronDoorway(
        seat=lambda op, args: {"ok": False}, matter="M-1", matter_id="m-1", folders={"records": records},
        home=tmp / "home", unit="whitcombe", state_dir=tmp / "state", tools=tools,
    )  # fmt: skip


def _case(tmp: Path, records: Path, tools: Any) -> Any:
    return CaseDoorway(
        matter="M-1", folders={"records": records}, filed=tmp / "out" / "filed", state_dir=tmp, tools=tools
    )


class FullOnWrite(FakeTools):
    """A picture or a cut that meets a full disk while it writes, until ``full`` is turned off."""

    full = True

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        if self.full:
            raise OSError(errno.ENOSPC, "No space left on device")
        super().render(pdf, page, dest)

    def cut(self, pieces: Any, dest: Path) -> None:
        if self.full:
            raise OSError(errno.ENOSPC, "No space left on device")
        super().cut(pieces, dest)


def _past_the_spare(monkeypatch: pytest.MonkeyPatch, tools: FullOnWrite) -> None:
    """No room past the volume's spare while ``tools.full``: ``ensure_room`` refuses before a byte is written."""
    real = chron_records.shutil.disk_usage

    def usage(path: Any) -> Any:
        got = real(path)
        return type(got)(got.total, got.total, 0) if tools.full else got

    monkeypatch.setattr(chron_records.shutil, "disk_usage", usage)


READS = {
    "page_image": {"matter": "M-1", "file": "f1", "page": 2},
    "cut_pages": {"matter": "M-1", "file": "f1", "pages": [1, 3]},
}


@pytest.mark.parametrize("door", [_chron, _case], ids=["seat", "case folder"])
@pytest.mark.parametrize("target", sorted(READS))
@pytest.mark.parametrize("where", ["before writing", "while writing"])
def test_a_full_volume_holds_the_sitting_and_the_next_goes_on_from_the_same_step(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, door: Any, target: str, where: str
) -> None:
    tools = FullOnWrite()
    rt: Runtime = make_runtime(tmp_path / "rt")
    rt.ports.doorway = door(tmp_path, _records(tmp_path), tools)
    if where == "before writing":
        _past_the_spare(monkeypatch, tools)
    task_id = submit(rt, "paper", {"topic": "t", "length": "l"})
    claimed = claim(rt, task_id, cursor="gather")
    attempts = int(store.task(rt.store.conn, task_id)["attempt"])
    run = steps.begin_attempt(rt, claimed, "gather")
    ask = {"name": "read", "args": {"target": target, "query": READS[target]}}

    assert executor.serve(rt, run, ask) == {"raise": "deferred", "detail": "no_space"}
    assert run.deferred == "no_space"
    assert work.on_deferred(rt, run) == "release"
    task = store.task(rt.store.conn, task_id)
    assert (str(task["state"]), str(task["cursor_step"]), int(task["attempt"])) == ("queued", "gather", attempts)
    assert task_id in rt.out_of_time  # this sitting claims it no more
    assert sitting_end.deferred_ending(rt.store.conn, task_id, "gather", "gather") == "no_space"

    tools.full = False  # SMD frees the volume; the next sitting claims the task where it was
    again = steps.begin_attempt(rt, claim(rt, task_id), "gather")
    assert Path(executor.serve(rt, again, ask)["ok"]["path"]).is_file()
