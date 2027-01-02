"""Filing a checked dry run for real (finish_from.py): what the dry run produced, once, and nothing else."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import dry_sitting, finish_from
from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls import seat_chron_task
from document_deliverables.support.tests.chron_fakes import TASK, TEXT, ChronSeat, FakeTools, FakeWorker, fake_pdf
from document_deliverables.support.tests.test_dry_sitting import _args

STAND_IN = Path(__file__).parent / "chron_kind"
#: The seat calls that write: none of them may happen when a finish is refused.
WRITES = {"chron_take", "file", "file_version", "chron_deliver:dry", "chron_deliver:confirm", "chron_hold_allowance"}


@pytest.fixture
def dry(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """A dry sitting of the waiting task TASK on the stand-in kind, reaching its delivery."""
    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    out = tmp_path / "dry"
    assert dry_sitting.run(_args(out), ChronSeat(), FakeWorker)["ending"] == "delivered"
    return out


def _finish(tmp: Path, seat: ChronSeat, out: Path, task: str = TASK) -> str:
    return finish_from.finish(task, out=out, home_root=tmp / "workrunner", seat=seat)


def test_a_finish_files_and_records_exactly_what_the_dry_run_produced_once(tmp_path: Path, dry: Path) -> None:
    seat = ChronSeat()
    assert _finish(tmp_path, seat, dry) == "delivered"
    assert seat.ops[:3] == ["chron_envelope", "matter_listing", "chron_take"]  # checked, then taken
    assert seat.ops.count("file") == len(list((dry / "filed").iterdir()))
    assert seat.filed == {p.name: p.read_bytes() for p in (dry / "filed").iterdir()}  # the dry run's bytes
    recorded, produced = seat.delivered["record"], json.loads((dry / "record.json").read_text())
    for key in ("read", "covered", "cents", "files_not_read", "rows_unconfirmed", "rows_from_images"):
        assert recorded[key] == produced[key], key
    assert all(f["file_id"].startswith("new-") for f in recorded["files"])  # the real ids, never the dry run's
    assert (
        tmp_path / "workrunner" / TASK / "finish-filed.json"
    ).is_file()  # every filing written down before it was sent
    assert not (tmp_path / "workrunner" / TASK / "filed.json").exists()  # never in a sitting's receipts


def test_a_second_finish_does_nothing(tmp_path: Path, dry: Path) -> None:
    assert _finish(tmp_path, ChronSeat(), dry) == "delivered"
    again = ChronSeat()
    assert _finish(tmp_path, again, dry) == "already_delivered" and again.ops == []


def test_a_finish_cut_short_after_filing_files_nothing_twice(tmp_path: Path, dry: Path) -> None:
    class LostAnswer(ChronSeat):
        def op_chron_deliver(self, task: str, record: dict, update: bool, confirm: str | None) -> dict:
            return (
                {"ok": False, "error": "deliver_exit_255"}
                if confirm
                else super().op_chron_deliver(task, record, update, confirm)
            )

    first = LostAnswer()
    assert _finish(tmp_path, first, dry) == "deliver_deliver_exit_255"
    filed = first.ops.count("file")
    then = ChronSeat()
    assert _finish(tmp_path, then, dry) == "delivered"
    assert "file" not in then.ops and filed > 0  # filed once, in the first run; the second only records


def test_a_matter_that_changed_since_the_dry_run_is_refused_with_nothing_filed(tmp_path: Path, dry: Path) -> None:
    seat = ChronSeat()
    seat.extra = {"f9": ("New ER Records.pdf", fake_pdf(TEXT))}
    assert _finish(tmp_path, seat, dry) == "matter_changed_since_dry_run"
    assert not WRITES & set(seat.ops)


def test_a_files_last_change_counts_once_the_dry_runs_listing_has_dates() -> None:
    """The listing now carries each file's last change (seat_take ``op_matter_listing``): a file changed since the
    dry run is a changed matter; a dry run listed before that, every date empty, is compared by size alone.
    FALSIFIER: compare dates against an undated dry run and every waiting finish is refused at the release."""
    from document_deliverables.support.finish_from import listing_key

    then = [{"id": "f1", "size": 10, "updated": "2026-12-01T00:00:00Z"}]
    now = [{"id": "f1", "size": 10, "updated": "2026-12-05T00:00:00Z"}]
    assert listing_key(now) != listing_key(then)
    undated = [{"id": "f1", "size": 10, "updated": None}]
    assert listing_key(now, dated=False) == listing_key(undated, dated=False)


def test_a_dry_run_of_another_task_or_matter_or_one_made_by_matter_is_refused(
    tmp_path: Path, dry: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    other = ChronSeat()
    assert _finish(tmp_path, other, dry, task="01HZZZZZZZZZZZZZZZZZZZZOTH") == "finish_other_job"
    assert other.ops == []

    class OtherMatter(ChronSeat):
        def envelope(self) -> dict[str, Any]:
            env = super().envelope()
            env["matter"]["id"] = "m-2"
            return env

    moved = OtherMatter()
    assert _finish(tmp_path, moved, dry) == "finish_other_matter" and not WRITES & set(moved.ops)
    by_matter = tmp_path / "by-matter"
    ask = tmp_path / "ask.txt"
    ask.write_text("Please prepare a medical chronology.")
    made = dry_sitting.run(
        _args(by_matter, task_id=None, matter="m-1", matter_number="FX-0412", client="Dana Whitcombe",
              birth_date="1984-03-17", ask_file=str(ask)),
        ChronSeat(), FakeWorker,
    )  # fmt: skip
    assert made["ending"] == "delivered" and not (by_matter / dry_sitting.FINISH).exists()
    seat = ChronSeat()
    assert _finish(tmp_path, seat, by_matter) == "finish_no_dry_run" and seat.ops == []


def test_a_changed_filed_file_or_record_is_refused(tmp_path: Path, dry: Path) -> None:
    kept = next((dry / "filed").iterdir())
    kept.write_bytes(kept.read_bytes() + b" edited")
    seat = ChronSeat()
    assert _finish(tmp_path, seat, dry) == "finish_filed_changed" and seat.ops == []


def test_pages_past_what_the_seat_now_allows_wait_and_nothing_is_filed(tmp_path: Path, dry: Path) -> None:
    seat = ChronSeat(pages_left=2)
    assert _finish(tmp_path, seat, dry) == "waiting_allowance:5_pages,2_left,0_approved"
    assert "file" not in seat.ops and seat.delivered is None
    # A seat whose customer.yaml sets ``limits.mode: proceed``: the setting approves, the finish files.
    standing = ChronSeat(pages_left=2)
    standing.overage = "proceed"
    assert _finish(tmp_path, standing, dry) == "delivered"
    assert [a for op, a in standing.calls if op == "chron_approve_standing"] == [
        {"task": TASK, "need": 3, "pages": 5, "left": 2}
    ]
    assert "chron_hold_allowance" not in standing.ops


def test_a_finish_past_the_cost_limits_files_under_the_setting_and_records_what_it_passed(
    tmp_path: Path, dry: Path
) -> None:
    """Without the seat's ``limits.mode: proceed`` a finish over the task's cap is held (``cost_limit:``); with it the
    finish files, and its limits as they stood go on its row (the Captain, 2026-12-08)."""
    held = ChronSeat(cap_usd=0.0)
    assert _finish(tmp_path, held, dry) == "cost_limit:per_job_cap"
    lifted = ChronSeat(cap_usd=0.0, budget_usd=0.0)
    lifted.overage = "proceed"
    assert _finish(tmp_path, lifted, dry) == "delivered"
    (got,) = [a for op, a in lifted.calls if op == "measures"]
    assert (got["work_kind"], got["task"], got["measures"]) == ("medchron", TASK, {"pages": 5})
    assert got["limits"]["cap_cents"] == 0 and got["limits"]["budget_cents"] == 0


def test_the_command_line_hands_a_finish_to_finish_from(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: dict[str, Any] = {}
    monkeypatch.setattr(finish_from, "main", lambda argv: seen.setdefault("argv", argv) and 0)
    argv = [TASK, "--finish-from", "/out", "--seat-app", "hermes-firm", "--repo", "/repo"]
    seat_task.main(argv)
    assert seen["argv"] == argv


def test_an_update_is_filed_as_a_new_version_of_the_chronology_as_it_stands(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    out = tmp_path / "dry"
    assert dry_sitting.run(_args(out), ChronSeat(update=True, covered=["f1"]), FakeWorker)["ending"] == "delivered"
    seat = ChronSeat(update=True, covered=["f1"])
    assert _finish(tmp_path, seat, out) == "delivered"
    assert "file_version" in seat.ops and seat.delivered["update"] is True
    assert seat.delivered["record"]["replaced"]["file_id"] == seat.delivered["record"]["files"][0]["file_id"]


class _HeldChronSeat(ChronSeat):
    """The task the workspace itself took and paused (a ``continue:`` sitting): its queue file moved into its dir
    at the take; the take now answers that the workspace already holds it, unless ``ours`` is False (the seat's
    daemon claimed it)."""

    def __init__(self, ours: bool) -> None:
        super().__init__()
        self.ours = ours

    def op_chron_envelope(self, task: str) -> dict[str, Any]:
        return {"ok": False, "error": "not_queued"}

    def op_kept_envelope(self, task: str, envelope_op: str = "envelope") -> dict[str, Any]:
        return {"ok": True, "task": self.envelope()}

    def op_chron_take(self, task: str) -> dict[str, Any]:
        return {"ok": True, "already": True} if self.ours else {"ok": False, "error": "take_refused"}


def test_a_waiting_tasks_dry_run_still_finishes_once_the_workspace_itself_holds_the_task(
    tmp_path: Path, dry: Path
) -> None:
    """Review of #4608: the queue no longer holds a task the workspace took; its finish goes on only on the take's
    own answer that the workspace holds it (never the dir copy's existence), and is refused for one the seat's
    daemon claimed, with nothing filed."""
    assert _finish(tmp_path, _HeldChronSeat(ours=True), dry) == "delivered"
    claimed = _HeldChronSeat(ours=False)
    assert _finish(tmp_path / "other", claimed, dry) == "take_take_refused"
    assert not {"file", "file_version", "chron_deliver:confirm"} & set(claimed.ops)


def test_finish_from_refuses_a_replays_manifest_and_a_task_the_seat_no_longer_queues(tmp_path: Path) -> None:
    """Defense in depth: a manifest marked a replay is never filed for real; and a finish whose
    task is not in the drafting queue now (claimed or ended on the seat) files nothing."""
    out = tmp_path / "dry"
    out.mkdir()
    (out / "record.json").write_text("{}")
    manifest = {"lane": "drafting", "job_id": "01JPAST", "matter_id": "m-7", "message_ref": "", "document_class": "memo",
                "revise_folder_id": "", "filings": [], "record_sha256": finish_from.sha256_of(out / "record.json")}  # fmt: skip
    (out / dry_sitting.FINISH).write_text(json.dumps({**manifest, "replay": True}))
    assert finish_from.check_outputs("01JPAST", out) == "finish_replay_manifest"
    (out / dry_sitting.FINISH).write_text(json.dumps(manifest))
    seat_ops: list[str] = []

    def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
        seat_ops.append(op)
        return {"ok": False, "error": "not_queued"}  # the seat claimed it: its queue file is gone

    got = finish_from.finish_document("01JPAST", out=out, home=tmp_path / "home", seat=seat, claims=tmp_path / "none")
    assert got == "envelope_not_queued" and seat_ops == ["envelope"]  # nothing filed, nothing sent
