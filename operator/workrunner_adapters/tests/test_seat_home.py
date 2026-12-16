"""A seat job's home on the workspace: matter files it could not fetch are never silent, a full disk is
its own ending, and delivered work is kept as the workspace keeps all delivered work (2026-12-06)."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any, cast

import pytest

from workrunner_adapters import seat_calls, seat_home, seat_job
from workrunner_adapters.tests.test_seat_job import JOB, FakeSeat, _run

REPO = Path(__file__).resolve().parents[3]


def _pulled(tmp_path: Path, rows: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch) -> tuple[dict, Path]:
    """op_pull_matter over ``rows`` as jobs.matter.pull would answer them."""
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    dest = tmp_path / "inputs" / "matter"
    dest.mkdir(parents=True)
    monkeypatch.setattr(seat, "_pull", lambda *_a: rows)
    return seat("pull_matter", {"matter_id": "m-1", "dest": str(dest)}), dest


def test_a_matter_file_that_could_not_be_fetched_is_listed_for_the_drafter_and_counted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = tmp_path / "downloaded"  # where jobs.matter.pull left the file (it runs before the move)
    cache.mkdir(parents=True)
    (cache / "1.pdf").write_bytes(b"%PDF one")
    rows = [
        {"id": "1", "name": "Intake", "ext": ".pdf", "ok": True, "path": str(cache / "1.pdf")},
        {"id": "2", "name": "Scan of records", "ext": ".pdf", "ok": False, "error": "HTTP 403", "http_status": 403},
        {"id": "3", "name": "Copy", "ext": ".pdf", "ok": True, "duplicate_of": "1", "path": str(cache / "1.pdf")},
    ]
    got, dest = _pulled(tmp_path, rows, monkeypatch)
    assert got == {"ok": True, "files": 2, "not_read": [{"name": "Scan of records.pdf", "why": "refused"}]}
    assert (
        sorted(p.name for p in dest.iterdir()) == ["1 Intake.pdf", "3 Copy.pdf"] and not (cache / "1.pdf").exists()
    )  # moved

    seat_home.note_not_read(dest, tmp_path, got["not_read"])
    listed = (dest / seat_home.NOT_READ).read_text()
    assert "Scan of records.pdf - the practice system refused to give it" in listed
    assert json.loads((tmp_path / "pull.json").read_text()) == {"not_read": 1}

    full = [{"id": "4", "name": "Big", "ext": ".pdf", "ok": False, "error": "[Errno 28] No space left on device"}]
    got, _ = _pulled(tmp_path / "again", full, monkeypatch)
    assert got["error"] == "no_space"  # its own ending (seat_job: inputs_no_space), never a partial draft


class _NoSpace(FakeSeat):
    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "pull_matter":
            self.ops.append(op)
            return {"ok": False, "error": "no_space", "files": 0}
        return super().__call__(op, args)


def test_a_full_disk_during_the_pull_ends_the_run_with_its_own_code(tmp_path: Path) -> None:
    seat = _NoSpace()
    assert _run(tmp_path, seat, "ok") == "inputs_no_space"
    assert "file" not in seat.ops


def test_delivered_work_is_marked_for_the_sweep_and_its_copies_go_at_once(tmp_path: Path) -> None:
    """The marker ops-deliver writes (the date, at the top of the job's directory), which bin/ops-sweep
    deletes 30 days later; the matter's files and every run's working copies are removed at delivery."""
    assert _run(tmp_path, FakeSeat(), "ok") == "delivered"
    home = tmp_path / "workrunner" / JOB
    assert (home / ".DELIVERED").read_text() == time.strftime("%Y-%m-%d") + "\n"
    assert not (home / "inputs").exists() and not (home / "state" / "work").exists()
    assert (home / "delivered.json").exists()  # a second run still finds it delivered
    assert (
        seat_job.run_job(
            JOB,
            home_root=tmp_path / "workrunner",
            seat=FakeSeat(),
            make_worker=lambda: cast(Any, None),  # never asked for: the job is already delivered
            cap_usd=1,
        )
        == "already_delivered"
    )


def test_a_stale_download_cache_is_never_resumed(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """A kill while files were being moved out of the cache leaves rows ok at paths that are gone: the next
    pull starts with no cache at all."""
    seat = seat_calls.RealSeat("hermes-example", REPO, log=lambda _line: None, scratch=tmp_path / "rb")
    dest = tmp_path / "inputs" / "matter"
    dest.mkdir(parents=True)
    stale = tmp_path / "inputs" / ".pull"
    stale.mkdir()
    (stale / "pulled.jsonl").write_text('{"id": "1", "ok": true, "path": "/gone/1.pdf"}\n')
    seen: list[bool] = []

    def pull(*_a: Any) -> list[dict[str, Any]]:
        seen.append(stale.exists())
        return []

    monkeypatch.setattr(seat, "_pull", pull)
    assert seat("pull_matter", {"matter_id": "m-1", "dest": str(dest)})["ok"]
    assert seen == [False]


def test_a_delivered_job_ends_delivered_when_its_marks_cannot_be_written(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A full disk at delivery: the copies go first, and the run still ends delivered, saying so. The
    workspace's own records are replaced whole or not at all."""
    home = tmp_path / "workrunner" / JOB
    (home / "inputs").mkdir(parents=True)

    def full(*_a: Any, **_k: Any) -> None:
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(seat_home, "write_whole", full)
    monkeypatch.setattr(seat_job, "write_whole", full)
    monkeypatch.setattr(seat_job, "deliver", lambda *_a: "delivered")
    assert seat_job.finish_delivery(FakeSeat(), home, JOB) == "delivered:not_marked"
    assert not (home / "inputs").exists()  # removed before the marker was tried
    monkeypatch.undo()
    record = tmp_path / "filed.json"
    record.write_text("{}")

    def truncate_then_fail(self: Path, *_a: Any, **_k: Any) -> None:
        self.open("w").close()  # what a full disk leaves: the file opened for writing, nothing written
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(Path, "write_text", truncate_then_fail)
    with pytest.raises(OSError):
        seat_home.write_whole(record, '{"k": 1}')
    monkeypatch.undo()
    assert record.read_text() == "{}"  # never left empty


def test_the_ending_line_counts_the_times_the_second_agent_sent_the_job_back(tmp_path: Path) -> None:
    import sqlite3

    from workrunner.core import intake, store
    from workrunner.core.registry import Registry

    assert seat_home.second_rounds(tmp_path, "job-1") == 0  # no runner state yet
    (tmp_path / "state").mkdir()
    old = sqlite3.connect(tmp_path / "state" / "state.db")
    old.execute("CREATE TABLE jobs (id INTEGER PRIMARY KEY, submit_key TEXT)")
    old.execute("CREATE TABLE help_requests (id INTEGER PRIMARY KEY, job_id INTEGER)")
    old.commit()
    old.close()
    assert seat_home.second_rounds(tmp_path, "job-1") == 0  # state from before the second agent
    (tmp_path / "state" / "state.db").unlink()
    st = store.Store(tmp_path / "state" / "state.db")
    kinds = REPO / "operator" / "workrunner" / "reference" / "kinds"
    job = intake.submit(
        st,
        Registry([kinds]),
        kind="quick_answer",
        inputs={"question": "q"},
        routine_id="r",
        reply_to=None,
        now=1.0,
        submit_key="job-1",
    )
    for cleared_by in ("second", "second", None):
        st.conn.execute(
            "INSERT INTO help_requests (job_id, generation, step, stop_code, tried, mode, state, deadline, opened_at, "
            "cleared_by) VALUES (?, 1, 'draft', 'work_failed', 'bad_exit', 'clear', 'cleared', 0, 0, ?)",
            (job, cleared_by),
        )
    st.conn.close()
    assert seat_home.second_rounds(tmp_path, "job-1") == 2  # a person's clearance is not counted
    assert seat_home.second_rounds(tmp_path, "job-2") == 0
