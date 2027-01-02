"""A firm task request's route on the workspace (handed_task ``to_monitor``): handed to its conversation's lead at
once, its request laid out and nothing pulled or prepared; its runaway stop and conversation written; and a
chronology's delivery carries its page debit (``chronology_record``). Every value is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from records_contract import first_copy

from document_deliverables.coordinator import limit
from document_deliverables.support import handed_task, row_home, row_tools
from workspace_broker import handed, handed_chron

OWED = "01JREQUEST0000000000000000"
MATTER = "m-0417"


class Seat:
    def __init__(self, *, pulled: bool = True) -> None:
        self.ops: list[str] = []
        self.pulled = pulled

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "handover_mail":
            return {"ok": True, "request": {"text": "Please draft the mediation brief."}, "thread": []}
        if op == "pull_matter":
            (Path(args["dest"]) / "f-1 Report.pdf").write_bytes(b"%PDF-1.4 invented")
            return {"ok": self.pulled}
        if op == "rules":
            Path(args["dest"]).write_text("1. The firm's caption.\n")
        return {"ok": True}


def _row(**kw: Any) -> dict[str, Any]:
    return {"id": OWED, "reason": "request", "matter_id": MATTER, "matter_number": "2026-0417",
            "document_class": "mediation_brief", "envelope": {"work_kind": "drafting"}, **kw}  # fmt: skip


def test_a_request_is_handed_to_its_lead_at_once_with_nothing_pulled_or_prepared(tmp_path) -> None:
    """FALSIFIER (origin/main): pull and prepare the whole matter first and the request waits on a matter copy the
    lead may not need, and is held when the copy fails."""
    home = tmp_path / OWED
    home.mkdir()
    seat = Seat(pulled=False)
    assert handed_task.to_monitor(seat, home, _row(conversation_id="conv-invented-1")) == "to_monitor"
    assert "pull_matter" not in seat.ops and not (home / "prepared").exists()
    assert "mediation brief" in (home / "inputs" / "request" / handed_task.flow.REQUEST_FILES[0]).read_text()
    assert (home / "cap_usd").read_text().strip() == f"{limit.REQUEST_LIMIT_USD:.2f}"
    key = (home / handed_task.CONVERSATION).read_text().strip()
    assert key == handed_task.conversation_key({"conversation_id": "conv-invented-1"}) and len(key) == 20


def test_a_row_whose_conversation_was_not_named_at_the_claim_joins_it_on_the_next_refresh(tmp_path) -> None:
    """FALSIFIER: key the row once at the claim and it keeps a lead of its own beside its conversation's lead."""
    home = tmp_path / OWED
    home.mkdir()
    handed_task.to_monitor(Seat(pulled=False), home, _row())
    alone = (home / handed_task.CONVERSATION).read_text().strip()
    handed_task.refresh(Seat(pulled=False), home, _row(conversation_id="conv-invented-3"))
    joined = (home / handed_task.CONVERSATION).read_text().strip()
    assert joined != alone and joined == handed_task.conversation_key({"conversation_id": "conv-invented-3"})


def test_two_rows_of_one_conversation_share_its_key_and_a_row_with_none_has_its_own() -> None:
    one, two = ({"id": i, "conversation_id": "conv-invented-2"} for i in ("r1", "r2"))
    assert handed_task.conversation_key(one) == handed_task.conversation_key(two)
    assert handed_task.conversation_key({"id": "r3"}) != handed_task.conversation_key({"id": "r4"})


def test_the_runaway_stop_raises_lower_kind_caps_and_keeps_the_chronologys(tmp_path) -> None:
    pack = Path(handed_task.__file__).resolve().parents[2] / "packs" / "law_ca"
    assert handed_task.kind_cap_usd(_row(), pack) == limit.REQUEST_LIMIT_USD == 200.0
    assert handed_task.kind_cap_usd(_row(envelope={"work_kind": "medchron"}), pack) == 450.0
    assert handed_task.kind_cap_usd({"envelope": {"work_kind": "an_invented_lane"}}, pack) == 200.0


def test_a_row_with_no_matter_lays_out_its_request(tmp_path) -> None:
    home = tmp_path / OWED
    home.mkdir()
    seat = Seat()
    assert handed_task.to_monitor(seat, home, _row(matter_id="")) == "to_monitor"
    asked = home / "inputs" / "request" / handed_task.flow.REQUEST_FILES[0]
    assert "mediation brief" in asked.read_text() and "pull_matter" not in seat.ops


