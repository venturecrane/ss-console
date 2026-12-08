"""A records request carried by the work runner in the firm's workspace (2026-12-07): the take, the inputs laid
out as the seat's send will read them, the kind's staged send mapped to the seat's record, sent dry then
confirmed, and every other ending (seat_records_job.py, records_send.py, seat_records.py, sitting_lanes.py)."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import records_send, seat_job, seat_records, seat_records_job
from workrunner_adapters.tests.chron_fakes import FakeWorker
from workrunner_adapters.tests.records_fakes import (
    ER,
    HUGE,
    JOB,
    MATTER_ID,
    MRI_A,
    MRI_B,
    POLICE,
    VIDEO,
    FakeTools,
    RecordsSeat,
    body,
    item,
    sha,
    stand_in,  # noqa: F401 - a pytest fixture, used by name as a test argument
)


def _run(tmp: Path, seat: RecordsSeat, worker: FakeWorker | None = None) -> str:
    worker = worker or FakeWorker()
    home = tmp / "workrunner" / JOB
    if seat_records_job.is_records(home):
        return seat_records_job.run_records(
            JOB, home=home, seat=seat, make_worker=lambda: worker, cap_usd=10.0, tools=FakeTools()
        )
    got = seat("records_envelope", {"job": JOB})
    return seat_records_job.run_records(
        JOB, home=home, seat=seat, make_worker=lambda: worker, cap_usd=10.0, tools=FakeTools(), envelope=got["job"]
    )


def _record(seat: RecordsSeat) -> dict[str, Any]:
    return [a["record"] for op, a in seat.calls if op == "records_send_dry"][-1]


def test_a_request_is_taken_laid_out_as_the_send_reads_it_and_sent_dry_then_confirmed(tmp_path: Path, stand_in) -> None:
    stand_in([item(1, "the police report", "attached", [POLICE]), item(2, "the ER records", "attached", [(ER, "3-5")])])
    seat = RecordsSeat()
    assert _run(tmp_path, seat) == "delivered"
    assert seat.ops[:4] == ["records_envelope", "records_limits", "records_take", "records_listing"]
    # Selection is by the listing: a file is pulled only for a range's page count (ER, during the select step)
    # or because the send names it (the police report), once each.
    assert seat.pulls == [[ER], [POLICE]]
    record = _record(seat)
    assert record == {
        "job_id": JOB, "matter_id": MATTER_ID, "cents": 1,
        "items": [
            {"n": 1, "asked": "the police report", "reason": "found", "for_another_person": False,
             "files": [{"file_id": POLICE, "sha256": sha(body(POLICE)), "size": len(body(POLICE))}]},
            {"n": 2, "asked": "the ER records", "reason": "found", "for_another_person": False,
             "files": [{"file_id": ER, "pages": "3-5", "sha256": sha(body(ER)), "size": len(body(ER))}]},
        ],
    }  # fmt: skip
    confirm = [a for op, a in seat.calls if op == "records_send"]
    assert confirm == [{"job": JOB, "record": record, "confirm": "d" * 64, "plan": "p" * 16}]
    home = tmp_path / "workrunner" / JOB
    assert not (home / "inputs").exists()  # the matter's bytes leave the workspace with the job
    assert json.loads((home / "delivered.json").read_text())["digest"] == "d" * 64
    notes = [a for op, a in seat.calls if op == "records_progress"]
    assert notes and all(len(a["marker"]) <= 40 and isinstance(a["cents"], int) for a in notes)
    assert notes[-1]["cents"] == 1  # the selecting run's cost, on the seat row while the job runs


def test_the_listing_has_no_page_counts_and_a_range_is_counted_from_its_one_file_pulled_once(
    tmp_path: Path, stand_in
) -> None:
    stand_in([item(1, "pages 3-5 of the ER records", "attached", [(ER, "3-5")])])
    seat = RecordsSeat()
    seat.refuses = True  # stop at the send, keeping the inputs to look at
    assert _run(tmp_path, seat) == "needs_smd:send_refused"
    inputs = tmp_path / "workrunner" / JOB / "inputs"
    listed = json.loads((inputs / "listing.json").read_text())["files"]
    assert len(listed) == 7 and all(f["page_count"] is None for f in listed)
    assert json.loads((inputs / "marks.json").read_text()) == {"words": ["memo"], "folders": ["Internal"]}
    assert seat.pulls == [[ER]]  # pulled for its count; the send then names it and it is not pulled again
    assert [p.name for p in (inputs / "files").iterdir()] == [f"{ER}.pdf"]  # matter_files: what was pulled
    assert json.loads((inputs / "read.json").read_text())["files"][ER]["page_count"] == 6
    assert "records_end" not in seat.ops and "records_release" not in seat.ops  # held: the take kept


def test_a_page_count_is_never_pulled_for_a_file_not_a_pdf_or_past_the_fetch_limit(tmp_path: Path, stand_in) -> None:
    from workrunner_adapters.tests.records_fakes import FakeTools

    seat = RecordsSeat()
    home = tmp_path / "h"
    sitting = seat_records_job.Sitting(JOB, home, seat, seat.envelope(), {})
    assert seat_records_job.lay_out(sitting) is None
    door = seat_records_job.RecordsDoorway(home, "24-118", seat, FakeTools())
    assert door.read("page_count", {"matter": "24-118", "file": VIDEO}) == {"page_count": None}
    assert door.read("page_count", {"matter": "24-118", "file": HUGE}) == {"page_count": None}
    assert door.read("page_count", {"matter": "24-118", "file": "not-listed"}) == {"page_count": None}
    assert seat.pulls == []
    assert door.read("page_count", {"matter": "24-118", "file": MRI_A}) == {"page_count": 6}
    assert door.read("page_count", {"matter": "24-118", "file": MRI_A}) == {"page_count": 6}
    assert seat.pulls == [[MRI_A]]  # once per file per job
    with pytest.raises(KeyError):
        door.read("page_count", {"matter": "25-001", "file": MRI_A})  # another matter's read is refused


def test_a_full_volume_holds_the_job_no_space_and_nothing_is_pulled(
    tmp_path: Path, stand_in, monkeypatch: pytest.MonkeyPatch
) -> None:
    stand_in([item(1, "pages 3-5 of the ER records", "attached", [(ER, "3-5")])])

    class Full:
        free = 0

    monkeypatch.setattr(records_send.shutil, "disk_usage", lambda _p: Full())
    seat = RecordsSeat()
    assert _run(tmp_path, seat) == "no_space"
    assert seat.pulls == [] and "records_send_dry" not in seat.ops


def test_every_outcome_maps_to_the_seats_record_values_only(tmp_path: Path, stand_in) -> None:
    named = item(3, "the MRI report", "ambiguous")
    named["candidates"] = [
        {"file_id": MRI_A, "name": "a", "folder": "b"},
        {"file_id": MRI_B, "name": "c", "folder": "d"},
    ]
    over = item(5, "the ER records", "too_large", [])
    over["refused"] = item(0, "", "", [ER])["files"]
    stand_in([
        item(1, "the police report", "attached", [POLICE], to_requester_only=True),
        item(2, "the dashcam video", "not_found"),
        named,
        item(4, "the report on 25-001", "other_matter", matter="25-001"),
        over,
        item(6, "the scene file", "not_pdf", [VIDEO], for_another_person=True),
    ])  # fmt: skip
    seat = RecordsSeat()
    assert _run(tmp_path, seat) == "delivered"
    items = {i["n"]: i for i in _record(seat)["items"]}
    assert items[1]["reason"] == "other_recipient" and items[1]["files"][0]["file_id"] == POLICE
    assert items[2] == {"n": 2, "asked": "the dashcam video", "reason": "not_found", "for_another_person": False}
    assert items[3]["reason"] == "ambiguous" and items[3]["candidates"] == [MRI_A, MRI_B] and "files" not in items[3]
    assert items[4] == {"n": 4, "asked": "the report on 25-001", "reason": "other_matter", "matter": "25-001",
                        "for_another_person": False}  # fmt: skip
    assert items[5]["reason"] == "found" and [f["file_id"] for f in items[5]["files"]] == [
        ER
    ]  # named, the seat decides
    assert items[6]["for_another_person"] is True
    assert items[6]["files"] == [{"file_id": VIDEO}]  # not a PDF: the seat refuses it by type, never downloaded
    assert seat.pulls == [[POLICE, ER]]  # every file the seat may attach, read once for its sha256 and size


def test_files_the_seat_names_without_fetching_are_never_downloaded_and_the_checks_holds_are_carried(
    tmp_path: Path, stand_in
) -> None:
    many = item(1, "all the medical records", "too_many", [])
    many["refused"] = item(0, "", "", [POLICE, ER, MRI_A])["files"]
    stand_in([many, item(2, "the scene file", "not_pdf", [VIDEO])])
    seat = RecordsSeat()
    assert _run(tmp_path / "a", seat) == "delivered"
    items = {i["n"]: i for i in _record(seat)["items"]}
    assert items[1]["files"] == [{"file_id": f} for f in (POLICE, ER, MRI_A)]  # past the count: ids alone
    assert items[2]["files"] == [{"file_id": VIDEO}]
    assert seat.pulls == []  # nothing downloaded that the seat would never attach
    plan = [item(1, "the police report", "attached", [POLICE])]
    stand_in(plan)
    staged = records_send.record_of(
        JOB, MATTER_ID, 0, {"items": plan, "held": [{"n": 1, "code": "wrong_file"}, {"n": None, "code": "unrelated_name"}]},
        {POLICE: {"sha256": "s", "size": 1}},
    )  # fmt: skip
    assert staged["held"] == [{"n": 1, "code": "wrong_file"}, {"n": None, "code": "unrelated_name"}]
    assert "held" not in records_send.record_of(
        JOB, MATTER_ID, 0, {"items": plan}, {POLICE: {"sha256": "s", "size": 1}}
    )


def test_an_internal_only_item_and_a_source_past_the_fetch_limit_are_the_seats_to_word(
    tmp_path: Path, stand_in
) -> None:
    stand_in([item(1, "the memo", "internal")])
    seat = RecordsSeat()
    assert _run(tmp_path / "a", seat) == "delivered"
    assert _record(seat)["items"] == [{"n": 1, "asked": "the memo", "reason": "internal", "for_another_person": False}]
    assert seat.pulls == []
    stand_in([item(1, "the discovery set", "too_large_source", [HUGE, POLICE])])
    seat = RecordsSeat()
    assert _run(tmp_path / "b", seat) == "delivered"
    files = _record(seat)["items"][0]["files"]
    assert files[0] == {"file_id": HUGE}  # never pulled: its id alone, the seat measures and names it
    assert files[1]["file_id"] == POLICE and "sha256" in files[1]
    assert seat.pulls == [[POLICE]]


def test_a_300_file_matter_pulls_nothing_before_selection_and_a_range_pulls_exactly_its_file(
    tmp_path: Path, stand_in, monkeypatch: pytest.MonkeyPatch
) -> None:
    from workrunner_adapters.tests import records_fakes

    many = [
        {"file_id": f"{n:08d}-0000-4000-8000-000000000000", "name": f"Record {n}.pdf", "folder": "Medical",
         "size": 5_000_000, "ext": "pdf"}
        for n in range(296)
    ]  # fmt: skip
    monkeypatch.setattr(records_fakes, "LISTING", [*records_fakes.LISTING[:4], *many])
    stand_in([item(1, "pages 3-5 of the ER records", "attached", [(ER, "3-5")])])
    seat = RecordsSeat()
    seat.refuses = True  # stop at the send: what was pulled is what selection and the send needed
    assert _run(tmp_path, seat) == "needs_smd:send_refused"
    listed = json.loads((tmp_path / "workrunner" / JOB / "inputs" / "listing.json").read_text())["files"]
    assert len(listed) == 300
    assert seat.pulls == [[ER]]  # the range's one file, for its count; the send reuses that copy


def test_a_file_changed_since_it_was_read_selects_again_in_a_new_runner_job(tmp_path: Path, stand_in) -> None:
    stand_in([item(1, "the police report", "attached", [POLICE])])
    seat = RecordsSeat()
    seat.change_after_pull = {POLICE}
    worker = FakeWorker()
    assert _run(tmp_path, seat, worker) == "continue:select_again"
    home = tmp_path / "workrunner" / JOB
    assert not (home / "inputs").exists() and "records_send" not in seat.ops
    assert _run(tmp_path, seat, worker) == "delivered"
    assert worker.runs == 2  # selected again, from the file as it is now
    assert _record(seat)["items"][0]["files"][0]["sha256"] == sha(body(POLICE, 2))
    for _ in range(records_send.CHANGES_MOST):
        records_send.select_again(seat_records_job.Sitting(JOB, home, seat, seat.envelope(), {}))
    assert _run(tmp_path, seat, worker) == "needs_smd:files_keep_changing"


def test_a_stop_the_kind_declares_is_held_for_smd_with_the_take_kept(tmp_path: Path, stand_in) -> None:
    stand_in(stop="selection_unusable")
    seat = RecordsSeat()
    assert _run(tmp_path, seat) == "needs_smd:selection_unusable"
    assert "records_end" not in seat.ops and "records_release" not in seat.ops
    assert seat.calls[-1][0] == "records_progress" and seat.calls[-1][1]["cents"] == 1


def test_a_request_naming_no_matter_is_held_before_anything_is_taken(tmp_path: Path, stand_in) -> None:
    stand_in([])
    seat = RecordsSeat(matter="")
    assert _run(tmp_path, seat) == "needs_smd:no_matter"
    assert seat.ops == ["records_envelope"]


def test_a_matter_the_seat_cannot_resolve_is_held_and_given_back_to_wait(tmp_path: Path, stand_in) -> None:
    stand_in([])
    seat = RecordsSeat()
    seat.listing_error = "matter_unresolved"
    assert _run(tmp_path, seat) == "needs_smd:matter_unresolved"
    assert "records_release" in seat.ops  # nothing paid: it waits on the seat again


def test_a_job_in_the_records_queue_is_found_by_the_seat_driver_and_sat_again_from_its_home(
    tmp_path: Path, stand_in, monkeypatch: pytest.MonkeyPatch
) -> None:
    stand_in([item(1, "the police report", "attached", [POLICE])])
    monkeypatch.setattr(seat_records_job.chron_records, "Poppler", FakeTools)
    seat = RecordsSeat()
    seat.listing_error = "matter_unresolved"
    worker = FakeWorker()
    first = seat_job.run_job(JOB, home_root=tmp_path, seat=seat, make_worker=lambda: worker, cap_usd=10.0)
    assert first == "needs_smd:matter_unresolved"
    assert seat.ops[:3] == ["envelope", "chron_envelope", "records_envelope"]
    seat.ops.clear()
    seat.listing_error = ""  # SMD settled it
    assert seat_job.run_job(JOB, home_root=tmp_path, seat=seat, make_worker=lambda: worker, cap_usd=10.0) == "delivered"
    assert "records_envelope" not in seat.ops and "envelope" not in seat.ops  # its home says which lane it is


# -- the seat's commands --------------------------------------------------------------------------


class _Seat(seat_records.RecordsOps):
    layout = {"JOBS_PYTHON": "py", "RECORDS_QUEUE": "/run/q", "JOBS_RUN": "/run/smd-jobs"}

    def __init__(self, codes: list[int], out: bytes = b'{"ok": true}\n') -> None:
        self.codes, self.out, self.sent = codes, out, []

    def _root(self, argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        self.sent.append(argv)
        return subprocess.CompletedProcess(argv, self.codes.pop(0) if self.codes else 0, self.out, b"")

    def _read_file(self, path: str) -> bytes | None:
        self.sent.append(["read", path])
        return None

    from contextlib import contextmanager

    @contextmanager
    def _placed(self, path: str, data: bytes, owner: str = "") -> Any:
        yield True


def test_the_records_lanes_lines_name_its_module_and_keep_its_forty_character_note() -> None:
    seat = _Seat([0, 0])
    seat.op_records_take(JOB)
    seat.op_records_end(JOB, "no_matter", 7)
    assert seat.sent[0] == ["py", "-m", "jobs.records.workspace_job", "take", JOB, "--by", "workrunner"]
    assert seat.sent[1][3:] == ["end", JOB, "could-not", "no_matter", "--cents", "7", "--by", "workrunner"]
    assert _Seat([]).op_records_progress(JOB, "s" * 41) == {"ok": False, "error": "progress_not_a_marker"}
    assert _Seat([0]).op_records_progress(JOB, "s" * 40)["ok"] is True
    gone = _Seat([])
    assert gone.op_records_envelope(JOB) == {"ok": False, "error": "not_queued"}
    assert [s[1] for s in gone.sent] == [f"/run/q/{JOB}.json", f"/run/smd-jobs/records-jobs/{JOB}/envelope.json"]


@pytest.mark.parametrize(
    ("codes", "want"),
    [([0], {"ok": True, "digest": "x"}), ([5], {"ok": False, "error": "changed", "why": ""}),
     ([2], {"ok": False, "error": "send_refused", "why": ""}), ([3, 0], {"ok": True, "digest": "x"}),
     ([3, 3], {"ok": False, "error": "send_retry"})],
)  # fmt: skip
def test_the_sends_answer_is_read_by_its_exit_and_a_confirm_cut_short_is_sent_once_more(codes, want) -> None:
    seat = _Seat(list(codes), b'{"digest": "x"}\n')
    assert seat.op_records_send(JOB, {"job_id": JOB}, "x", "p1") == want
    sends = [a for a in seat.sent if "jobs.records.send_by_workspace" in a]
    assert len(sends) == min(len(codes), 2) and sends[0][-4:] == ["--confirm", "x", "--plan", "p1"]
    dry = _Seat([3], b"{}\n")
    assert dry.op_records_send_dry(JOB, {"job_id": JOB}) == {"ok": True}  # a read that failed for now: once more
    assert len(dry.sent) == 2 and dry.sent[0][-1] == "--dry-run"


def test_the_listing_program_is_valid_python() -> None:
    compile(seat_records.LISTING_SCRIPT, "listing", "exec")


class _PageTools:
    """Three pages: a text layer, a scan that renders, a scan that cannot be rendered."""

    def __init__(self) -> None:
        self.rendered: list[int] = []

    def page_count(self, pdf: Path) -> int:
        return 3

    def page_texts(self, pdf: Path, count: int, work: Path) -> list[str]:
        return ["Date of service 03/02/2024 Mercy ER visit, chief complaint neck pain", "", ""]

    def render(self, pdf: Path, page: int, dest: Path) -> None:
        from workrunner_adapters import chron_records

        self.rendered.append(page)
        if page == 3:
            raise chron_records.ToolFailed("pdftoppm wrote no image")
        dest.write_bytes(b"\xff\xd8 jpeg")


def test_page_text_lays_out_text_pages_and_pictures_of_scans_from_the_one_pull(tmp_path: Path) -> None:
    seat = RecordsSeat()
    home = tmp_path / "h"
    assert seat_records_job.lay_out(seat_records_job.Sitting(JOB, home, seat, seat.envelope(), {})) is None
    tools = _PageTools()
    door = seat_records_job.RecordsDoorway(home, "24-118", seat, tools)
    got = door.read("page_text", {"matter": "24-118", "file": ER})["path"]
    names = sorted(p.name for p in Path(got).iterdir() if not p.name.startswith("."))
    assert names == ["page-00001.txt", "page-00002.jpg"]  # page 3 neither read nor rendered: no file
    assert door.read("page_count", {"matter": "24-118", "file": ER}) == {"page_count": 3}
    assert door.read("page_text", {"matter": "24-118", "file": ER})["path"] == got
    assert seat.pulls == [[ER]] and tools.rendered == [2, 3]  # one pull, one layout, kept
    assert door.read("page_text", {"matter": "24-118", "file": VIDEO}) == {"path": None}
    assert door.read("page_text", {"matter": "24-118", "file": HUGE}) == {"path": None}
    with pytest.raises(KeyError):
        door.read("page_text", {"matter": "25-001", "file": ER})


def test_the_job_spends_no_more_than_the_firms_cap_and_month_left_and_a_spent_month_takes_nothing(
    tmp_path: Path, stand_in
) -> None:
    stand_in([item(1, "the police report", "attached", [POLICE])])
    seat = RecordsSeat()
    seat.month_left = 3_000_000  # less than the firm's 10 USD per-job cap
    assert _run(tmp_path / "a", seat) == "delivered"
    import sqlite3

    db = tmp_path / "a" / "workrunner" / JOB / "state" / "records" / "state.db"
    conn = sqlite3.connect(db)
    inputs = conn.execute("SELECT inputs_json FROM jobs").fetchone()[0]
    cap = conn.execute("SELECT cost_cap FROM runs").fetchone()[0]
    assert json.loads(inputs)["cap_left_micros"] == 3_000_000 and cap == 3_000_000
    spent = RecordsSeat()
    spent.month_left = 0
    assert _run(tmp_path / "b", spent) == "cost_limit:monthly_budget"
    assert "records_take" not in spent.ops  # nothing taken: the month's budget is SMD's to raise


def test_a_combined_file_left_unsearched_is_named_by_id_never_fetched_and_one_file_cut_twice_is_two_entries(
    tmp_path: Path, stand_in
) -> None:
    unsearched = item(1, "the ER visit of March 2", "cannot_cut", [])
    unsearched["refused"] = [{**item(0, "", "", [ER])["files"][0], "why": "cannot_cut"}]
    mixed = item(2, "the police report and the MRI of June", "attached", [POLICE])
    mixed["refused"] = [{**item(0, "", "", [MRI_A])["files"][0], "why": "too_long_to_search"}]
    twice = item(3, "pages 3-5 and 9-11 of the police report", "attached", [(POLICE, "3-5"), (POLICE, "9-11")])
    stand_in([unsearched, mixed, twice])
    seat = RecordsSeat()
    assert _run(tmp_path, seat) == "delivered"
    items = {i["n"]: i for i in _record(seat)["items"]}
    one = {"sha256": sha(body(POLICE)), "size": len(body(POLICE))}
    assert items[1] == {"n": 1, "asked": "the ER visit of March 2", "reason": "found",
                        "files": [{"file_id": ER, "unsearched": "cannot_cut"}], "for_another_person": False}  # fmt: skip
    assert items[2]["reason"] == "found" and items[2]["files"] == [
        {"file_id": POLICE, **one},
        {"file_id": MRI_A, "unsearched": "too_long_to_search"},
    ]  # attached beside the combined file left unsearched, which the seat names and never fetches
    assert items[3]["files"] == [
        {"file_id": POLICE, "pages": "3-5", **one},
        {"file_id": POLICE, "pages": "9-11", **one},
    ]
    assert seat.pulls == [[POLICE]]  # the cut file once; a file left unsearched never
