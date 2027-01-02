"""A medical chronology through the seat driver, against a stand-in seat, records tools, agent and kind.

The kind is a stand-in with the law pack's inputs and question (tests/chron_kind), so what is tested here
is the driver: the kind of work it finds, the limits it reads and passes, the hold it makes instead of asking the
firm, the pause before its wall, the disk floor, the one delivery record and its figures.
"""

from __future__ import annotations

import errno
import json
import re
import time
from pathlib import Path

import pytest

from document_deliverables.runs.core import store
from document_deliverables.support import chron_layout
from document_deliverables.coordinator import seat_task
from document_deliverables.seat.calls import seat_chron_task
from document_deliverables.support.tests.chron_fakes import (
    CHRON_ID,
    TASK,
    TEXT,
    ChronSeat,
    FakeTools,
    FakeWorker,
    fake_pdf,
)

STAND_IN = Path(__file__).parent / "chron_kind"
#: The pickup's alphabet for a continue's marker (bin/ops-coordinator-take ``end``).
MARKER = re.compile(r"^continue:[a-z0-9_.,-]{1,120}$")


@pytest.fixture(autouse=True)
def stand_in_kind(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seat_task, "PACK_KINDS", STAND_IN)


def _run(tmp: Path, seat: ChronSeat, worker: FakeWorker | None = None, **kw: object) -> str:
    return seat_task.run_task(
        TASK,
        home_root=tmp / "workrunner",
        seat=seat,
        make_worker=lambda: worker or FakeWorker(),
        cap_usd=20.0,
    ) if not kw else seat_chron_task.run_chron(
        TASK, home=tmp / "workrunner" / TASK, seat=seat, make_worker=lambda: worker or FakeWorker(), tools=FakeTools(),
        envelope=seat.envelope(), **kw,
    )  # fmt: skip


@pytest.fixture(autouse=True)
def fake_tools(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)


def test_a_new_chronology_is_taken_laid_out_filed_once_and_recorded_with_its_figures(tmp_path: Path) -> None:
    seat = ChronSeat()
    assert _run(tmp_path, seat) == "delivered"
    sends = [o for o in seat.ops if o not in ("chron_progress",)]
    assert sends == [
        "envelope",
        "chron_envelope",
        "chron_facts",
        "chron_approved",
        "client_names",
        "matter_listing",
        "chron_take",
        "pull_matter",
        "matter_attorney",  # whose rules and voice it follows, read once (handed.py)
        "library",
        "rules",
        "voice",
        "matter_listing",  # every run: a file named like an exhibit, and its folder, is never a record
        "chron_facts",
        "chron_approved",
        "file",
        "chron_deliver:dry",
        "chron_deliver:confirm",
        "measures",
    ]  # fmt: skip (``measures``: its limits and pages on its row, document_deliverables/support/task_measures.py)
    progress = [a["marker"] for op, a in seat.calls if op == "chron_progress"]
    assert "batches_2_of_2_pages_5" in progress  # the seat's stage note, written as the batches settled
    assert all(re.fullmatch(r"[a-z][a-z0-9_]{0,59}", m) for m in progress)  # every one the seat accepts
    record = seat.delivered["record"]
    assert {k: record[k] for k in ("rows_unconfirmed", "rows_from_images", "files_not_read")} == {
        "rows_unconfirmed": 0,
        "rows_from_images": 0,
        "files_not_read": 1,
    }  # fmt: skip (Old Bill.pdf, which the pull could not fetch)
    assert "replaced" not in record
    # The bar the chronology met rides the record, its counts only (never the rounds or rates).
    assert record["bar"] == [{"met": True, "checked_by_smd": False, "basis": "whole", "readings": 1, "visits": 3,
                              "pages": 5, "rows": 40, "missing": 0, "sentences": 30, "wrong": 0,
                              "control": "caught"}]  # fmt: skip
    record = seat.delivered["record"]
    assert record["covered"]["covered"] == ["f1", "f2"] and record["covered"]["uncovered"] == []
    assert record["read"] == [{"file_id": "f1", "pages": [1, 2, 3]}, {"file_id": "f2", "pages": [1, 2]}]
    assert record["cents"] == 1  # two runs of 2,000 micros, the run's own recorded cost, rounded up
    assert record["folder_id"] == "fo-1" and len(record["files"]) == 1 and seat.delivered["update"] is False
    library = next(a for op, a in seat.calls if op == "library")
    assert library["kind"] == "medical_chronology"