def _prepared(home: Path, files: list[dict[str, Any]], manifest: list[dict[str, Any]]) -> None:
    (home / "prepared").mkdir(parents=True)
    row_home.matter_records(home).mkdir(parents=True)
    index = {"matter": MATTER, "files": files, "pages_read": {}}
    (home / "prepared" / "index.json").write_text(json.dumps(index))
    (row_home.matter_records(home) / "manifest.json").write_text(json.dumps({"files": manifest}))


def test_a_chronologys_record_is_its_covered_set_and_pages_read(tmp_path) -> None:
    """A file with every page read is covered; one still waiting on pages is not; an email is covered when its
    attachments are, its pages counted after each attachment's offset (chron_delivery.matter_rows)."""
    home = tmp_path / OWED
    files = [
        {"name": "f-1 Report.pdf", "file_id": "f-1", "read": [1, 2], "no_text": []},
        {"name": "f-2 Scan.pdf", "file_id": "f-2", "read": [1], "no_text": [2]},
        {"name": "a.pdf", "file_id": "e-3#1", "read": [1], "no_text": []},
        {"name": "b.pdf", "file_id": "e-3#2", "read": [1, 2], "no_text": []},
    ]
    manifest = [
        {"file": "f-1 Report.pdf", "file_id": "f-1", "page_count": 2},
        {"file": "f-2 Scan.pdf", "file_id": "f-2", "page_count": 2},
        {"file": "a.pdf", "file_id": "e-3#1", "page_count": 1, "parent_file_id": "e-3", "page_offset": 0},
        {"file": "b.pdf", "file_id": "e-3#2", "page_count": 2, "parent_file_id": "e-3", "page_offset": 1},
    ]
    _prepared(home, files, manifest)
    got = handed_task.chronology_record(home, _row(envelope={"work_kind": "medchron"}))
    assert got == {
        "chronology": {
            "covered": {"covered": ["e-3", "f-1"], "uncovered": ["f-2"], "pulled": 3},
            "read": [{"file_id": "e-3", "pages": [1, 2, 3]}, {"file_id": "f-1", "pages": [1, 2]}],
        }
    }
    assert handed_task.chronology_record(home, _row()) == {}  # not a chronology: no debit
    # Nothing read by either route: the lead is told, never a chronology filed with no pages behind it.
    assert handed_task.chronology_record(tmp_path / "none", _row(envelope={"work_kind": "medchron"})) == (
        "chronology_no_file_read_whole"
    )
    # An answer files no chronology document: no debit, whatever was read.
    assert handed_task.chronology_record(home, _row(envelope={"work_kind": "medchron"}), filed=False) == {}


def _pdf(pages: int) -> bytes:
    """A real PDF of ``pages`` blank pages, its cross-reference table at true offsets, so any reader counts them."""
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>"]
    objs += ["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>"] * pages
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objs, 1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


def test_a_chronologys_record_counts_the_pages_the_lead_read_itself(tmp_path) -> None:
    """No prepare: the pages ``row_tools read`` saved are the debit, the matter listing the rest uncovered, and a
    file is covered only when every page of it was read.
    FALSIFIER: count a file read on any page as covered and a chronology from pages 1 and 3 of a three-page file
    is filed as covering it."""
    home = tmp_path / OWED
    (home / row_tools.CASE_FILES / "files").mkdir(parents=True)
    (home / row_tools.CASE_FILES / "files" / "f-7 Clinic Notes.pdf").write_bytes(_pdf(3))
    (home / row_tools.CASE_FILES / "files" / "f-8 Bill.pdf").write_bytes(_pdf(1))
    for fid, n in (("f-7", 1), ("f-7", 3), ("f-8", 1)):
        (home / "pages" / fid).mkdir(parents=True, exist_ok=True)
        (home / "pages" / fid / f"{n}.txt").write_text(f"=== {fid}.pdf | page {n} ===\ninvented\n")
    listing = [{"id": "f-7", "name": "Clinic Notes.pdf"}, {"id": "f-8", "name": "Bill.pdf"},
               {"id": "f-9", "name": "Old.pdf", "deleted": True}]  # fmt: skip
    (home / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(listing))
    got = handed_task.chronology_record(home, _row(envelope={"work_kind": "medchron"}))
    assert got == {"chronology": {"covered": {"covered": ["f-8"], "uncovered": ["f-7"], "pulled": 2},
                                  "read": [{"file_id": "f-8", "pages": [1]}]}}  # fmt: skip
    handed_chron.pages(got["chronology"])  # the seat's own rule takes it: no read file left uncovered
    (home / "pages" / "f-7" / "2.txt").write_text("=== f-7.pdf | page 2 ===\ninvented\n")
    got = handed_task.chronology_record(home, _row(envelope={"work_kind": "medchron"}))
    assert isinstance(got, dict) and got["chronology"]["covered"]["covered"] == ["f-7", "f-8"]


