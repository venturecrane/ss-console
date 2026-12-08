"""A records request's dry sitting and its finish (2026-12-07): reads real, the seat's send run ``--dry-run``
only with its record and its reply's words left in the out folder, every write logged and never sent; then
``--finish-from`` sends that exact record, only while the seat's dry run prints the same digest."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import dry_sitting, finish_from, seat_records_job
from workrunner_adapters.tests.chron_fakes import FakeWorker
from workrunner_adapters.tests.records_fakes import (
    JOB,
    POLICE,
    FakeTools,
    RecordsSeat,
    item,
    stand_in,  # noqa: F401 - a pytest fixture, used by name as a test argument
)

LAYOUT = {"JOBS_PYTHON": "/opt/jobs/.venv/bin/python"}


def _args(out: Path) -> argparse.Namespace:
    base = {"job_id": JOB, "out": str(out), "cap_usd": 10.0, "worker": "subscription", "ask_file": None}
    base |= {k: None for k in ("matter", "matter_number", "client", "birth_date", "chronology_file_id")}
    return argparse.Namespace(**{**base, "revise": False, "approved_pages": None})


@pytest.fixture
def dry(tmp_path: Path, stand_in, monkeypatch: pytest.MonkeyPatch) -> tuple[Path, RecordsSeat]:
    stand_in([item(1, "the police report", "attached", [POLICE])])
    monkeypatch.setattr(seat_records_job.chron_records, "Poppler", FakeTools)
    seat = RecordsSeat()
    seat.layout = LAYOUT  # type: ignore[attr-defined]
    out = tmp_path / "dry"
    line = dry_sitting.run(_args(out), seat, lambda: FakeWorker())
    assert line["ending"] == "delivered", line
    return out, seat


def test_a_dry_records_sitting_reads_the_seat_runs_its_send_dry_only_and_logs_every_write(dry) -> None:
    out, seat = dry
    assert "records_send_dry" in seat.ops
    assert not {"records_take", "records_progress", "records_send", "records_end", "records_release"} & set(seat.ops)
    writes = (out / "seat-writes.log").read_text().splitlines()
    head = "/opt/jobs/.venv/bin/python -m jobs.records.workspace_job"
    assert writes[0] == f"{head} take {JOB} --by workrunner"
    assert any(w.startswith(f"{head} progress {JOB} ") and "--cents" in w for w in writes)
    send = "/opt/jobs/.venv/bin/python -m jobs.records.send_by_workspace"
    assert writes[-1].startswith(f"{send} {JOB} ") and writes[-1].endswith(
        "--by workrunner --confirm " + "d" * 64 + " --plan " + "p" * 16
    )
    record = json.loads((out / "record.json").read_text())
    assert record["items"][0]["files"][0]["file_id"] == POLICE
    assert json.loads((out / "send-dry-run.json").read_text())["digest"] == "d" * 64
    assert (out / "reply.txt").read_text() == "Attached: Police Report.pdf"
    manifest = json.loads((out / dry_sitting.FINISH).read_text())
    assert manifest["lane"] == "records" and manifest["digest"] == "d" * 64 and manifest["message_ref"] == "AAMk-1"


def _finish(tmp: Path, seat: RecordsSeat, out: Path) -> str:
    return finish_from.finish(JOB, out=out, home_root=tmp / "workrunner", seat=seat)


def test_finish_sends_the_dry_runs_exact_record_once(tmp_path: Path, dry) -> None:
    out, _ = dry
    seat = RecordsSeat()
    assert _finish(tmp_path, seat, out) == "delivered"
    assert seat.ops == ["records_envelope", "records_send_dry", "records_take", "records_send"]
    assert seat.sent == [json.loads((out / "record.json").read_text())]
    assert [(a["confirm"], a["plan"]) for op, a in seat.calls if op == "records_send"] == [("d" * 64, "p" * 16)]
    again = RecordsSeat()
    assert _finish(tmp_path, again, out) == "already_delivered" and again.ops == []


def test_finish_refuses_when_what_the_seat_would_send_is_not_what_the_dry_run_checked(tmp_path: Path, dry) -> None:
    out, _ = dry

    class Other(RecordsSeat):
        def send(self, record: dict[str, Any], *, dry: bool) -> dict[str, Any]:
            got = super().send(record, dry=dry)
            return {**got, "digest": "e" * 64} if dry else got

    other = Other()
    assert _finish(tmp_path / "a", other, out) == "finish_digest_changed"
    assert "records_send" not in other.ops and "records_take" not in other.ops  # read only: the job waits as it was
    changed = RecordsSeat()
    changed.version[POLICE] = 2  # the firm saved a new copy since the dry run read it
    assert _finish(tmp_path / "b", changed, out) == "matter_changed_since_dry_run"
    assert "records_send" not in changed.ops and "records_take" not in changed.ops
    record = json.loads((out / "record.json").read_text())
    (out / "record.json").write_text(json.dumps({**record, "cents": 0}))
    assert _finish(tmp_path / "c", RecordsSeat(), out) == "finish_record_changed"


def test_a_records_finish_in_a_python_without_the_contract_stops_with_one_line(
    tmp_path: Path, dry, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from workrunner_adapters import lane_python

    out, _ = dry
    monkeypatch.setattr(lane_python, "missing", lambda lane: ["records_contract.relate"] if lane == "records" else [])
    argv = [JOB, "--finish-from", str(out), "--seat-app", "hermes-firm", "--repo", "/r", "--home", str(tmp_path)]
    assert finish_from.main(argv) == 2
    assert "cannot run records" in capsys.readouterr().err


def test_a_finish_whose_answer_was_lost_reads_the_seats_already_sent_as_delivered_without_a_take(
    tmp_path: Path, dry
) -> None:
    out, _ = dry

    class Sent(RecordsSeat):
        def send(self, record: dict[str, Any], *, dry: bool) -> dict[str, Any]:
            return {"ok": True, "dry_run": True, "already": True, "digest": "d" * 64}

    seat = Sent()
    assert _finish(tmp_path, seat, out) == "delivered"
    assert seat.ops == ["records_envelope", "records_send_dry"]  # the job is in review: never taken again


def test_a_confirm_refused_after_the_finishs_own_take_gives_the_job_back_and_an_earlier_take_is_kept(
    tmp_path: Path, dry
) -> None:
    out, _ = dry

    class Changes(RecordsSeat):
        def __init__(self, already: bool) -> None:
            super().__init__()
            self.already = already

        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "records_take":
                self.ops.append(op)
                return {"ok": True, **({"already": True} if self.already else {})}
            if op == "records_send":
                self.ops.append(op)
                return {"ok": False, "error": "changed"}
            return super().__call__(op, args)

    fresh = Changes(already=False)
    assert _finish(tmp_path / "a", fresh, out) == "matter_changed_since_dry_run"
    assert fresh.ops[-2:] == ["records_send", "records_release"]
    held = Changes(already=True)
    assert _finish(tmp_path / "b", held, out) == "matter_changed_since_dry_run"
    assert "records_release" not in held.ops  # a take a sitting made before is the sitting's to keep


def test_a_finish_whose_seat_plan_moved_since_the_dry_run_sends_nothing(tmp_path: Path, dry) -> None:
    out, _ = dry

    class Moved(RecordsSeat):
        def send(self, record: dict[str, Any], *, dry: bool) -> dict[str, Any]:
            got = super().send(record, dry=dry)
            return {**got, "plan": "q" * 16} if dry else got  # a file renamed since: the reply would differ

    seat = Moved()
    assert _finish(tmp_path, seat, out) == "finish_digest_changed"
    assert "records_take" not in seat.ops and "records_send" not in seat.ops
    assert json.loads((out / dry_sitting.FINISH).read_text())["plan"] == "p" * 16