def test_the_kind_is_given_the_client_the_pages_left_and_the_approved_pages_apart(tmp_path: Path) -> None:
    seat = ChronSeat(pages_left=3, approved=10)
    assert _run(tmp_path, seat) == "delivered"
    st = store.Store(tmp_path / "workrunner" / TASK / "state" / "whitcombe" / "state.db")
    inputs = json.loads(st.conn.execute("SELECT inputs_json FROM jobs").fetchone()[0])
    assert inputs["client_name"] == "Dana Whitcombe" and inputs["client_birth_date"] == "1984-03-17"
    assert inputs["pages_left"] == 3 and inputs["allowance_approved_pages"] == 10  # each as the seat has it
    assert inputs["ask"] == "Please prepare a medical chronology for this matter."


def test_the_seats_gap_days_and_the_incident_date_reach_the_kind_and_unset_none_does(tmp_path: Path) -> None:
    assert _run(tmp_path, ChronSeat()) == "delivered"
    got = _inputs(tmp_path)
    assert (got["treatment_gap_days"], got["incident_date"]) == (45, "2025-02-20")


def test_a_seat_with_no_gap_days_set_gives_the_kind_none(tmp_path: Path) -> None:
    seat = ChronSeat()
    seat.gap_days = None
    assert _run(tmp_path, seat) == "delivered"
    assert "treatment_gap_days" not in _inputs(tmp_path)


def _inputs(tmp: Path) -> dict:
    st = store.Store(tmp / "workrunner" / TASK / "state" / "whitcombe" / "state.db")
    return json.loads(st.conn.execute("SELECT inputs_json FROM jobs").fetchone()[0])


def test_the_clients_other_names_on_the_matters_record_reach_the_kind(tmp_path: Path) -> None:
    seat = ChronSeat()
    seat.other_names = ["Dana Pryor", "Dana Whitcombe"]  # a maiden name; the current name is not another
    assert _run(tmp_path, seat) == "delivered"
    assert _inputs(tmp_path)["client_other_names"] == ["Dana Pryor"]


def test_a_client_record_with_no_other_names_gives_an_empty_list(tmp_path: Path) -> None:
    assert _run(tmp_path, ChronSeat()) == "delivered"
    assert _inputs(tmp_path)["client_other_names"] == []


def test_an_unread_client_record_ends_the_sitting_before_anything_is_taken(tmp_path: Path) -> None:
    class Unread(ChronSeat):
        def op_client_names(self, matter_id: str) -> dict:
            return {"ok": False, "error": "seat_unreachable"}

    seat = Unread()
    assert _run(tmp_path, seat) == "continue:client_names_seat_unreachable"  # a seat out of reach: a wait
    assert "chron_take" not in seat.ops


def test_a_second_sitting_after_delivery_touches_nothing(tmp_path: Path) -> None:
    assert _run(tmp_path, ChronSeat()) == "delivered"
    again = ChronSeat()
    assert _run(tmp_path, again) == "already_delivered" and again.ops == []


def test_over_the_page_allowance_holds_once_to_smd_sends_nothing_to_the_firm_and_goes_on_once_approved(
    tmp_path: Path,
) -> None:
    worker = FakeWorker()
    first = ChronSeat(pages_left=2)
    assert _run(tmp_path, first, worker) == "waiting_allowance:5_pages,2_left,0_approved"
    holds = [a for op, a in first.calls if op == "chron_hold_allowance"]
    assert holds == [{"task": TASK, "pages": 5, "left": 2, "over": 3}]
    assert not {"file", "ask", "chron_deliver:dry"} & set(first.ops) and worker.runs == 0  # nothing read
    again = ChronSeat(pages_left=2)
    assert _run(tmp_path, again, worker) == "waiting_allowance:5_pages,2_left,0_approved"
    assert "chron_hold_allowance" not in again.ops  # once for the same figures
    approved = ChronSeat(pages_left=2, approved=3)
    assert _run(tmp_path, approved, worker) == "delivered"
    assert worker.runs == 2 and approved.delivered is not None