def test_a_chronology_whose_prepare_failed_counts_a_scan_only_once_it_was_read(tmp_path, capsys) -> None:
    """prepare failed: ``row_tools read`` lays out a page's text layer only; a scanned page and an image file, never
    opened, stay unread and the file uncovered. Once the lead opened them and saved its reading (``save``), a blank
    page included, they are read and the chronology covers both files.
    FALSIFIER: count a page with no text as read because it was laid out, and a scan nobody opened is reported as
    covered."""
    home = tmp_path / OWED
    files = home / row_tools.CASE_FILES / "files"
    files.mkdir(parents=True)
    (files / "f-7 Clinic Notes.pdf").write_bytes(_pdf(2))  # scanned pages: no text layer
    (files / "f-8 Wound Photo.jpg").write_bytes(b"\xff\xd8\xff invented")
    (home / "prepare.out").write_text("prepare_failed\n")
    listing = [{"id": "f-7", "name": "Clinic Notes.pdf"}, {"id": "f-8", "name": "Wound Photo.jpg"}]
    (home / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(listing))
    refused = lambda op, args: {"ok": False, "error": "refused"}  # noqa: E731 - the seat's store holds nothing
    medchron = _row(envelope={"work_kind": "medchron"})
    assert row_tools.read(refused, home, "f-7", [1, 2]) == "saved 0 unsaved 2"
    assert row_tools.read(refused, home, "f-8", [1]) == "saved 0 unsaved 1"
    assert "save your reading" in capsys.readouterr().out
    assert handed_task.chronology_record(home, medchron) == "chronology_no_file_read_whole"
    (tmp_path / "said.txt").write_text("Invented visit note, page one.\n")
    (tmp_path / "blank.txt").write_text("")
    assert row_tools.save(home, "f-7", "1", tmp_path / "said.txt") == "saved 1"
    assert handed_task.chronology_record(home, medchron) == "chronology_no_file_read_whole"  # page 2 unread
    assert row_tools.save(home, "f-7", "2", tmp_path / "blank.txt") == "saved 1"  # read, and blank
    assert row_tools.save(home, "f-8", "1", tmp_path / "said.txt") == "saved 1"
    assert row_tools.save(home, "f-8", "2", tmp_path / "said.txt") == "no_such_page"  # an image is one page
    got = handed_task.chronology_record(home, medchron)
    assert isinstance(got, dict) and got["chronology"]["covered"] == {
        "covered": ["f-7", "f-8"],
        "uncovered": [],
        "pulled": 2,
    }


class LibrarySeat(Seat):
    def __init__(self) -> None:
        super().__init__()
        self.kinds: list[str] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "library":
            self.kinds.append(args["kind"])
            (Path(args["examples_dir"]) / f"example of {args['kind']}.docx").write_bytes(b"invented")
        return super().__call__(op, args)


@pytest.mark.parametrize(
    ("work_kind", "kinds"),
    [("medchron", ["medical_chronology"]), ("demand", ["demand_letter.pre_suit", "demand_letter.litigation"])],
)
def test_a_new_chronology_or_demand_lays_out_its_work_kinds_own_examples(
    tmp_path: Path, work_kind: str, kinds: list
) -> None:
    """FALSIFIER: call the library only for a row's document class and a new demand or chronology (no class) lays
    out no example, so the format check has nothing of the firm's to compare against."""
    seat = LibrarySeat()
    home = tmp_path / OWED
    got = handed_task.lay_out(seat, _row(document_class="", envelope={"work_kind": work_kind}), home / "inputs")
    assert got["ok"] and seat.kinds == kinds
    examples = sorted(p.name for p in (home / "inputs" / "examples").rglob("*.docx"))
    assert examples == sorted(f"example of {k}.docx" for k in kinds)


def test_a_drafting_rows_class_is_its_one_library_slot() -> None:
    assert handed_task.library_slots(_row()) == [("mediation_brief", "")]
    assert handed_task.library_slots(_row(document_class="", envelope={"work_kind": "drafting"})) == []


class LiveSeat:
    """The matter's live copies by id: ``live`` file id -> sha256 now; a pull writes the new bytes."""

    def __init__(self, live: dict[str, str]) -> None:
        self.live, self.ops = live, []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "read_sha":
            fid = args["file_id"]
            return {"ok": fid in self.live, "sha256": self.live.get(fid)}
        if op == "pull_files":
            ((fid, name),) = args["files"].items()
            (Path(args["dest"]) / name).write_bytes(b"the firm's edit")
            return {"ok": True, "sha256": {fid: self.live[fid]}}
        return {"ok": True}


def test_a_worker_sent_back_starts_from_the_firms_live_version(tmp_path: Path) -> None:
    """FALSIFIER: keep the first lay-out's copies and a worker sent back after the firm edited the document
    revises the old bytes; the finish then refuses (the base changed) on every try."""
    from document_deliverables.seat.calls.seat_revise import KEPT

    home = tmp_path / OWED
    folder = home / "inputs" / "delivered"
    folder.mkdir(parents=True)
    (folder / "Brief.docx").write_bytes(b"as delivered")
    (folder / "Notes.docx").write_bytes(b"as delivered")
    kept = {"folder_id": "fo-1", "files": {
        "fi-1": {"name": "Brief.docx", "base_sha256": "1" * 64, "bytes": 12},
        "fi-2": {"name": "Notes.docx", "base_sha256": "2" * 64, "bytes": 12},
    }}  # fmt: skip
    (home / "inputs" / KEPT).write_text(json.dumps(kept))
    seat = LiveSeat({"fi-1": "9" * 64, "fi-2": "2" * 64})
    assert handed_task.refresh_delivered(seat, home, MATTER) == ["fi-1"]
    now = json.loads((home / "inputs" / KEPT).read_text())["files"]
    assert now["fi-1"]["base_sha256"] == "9" * 64 and now["fi-2"]["base_sha256"] == "2" * 64
    assert (folder / "Brief.docx").read_bytes() == b"the firm's edit"
    assert (folder / "Notes.docx").read_bytes() == b"as delivered"
    # The work may have been begun from the first copy: it is on record, and a second edit does not move it.
    assert first_copy.sha(home, "fi-1") == "1" * 64 and not first_copy.path(home, "fi-2").exists()
    assert handed_task.refresh_delivered(LiveSeat({"fi-1": "8" * 64}), home, MATTER) == ["fi-1"]
    assert first_copy.sha(home, "fi-1") == "1" * 64
    # Work to be done again waits for the lead's own fetch: a copy laid out meanwhile is no first copy.
    first_copy.start_over(home, "fi-1")
    assert handed_task.refresh_delivered(LiveSeat({"fi-1": "7" * 64}), home, MATTER) == ["fi-1"]
    assert first_copy.sha(home, "fi-1") == "" and first_copy.path(home, "fi-1").exists()
    # A file that cannot be read now is left as it was.
    assert handed_task.refresh_delivered(LiveSeat({}), home, MATTER) == []


def test_work_begun_before_a_newer_copy_was_laid_out_is_refused(tmp_path: Path) -> None:
    """Handed back after the refresh, with no word of what it was made from. FALSIFIER: leave the record out of
    ``refresh_delivered`` and it passes as made from the firm's edit, which it would undo."""
    from document_deliverables.support import result_check
    from document_deliverables.seat.calls.seat_revise import KEPT

    home, now = tmp_path / OWED, hashlib.sha256(b"the firm's edit").hexdigest()
    (home / "inputs" / "delivered").mkdir(parents=True)
    (home / "inputs" / "delivered" / "Brief.docx").write_bytes(b"as delivered")
    first = {"name": "Brief.docx", "base_sha256": hashlib.sha256(b"as delivered").hexdigest(), "bytes": 12}
    (home / "inputs" / KEPT).write_text(json.dumps({"files": {"fi-1": first}}))
    (tmp_path / "made.docx").write_bytes(b"as delivered, and ours")
    row = _row(delivered=[{"file_id": "fi-1", "name": "Brief.docx"}])
    result = {"form": "revision", "files": [{"path": str(tmp_path / "made.docx"), "file_id": "fi-1"}]}
    assert result_check.resolve(home, row, result, None, OWED)[1] == []
    assert handed_task.refresh_delivered(LiveSeat({"fi-1": now}), home, MATTER) == ["fi-1"]
    files, found = result_check.resolve(home, row, result, None, OWED)
    assert not files and [f["code"] for f in found] == ["base_not_live"]