@pytest.mark.parametrize(
    ("seat", "code"),
    [
        (ChronSeat(cap_usd=0.05), "cost_limit:per_job_cap"),
        (ChronSeat(budget_usd=1.0, cents_used=99), "cost_limit:monthly_budget"),
    ],
)
def test_a_dollar_limit_holds_for_smd_and_never_asks_the_firm(tmp_path: Path, seat: ChronSeat, code: str) -> None:
    assert _run(tmp_path, seat) == code
    assert not {"ask", "file", "chron_deliver:dry"} & set(seat.ops)


def test_a_full_volume_takes_nothing_and_pulls_nothing(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(chron_layout, "_free_bytes", lambda _p: chron_layout.DISK_SPARE)
    seat = ChronSeat()
    assert _run(tmp_path, seat) == "no_space"
    assert "chron_take" not in seat.ops and "pull_matter" not in seat.ops


def test_a_true_could_not_ends_the_seat_row_with_its_code_and_a_wait_never_does(tmp_path: Path) -> None:
    from document_deliverables.seat.calls import seat_chron_task as task

    assert task.end_code("could_not_allowance_declined") == "allowance_declined"
    seat = ChronSeat()
    sitting = task.Sitting(TASK, tmp_path, seat, seat.envelope(), {"limits": {}})
    assert task.after(sitting, {}, "could_not_no_records") == "could_not_no_records"
    assert seat.calls == [("chron_end", {"task": TASK, "code": "no_records", "cents": 0})]
    assert task.after(sitting, {}, "needs_firm:example_needed") == "needs_smd:example_needed"
    assert len(seat.calls) == 1  # a wait leaves the seat row as it is


def test_the_sitting_pauses_before_its_wall_and_the_next_goes_on_with_nothing_paid_twice(tmp_path: Path) -> None:
    worker = FakeWorker()
    first = ChronSeat()
    end = _run(tmp_path, first, worker, pause_at=time.monotonic() - 1)
    assert MARKER.match(end), end
    assert "file" not in first.ops and worker.runs == 0
    then = ChronSeat()
    assert _run(tmp_path, then, worker, pause_at=time.monotonic() + 3600) == "delivered"
    assert worker.runs == 2


def test_a_usage_limit_ends_the_sitting_continue_and_a_settled_batch_is_not_run_again(tmp_path: Path) -> None:
    worker = FakeWorker(limit_on=(2,))
    end = _run(tmp_path, ChronSeat(), worker, pause_at=time.monotonic() + 3600)
    assert MARKER.match(end), end
    db = tmp_path / "workrunner" / TASK / "state" / "whitcombe" / "state.db"
    st = store.Store(db)
    with st.tx() as conn:
        conn.execute("UPDATE jobs SET run_after = NULL")  # the usage limit's wait has passed
        conn.execute("UPDATE calls SET settled_at = settled_at - 3600")
    st.conn.close()
    seat = ChronSeat()
    assert _run(tmp_path, seat, worker, pause_at=time.monotonic() + 3600) == "delivered"
    assert worker.runs == 3  # batch 1 once, batch 2 limited then run: never batch 1 again


def test_an_update_reads_only_new_files_and_files_a_new_version_of_the_chronology_as_it_stands(tmp_path: Path) -> None:
    seat = ChronSeat(update=True, covered=["f1"])
    assert _run(tmp_path, seat) == "delivered"
    assert "file_version" in seat.ops and seat.delivered["update"] is True
    record = seat.delivered["record"]
    assert record["read"] == [{"file_id": "f2", "pages": [1, 2]}]
    assert record["covered"] == {"covered": ["f2"], "uncovered": [], "pulled": 1}
    assert record["files"][0]["file_id"] == CHRON_ID and record["folder_id"] == "fo-delivered"
    name = "Dana Whitcombe - Medical Chronology 01-02-26.docx"
    assert record["replaced"] == {"file_id": CHRON_ID, "name": name, "deleted": False}  # the reply says "updated"


def test_an_updates_delivered_folder_holds_the_chronology_as_it_stands_and_names_its_exhibits(tmp_path: Path) -> None:
    from document_deliverables.support.chron_doorway import EXHIBITS, ChronDoorway

    seat = ChronSeat(update=True)
    door = ChronDoorway(
        seat=seat, matter="FX-0412", matter_id="m-1", folders={}, home=tmp_path, unit="whitcombe",
        state_dir=tmp_path / "state", chronology_id=CHRON_ID, tools=FakeTools(),
    )  # fmt: skip
    folder = Path(door.read("delivered", {"matter": "FX-0412"})["path"])
    assert {p.name for p in folder.iterdir()} == {
        EXHIBITS,
        "Exhibit 1.pdf",
        "Dana Whitcombe - Medical Chronology 01-02-26.docx",
    }
    assert (folder / "Exhibit 1.pdf").stat().st_size == 0  # its name only
    assert json.loads((folder / EXHIBITS).read_text()) == {"exhibits": ["Exhibit 1.pdf"], "files": ["Exhibit 1.pdf"]}
    assert door.delivered["folder_id"] == "fo-delivered"


def test_a_chronology_the_firm_changed_during_the_task_is_never_overwritten(tmp_path: Path) -> None:
    class ChangedSeat(ChronSeat):
        def op_file_version(self, **kw: object) -> dict[str, object]:
            self.chronology = b"PK the firm's own edit"
            return super().op_file_version(**kw)  # type: ignore[arg-type]

    seat = ChangedSeat(update=True, covered=["f1"])
    end = _run(tmp_path, seat)
    assert end != "delivered" and seat.delivered is None


def test_a_lost_answer_to_the_recording_records_nothing_twice(tmp_path: Path) -> None:
    class LostSeat(ChronSeat):
        lost = True

        def op_chron_deliver(self, task: str, record: dict, update: bool, confirm: str | None) -> dict:
            got = super().op_chron_deliver(task, record, update, confirm)
            if confirm and self.lost:
                self.lost = False
                return {"ok": False, "error": "deliver_exit_255"}  # recorded on the seat; the answer lost
            return got

    seat = LostSeat()
    assert _run(tmp_path, seat) == "delivered"
    assert seat.ops.count("chron_deliver:confirm") == 2 and seat.delivered is not None


def test_a_drafting_task_still_reads_only_the_drafting_queue(tmp_path: Path) -> None:
    from document_deliverables.support.tests.test_seat_task import FakeSeat

    seat = FakeSeat()
    seat_task.run_task(TASK, home_root=tmp_path, seat=seat, make_worker=FakeWorker, cap_usd=20.0)
    assert "chron_envelope" not in seat.ops and seat.ops[0] == "envelope"


def _question_seat(code: str) -> ChronSeat:
    """A seat whose task the kind asks ``code`` of."""
    if code == "example_needed":
        seat = ChronSeat()
        seat.examples = 0
    elif code == "named_file_not_read":
        seat = ChronSeat()
        seat.request_text = "Please prepare a medical chronology; include Old Bill.pdf."
    else:
        seat = ChronSeat(update=True, covered=["f1", "f2"])
    return seat


def _cure(seat: ChronSeat, code: str) -> None:
    """What clears the cause: an example in the library, or the file now on the matter as a readable copy."""
    if code == "example_needed":
        seat.examples = 1
    else:
        seat.unpulled = []
        seat.extra = {"f7": ("Old Bill.pdf", fake_pdf(TEXT))}


@pytest.mark.parametrize("code", ["example_needed", "named_file_not_read", "no_new_records"])
def test_a_question_is_never_sent_to_the_firm_holds_once_the_same_way_and_goes_on_when_its_cause_is_gone(
    tmp_path: Path, code: str
) -> None:
    worker = FakeWorker()
    first = _question_seat(code)
    assert _run(tmp_path, first, worker) == f"needs_smd:{code}"
    again = _question_seat(code)
    assert _run(tmp_path, again, worker) == f"needs_smd:{code}"  # the same ending: the pickup mails once
    for seat in (first, again):
        assert not {"ask", "file", "chron_deliver:dry", "chron_release", "chron_end"} & set(seat.ops)
    assert "pull_matter" not in again.ops  # nothing new on the matter: nothing pulled again
    assert "chron_take" in again.ops  # taken at the start of every sitting, before anything runs
    cured = _question_seat(code)
    _cure(cured, code)
    assert _run(tmp_path, cured, worker) == "delivered"
    assert "ask" not in cured.ops


def test_over_the_allowance_the_seat_line_names_it_and_nothing_is_asked(tmp_path: Path) -> None:
    seat = ChronSeat(pages_left=-2413)
    assert _run(tmp_path, seat).startswith("waiting_allowance:5_pages,-2413_left,0_approved")
    holds = [a for op, a in seat.calls if op == "chron_hold_allowance"]
    assert holds == [{"task": TASK, "pages": 5, "left": 0, "over": 5}]  # a cycle past its allowance: 0 left
    assert "ask" not in seat.ops
    approved = ChronSeat(pages_left=-2413, approved=5)  # an approval over a cycle already past its allowance
    assert _run(tmp_path, approved) == "delivered"


def test_the_review_notes_counts_come_from_the_kinds_own_results() -> None:
    from document_deliverables.support.chron_delivery import note_counts

    results = {
        "cite": {
            "checks": [{"outcome": "stands"}, {"outcome": "unconfirmed"}],
            "billing": [{"unconfirmed": True}, {"unconfirmed": False}],
            "rows": [{"from_image": True}, {"from_image": False}],
        },
        "pages": {"not_read": [{"file": "Visit video.mp4", "why": "not_a_record_format"}]},
    }
    assert note_counts(results) == {"rows_unconfirmed": 2, "rows_from_images": 1, "files_not_read": 1}


class _FullDisk(FakeTools):
    def render(self, pdf: Path, page: int, dest: Path) -> None:
        raise OSError(errno.ENOSPC, "No space left on device")


def test_a_full_volume_holds_the_sitting_no_space_files_nothing_and_the_next_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    worker = FakeWorker()
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", _FullDisk)
    first = ChronSeat()
    assert _run(tmp_path, first, worker) == "no_space"
    assert "file" not in first.ops and first.delivered is None and worker.runs == 0
    monkeypatch.setattr(seat_chron_task.chron_records, "Poppler", FakeTools)
    then = ChronSeat()
    assert _run(tmp_path, then, worker) == "delivered"
    assert worker.runs == 2  # the batch the full volume stopped ran once, when there was room


def test_pages_past_what_the_seat_now_allows_are_never_filed_and_wait_on_the_allowance(tmp_path: Path) -> None:
    turned = ChronSeat(pages_left=100)
    turned.pages_left_later = 2  # the figures moved while the task read
    assert _run(tmp_path, turned) == "waiting_allowance:5_pages,2_left,0_approved"
    assert "file" not in turned.ops and turned.delivered is None
    assert [a for op, a in turned.calls if op == "chron_hold_allowance"] == [
        {"task": TASK, "pages": 5, "left": 2, "over": 3}
    ]
    approved = ChronSeat(pages_left=2, approved=3)
    assert _run(tmp_path, approved) == "delivered"
    assert approved.ops.count("file") == 1


def test_a_delivery_record_refused_for_the_allowance_is_the_wait_and_not_a_failure(tmp_path: Path) -> None:
    seat = ChronSeat()
    seat.deliver_refuses = True
    assert _run(tmp_path, seat).startswith("waiting_allowance:")
    assert "chron_end" not in seat.ops


def test_every_filed_file_is_proven_by_its_id_size_and_sha256(tmp_path: Path) -> None:
    seat = ChronSeat()
    assert _run(tmp_path, seat) == "delivered"
    for f in seat.delivered["record"]["files"]:
        assert (
            f["file_id"]
            and isinstance(f["bytes"], int)
            and f["bytes"] > 0
            and re.fullmatch(r"[0-9a-f]{64}", f["sha256"])
        )


def test_every_account_at_its_limit_with_nothing_moved_waits_and_is_never_a_stall(tmp_path: Path) -> None:
    worker = FakeWorker(limit_on=(2,))
    first = _run(tmp_path, ChronSeat(), worker, pause_at=time.monotonic() + 3600)
    assert first.startswith("continue:")  # a batch was read before the limit: progress
    again = _run(tmp_path, ChronSeat(), worker, pause_at=time.monotonic() + 3600)
    assert again == "waiting_usage:" + first.split(":", 1)[1]  # nothing moved: the limit's wait, no stall
    assert worker.runs == 2  # nothing run while every account is spent


def test_the_cost_so_far_rides_every_progress_note_and_the_held_ending(tmp_path: Path) -> None:
    seat = ChronSeat()
    worker = FakeWorker(limit_on=(2,))
    assert _run(tmp_path, seat, worker, pause_at=time.monotonic() + 3600).startswith("continue:")
    cents = [a["cents"] for op, a in seat.calls if op == "chron_progress"]
    assert cents and cents[-1] == 1  # one run of 2,000 micros so far, rounded up: the month budget sees it
    done = ChronSeat()
    assert _run(tmp_path / "other", done) == "delivered"
    assert all(isinstance(a["cents"], int) for op, a in done.calls if op == "chron_progress")


def test_a_could_not_carries_the_tasks_final_cost() -> None:
    seat = ChronSeat()
    sitting = seat_chron_task.Sitting(TASK, Path("/nonexistent-not-written"), seat, seat.envelope(), {"limits": {}})
    sitting.cents = lambda: 7  # type: ignore[method-assign]
    seat_chron_task.after(sitting, {}, "could_not_allowance_declined")
    assert seat.calls == [("chron_end", {"task": TASK, "code": "allowance_declined", "cents": 7})]


def test_a_take_never_runnable_is_given_back_and_one_with_paid_work_or_an_approval_is_kept(tmp_path: Path) -> None:
    never = ChronSeat()
    never.pull_error = "seat_unreachable"
    assert _run(tmp_path / "a", never) == "continue:pull_seat_unreachable"  # a seat out of reach: a wait
    assert "chron_release" in never.ops  # nothing paid, nothing approved: it waits on the seat again
    approved = ChronSeat(approved=3)
    approved.pull_error = "no_space"
    assert _run(tmp_path / "b", approved) == "no_space"  # held, the take and its approval kept
    assert "chron_release" not in approved.ops
    worker = FakeWorker(limit_on=(2,))
    assert _run(tmp_path / "c", ChronSeat(), worker, pause_at=time.monotonic() + 3600).startswith("continue:")
    (tmp_path / "c" / "workrunner" / TASK / "inputs" / ".ready").unlink()  # the inputs laid out again
    paid = ChronSeat()
    paid.pull_error = "seat_unreachable"
    assert _run(tmp_path / "c", paid, worker, pause_at=time.monotonic() + 3600) == "continue:pull_seat_unreachable"
    assert "chron_release" not in paid.ops  # paid work kept: never given back


def test_work_done_on_the_subscription_is_kept_though_it_cost_nothing_metered(tmp_path: Path) -> None:
    worker = FakeWorker(limit_on=(2,))
    worker.metered = False  # type: ignore[attr-defined]  # the walled agent: settled at 0 metered micros
    first = ChronSeat()
    assert _run(tmp_path, first, worker, pause_at=time.monotonic() + 3600).startswith("continue:")
    progress = [a for op, a in first.calls if op == "chron_progress"]
    assert progress and all(a["cents"] == 0 for a in progress)  # the seat is told metered cost only
    (tmp_path / "workrunner" / TASK / "inputs" / ".ready").unlink()
    again = ChronSeat()
    again.pull_error = "seat_unreachable"
    assert _run(tmp_path, again, worker, pause_at=time.monotonic() + 3600) == "continue:pull_seat_unreachable"
    assert "chron_release" not in again.ops  # its work kept: never given back for want of cents


def test_an_update_counts_only_true_files_not_read_and_a_request_naming_the_chronology_is_no_question(
    tmp_path: Path,
) -> None:
    seat = ChronSeat(update=True, covered=["f1"])
    seat.request_text = "Please update Dana Whitcombe - Medical Chronology 01-02-26.docx with the new records."
    assert _run(tmp_path, seat) == "delivered"
    assert seat.delivered["record"]["files_not_read"] == 1  # Old Bill.pdf; never the delivery's own files


def test_no_time_left_ends_the_sitting_continue_at_once_and_the_next_goes_on_straight_away(tmp_path: Path) -> None:
    worker = FakeWorker(late_on=(2,))
    started = time.monotonic()
    end = _run(tmp_path, ChronSeat(), worker, pause_at=time.monotonic() + 3600)
    assert MARKER.match(end), end
    assert time.monotonic() - started < 30  # ended on the deferral, never spun on it
    assert _run(tmp_path, ChronSeat(), worker, pause_at=time.monotonic() + 3600) == "delivered"
    assert worker.runs == 3  # batch 1 once, batch 2 once deferred then once run


def test_the_frames_own_usage_limit_stop_is_held_for_smd_like_the_other_waits() -> None:
    seat = ChronSeat()
    sitting = seat_chron_task.Sitting(TASK, Path("/nonexistent-not-written"), seat, seat.envelope(), {"limits": {}})
    assert seat_chron_task.after(sitting, {}, "help_usage_limit") == "needs_smd:usage_limit"
    assert seat.calls == []  # the seat row is left as it is; one email from the pickup