def test_a_later_email_on_the_row_is_laid_out_beside_the_request(tmp_path: Path) -> None:
    home = tmp_path / OWED
    also = [{"request_ref": "<later-1@firm.example>", "request_text": "Invented: also add the exhibit list."}]
    handed_task.write_also(_row(envelope={"work_kind": "drafting", "also": also}), home / "inputs" / "request")
    text = (home / "inputs" / "request" / handed_task.ALSO_FILE).read_text()
    assert "<later-1@firm.example>" in text and "also add the exhibit list" in text


class RowSeat(Seat):
    """A seat whose handed request row has ``reason`` and ``matter`` (none by default)."""

    def __init__(self, reason: str, matter: str = "") -> None:
        super().__init__()
        self.reason, self.matter = reason, matter

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "handover_row":
            self.ops.append(op)
            return {"ok": True, "row": _row(reason=self.reason, matter_id=self.matter, envelope={})}
        if op == "handover_end":
            self.ops.append(op)
            return {"ok": True}
        return super().__call__(op, args)


@pytest.mark.parametrize("reason", sorted(handed.REASONS))
def test_every_hand_over_reason_goes_to_the_lead(tmp_path, monkeypatch, reason) -> None:
    """Every row of every reason goes to the workspace's lead, a second claim of it too."""
    taken: list[dict[str, Any]] = []
    monkeypatch.setattr(handed_task, "to_monitor", lambda _s, _h, row: taken.append(row) or "to_monitor")
    assert handed_task.run_task(OWED, home_root=tmp_path, seat=RowSeat(reason)) == "to_monitor" and len(taken) == 1
    assert handed_task.run_task(OWED, home_root=tmp_path, seat=RowSeat(reason)) == "to_monitor"


def test_a_could_not_reply_row_with_no_matter_goes_to_the_monitor_with_its_request_laid_out(tmp_path) -> None:
    """The live case: a could_not_reply row naming no matter ended ``matter_not_settled`` in seconds, nothing at the
    workspace. FALSIFIER: check the matter before handing the row on and it ends ``matter_not_settled``."""
    home = tmp_path / OWED
    seat = RowSeat("could_not_reply")
    assert handed_task.run_task(OWED, home_root=tmp_path, seat=seat) == "to_monitor"
    assert "handover_end" not in seat.ops and not (home / "could_not.seen").exists()
    assert "Please draft the mediation brief." in (home / "inputs" / "request" / "request.txt").read_text()


def test_a_chronologys_record_names_only_the_matters_files_read_whole(tmp_path) -> None:
    """Pages read of a file the record does not cover (one read in part, or a copy of a document the workspace filed,
    which is not on the matter's listing) are never in its read rows, so the seat's own rule takes the record.
    FALSIFIER: debit every page read and the seat refuses the delivery ``chronology_bad_record`` (2026-12-17)."""
    home = tmp_path / OWED
    files = home / row_tools.CASE_FILES / "files"
    files.mkdir(parents=True)
    (files / "f-21 Intake.pdf").write_bytes(_pdf(2))
    (files / "f-22 Imaging.pdf").write_bytes(_pdf(4))
    (files / "filed-ab12 Chronology.pdf").write_bytes(_pdf(1))
    reads = (("f-21", 1), ("f-21", 2), ("f-22", 2), ("filed-ab12", 1))
    for fid, n in reads:
        (home / "pages" / fid).mkdir(parents=True, exist_ok=True)
        (home / "pages" / fid / f"{n}.txt").write_text(f"=== {fid}.pdf | page {n} ===\ninvented\n")
    listing = [{"id": "f-21", "name": "Intake.pdf"}, {"id": "f-22", "name": "Imaging.pdf"}]
    (home / row_tools.CASE_FILES / "listing.json").write_text(json.dumps(listing))
    got = handed_task.chronology_now(home)
    assert got == {"covered": {"covered": ["f-21"], "uncovered": ["f-22"], "pulled": 2},
                   "read": [{"file_id": "f-21", "pages": [1, 2]}]}  # fmt: skip
    covered, read, unread = handed_chron.pages(got)
    assert read == {"f-21": [1, 2]} and unread == []
