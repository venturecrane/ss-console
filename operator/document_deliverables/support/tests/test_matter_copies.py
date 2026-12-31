"""A lead cannot stage a copy of a file the matter holds, and a staging a filing cut short is not sent again unchanged
(matter_copies.py, through handover_from_worker ``stage_result`` and finish_from ``finish``, as bin/ops-monitor runs
them). The seat is a fake that keeps the matter's files; every name, id and byte is invented."""

from __future__ import annotations

import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import (
    seat_upload,
    finish_from,
    handover_from_worker,
    handover_staged,
    lead_says,
    matter_copies,
)
from document_deliverables.support import result_check

OWED = "01JF1N1SHC0PY0000000000000"
MATTER = "matter-invented-77"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class MatterSeat:
    """The seat for one row and its matter: the matter's files kept by id (name, bytes, folder), each new file filed
    onto it, and every op counted. ``die_on``: a file name whose filing is cut off mid-call (the finish's process
    stops there), once."""

    def __init__(self, files: dict[str, tuple[str, bytes, str]] | None = None) -> None:
        self.files = dict(files or {})
        self.ops: list[str] = []
        self.die_on = ""
        self.slow_on = ""  # a file name whose upload lands but is not read back at once (the direct route's begin)
        self.fail: set[str] = set()  # ops that answer with an error
        self.modified = True  # whether the listing gives each file's change time
        self.record: dict[str, Any] | None = None

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op in self.fail:
            return {"ok": False, "error": "seat_unreachable"}
        if op == "handover_row":
            return {"ok": True, "supports": ["message"], "row": {"id": OWED, "reason": "request", "matter_id": MATTER,
                                                                 "envelope": {"lane": "drafting"}, "delivered": []}}  # fmt: skip
        if op == "matter_listing":
            rows = [{"id": i, "name": n, "size": len(d), "folder": fo, "modified": self.modified and f"v{len(d)}-{_sha(d)[:6]}"}
                    for i, (n, d, fo) in self.files.items()]  # fmt: skip
            return {"ok": True, "files": rows}
        if op == "read_sha":
            got = self.files.get(str(args["file_id"]))
            return {"ok": True, "sha256": _sha(got[1]), "folder_id": "fo-1", "name": got[0]} if got else {"ok": False}
        if op == "file":
            return self._file(args)
        if op == "handover_answered":
            return {"ok": True, "answered": False} if not args.get("reclaim") else {"ok": True}
        if op == "handover_deliver":
            self.record = args["record"]
            return {"ok": True, "reply": "sent"}
        if op == "matter_folders":  # each folder named is made (matter_folders.py)
            return {"ok": True, "folders": [], "files": []}
        return {"ok": True, "folder_id": "fo-1"}

    def _file(self, args: dict[str, Any]) -> dict[str, Any]:
        data = Path(args["path"]).read_bytes()
        begun = Path(args.get("begun") or "")
        if args.get("begun") and begun.exists():  # resumed by id: the same file, never a second upload
            fid = json.loads(begun.read_text())["file_id"]
            return {"ok": True, "folder_id": "fo-1", "file_id": fid, "name": args["name"], "bytes": len(data),
                    "sha256": _sha(self.files[fid][1])}  # fmt: skip
        fid = f"fi-{len(self.files) + 1}"
        if args["name"] == self.slow_on:  # its begin recorded, the bytes landed, the read-back timed out
            self.slow_on = ""
            begun.parent.mkdir(parents=True, exist_ok=True)
            begun.write_text(json.dumps({"file_id": fid, "sha256": _sha(data)}))
            self.files[fid] = (args["name"], data, "Operator Filings")
            return {"ok": False, "error": seat_upload.UPLOAD_PENDING}  # the seat's answer: the next tick, by id
        self.files[fid] = (args["name"], data, "Operator Filings")
        if args["name"] == self.die_on:
            self.die_on = ""
            raise KeyboardInterrupt  # the finish's process stops mid-call: the file is on the matter, unproven
        return {"ok": True, "folder_id": "fo-1", "file_id": fid, "name": args["name"], "bytes": len(data),
                "sha256": _sha(data)}  # fmt: skip


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(handover_staged.INBOX_ENV, str(tmp_path / "inbox"))
    h = tmp_path / "workrunner" / OWED
    h.mkdir(parents=True)
    return h


def _result(tmp: Path, files: dict[str, bytes]) -> dict[str, Any]:
    """A new_document result filing each ``name: bytes``, its message naming every one."""
    work = tmp / "work"
    work.mkdir(exist_ok=True)
    out = []
    for name, data in files.items():
        (work / name).write_bytes(data)
        out.append({"path": str(work / name), "name": name, "folder_name": "Invented Folder"})
    return {"form": "new_document", "files": out, "message": "Filed: " + ", ".join(files) + "."}


def _stage(seat: MatterSeat, home: Path, result: dict[str, Any]) -> str:
    return handover_from_worker.stage_result(seat, home, OWED, result)


def _finish(seat: MatterSeat, home: Path) -> str:
    out = home / handover_staged.OUT
    return finish_from.finish(OWED, out=out, home_root=home.parent, seat=seat, claims=home.parent / "claims")


def _findings(home: Path) -> list[dict[str, Any]]:
    return json.loads((home / result_check.CHECK_JSON).read_text())["findings"]


def _nothing_held_or_sent(seat: MatterSeat, home: Path) -> None:
    assert not (home / handover_staged.OUT).exists()
    assert not {"file", "file_version", "handover_deliver", "handover_stage"} & set(seat.ops)


NOTES = b"Invented clinic notes, every word made up for this test.\n"
SAME_LENGTH = b"Invented clinic notes, every word made up for that test.\n"
LETTER = b"An invented letter to an invented adjuster.\n"


# -- 1. a new file the matter already holds -------------------------------------------------------------------------


def test_a_copy_of_a_matter_file_is_refused_with_where_it_sits(tmp_path: Path, home: Path) -> None:
    """FALSIFIER: drop ``copies`` from matter_copies ``sort_out`` and the copy stages for filing."""
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", NOTES, "Medical/Invented Clinic")})
    assert _stage(seat, home, _result(tmp_path, {"Clinic Notes.txt": NOTES})) == handover_from_worker.CHECK_FAILED
    (found,) = _findings(home)
    assert found["code"] == matter_copies.COPY and found["fixable"] is True
    assert '"Clinic Notes.txt" in the folder "Medical/Invented Clinic" (file id f-9)' in found["say"]
    assert found["say"] == lead_says.said({k: v for k, v in found.items() if k != "say"})["say"]
    _nothing_held_or_sent(seat, home)


def test_a_different_file_under_the_same_name_and_size_is_not_refused(tmp_path: Path, home: Path) -> None:
    """Same name, same byte count, other bytes: read by id and found different. FALSIFIER: compare by name and size
    in ``copies`` and this genuinely new file is refused."""
    assert len(SAME_LENGTH) == len(NOTES)
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", NOTES, "Medical")})
    assert _stage(seat, home, _result(tmp_path, {"Clinic Notes.txt": SAME_LENGTH})) == handover_staged.ENDING
    assert "read_sha" in seat.ops and _findings(home) == []


def test_a_renamed_copy_is_refused(tmp_path: Path, home: Path) -> None:
    """The variation the fix was not built from: the matter's file staged under another name. FALSIFIER: require the
    listed name to match in ``copies`` and the renamed copy stages."""
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", NOTES, "")})
    assert _stage(seat, home, _result(tmp_path, {"Exhibit 4.txt": NOTES})) == handover_from_worker.CHECK_FAILED
    (found,) = _findings(home)
    assert found["code"] == matter_copies.COPY and found["file"] == "Exhibit 4.txt"
    assert "the matter's top folder" in found["say"]
    _nothing_held_or_sent(seat, home)


# -- 2. a filing cut short ------------------------------------------------------------------------------------------


def _cut_short(tmp_path: Path, home: Path) -> tuple[MatterSeat, dict[str, Any]]:
    """Two files staged; the finish files the first, and its process stops while the second is being filed. The
    finish run again ends cut short, as the live row did."""
    seat = MatterSeat()
    result = _result(tmp_path, {"Letter.txt": LETTER, "Clinic Copy.txt": NOTES})
    assert _stage(seat, home, result) == handover_staged.ENDING
    seat.die_on = "Clinic Copy.txt"
    with pytest.raises(KeyboardInterrupt):
        _finish(seat, home)
    assert _finish(seat, home) == matter_copies.CUT_SHORT
    assert [n for n, _d, _f in seat.files.values()] == ["Letter.txt", "Clinic Copy.txt"]
    seat.ops.clear()
    return seat, result


def test_the_same_staging_after_a_cut_short_filing_is_refused_then_handed_to_smd(tmp_path: Path, home: Path) -> None:
    """FALSIFIER: drop ``unchanged`` from ``sort_out`` and the same staging is staged and cut short forever; never
    mark it ``again`` and the lead is sent back with it forever. The file that landed is never refused as a copy."""
    seat, result = _cut_short(tmp_path, home)
    seat.files.pop("fi-2")  # the cut-short file did not reach the matter: only the unchanged refusal stands
    assert _stage(seat, home, result) == handover_from_worker.CHECK_FAILED
    (found,) = _findings(home)
    assert found["code"] == matter_copies.UNCHANGED and found["fixable"] is True and '"Clinic Copy.txt"' in found["say"]
    _nothing_held_or_sent(seat, home)
    assert (home / handover_staged.FINISH_HOME / finish_from.FINISH_FILED).is_file()  # the receipts stand
    assert _stage(seat, home, result) == handover_from_worker.CHECK_FAILED
    (again,) = _findings(home)
    assert again["code"] == matter_copies.UNCHANGED and again["fixable"] is False  # bin/ops-monitor: SMD's
    _nothing_held_or_sent(seat, home)
    assert [n for n, _d, _f in seat.files.values()] == ["Letter.txt"]  # nothing filed twice, nothing more filed


def test_a_changed_staging_after_a_cut_short_filing_files_only_what_did_not_land(tmp_path: Path, home: Path) -> None:
    """The live case: the cut-short file was a copy of the matter's own. Staged again unchanged it is refused as the
    copy it is, with where it sits; taken out, the staging passes, the filed letter is carried by its real id and
    filed once, and the finish files only the new file. FALSIFIER: drop ``carried`` from the record in
    handover_from_worker ``deliver`` and the finish refuses the reply's unfiled letter; hold the carried file again
    and it is filed twice."""
    seat, result = _cut_short(tmp_path, home)
    assert _stage(seat, home, result) == handover_from_worker.CHECK_FAILED
    codes = {f["code"] for f in _findings(home)}
    assert codes == {matter_copies.COPY, matter_copies.UNCHANGED}  # the copy, named where it sits
    _nothing_held_or_sent(seat, home)
    changed = _result(tmp_path, {"Letter.txt": LETTER, "Summary.txt": b"An invented summary.\n"})
    assert _stage(seat, home, changed) == handover_staged.ENDING
    manifest = json.loads((home / handover_staged.OUT / handover_staged.FINISH).read_text())
    assert [f["name"] for f in manifest["filings"]] == ["Summary.txt"]  # the letter is not held again
    assert _finish(seat, home) == "delivered"
    names = [n for n, _d, _f in seat.files.values()]
    assert names.count("Letter.txt") == 1 and names.count("Summary.txt") == 1
    assert seat.record is not None
    assert {f["file_id"] for f in seat.record["files"]} == {"fi-1", "fi-3"}  # the letter by its real id
    assert list(home.glob(f"{handover_staged.FINISH_HOME}-cut-*/{finish_from.FINISH_FILED}"))  # receipts kept


def test_the_finishs_cut_short_ending_tells_the_lead_what_to_do(tmp_path: Path, home: Path) -> None:
    """bin/ops-monitor resumes the lead with the finish's own words for its ending (lead_says ``--by-verb``)."""
    for end in matter_copies.CUT_ENDS:
        assert lead_says.BY_VERB["finish", end] == matter_copies.CUT_SAY
    _seat, _result_ = _cut_short(tmp_path, home)
    mark = finish_from.cut_mark(home / handover_staged.FINISH_HOME)
    assert mark is not None and mark["name"] == "Clinic Copy.txt" and mark["end"] == matter_copies.CUT_SHORT


# -- review of #4860: a begun upload is resumed by code; identity unread is never a pass ------------------------------


def test_a_read_back_that_timed_out_on_a_begun_upload_is_resumed_by_id_and_lands_once(
    tmp_path: Path, home: Path
) -> None:
    """FALSIFIER: write the cut mark for every unproven filing (finish_from ``file_all``) and the begun upload is
    handed to the lead, whose same files are refused twice and go to SMD."""
    seat = MatterSeat()
    assert _stage(seat, home, _result(tmp_path, {"Letter.txt": LETTER, "Big.txt": NOTES})) == handover_staged.ENDING
    seat.slow_on = "Big.txt"
    assert _finish(seat, home) == finish_from.UPLOAD_WAIT  # code waits a tick: nothing is the lead's
    assert finish_from.cut_mark(home / handover_staged.FINISH_HOME) is None
    assert _finish(seat, home) == "delivered"
    assert sorted(n for n, _d, _f in seat.files.values()) == ["Big.txt", "Letter.txt"]  # one copy each


def test_a_changed_staging_after_a_begun_upload_resumes_the_old_finish_never_a_second_copy(
    tmp_path: Path, home: Path
) -> None:
    """A lead that changes a byte to get past: the begun finish runs on, by id. FALSIFIER: let a cut mark stand
    beside a begun record and the changed file is filed beside the one already landing."""
    seat = MatterSeat()
    assert _stage(seat, home, _result(tmp_path, {"Big.txt": NOTES})) == handover_staged.ENDING
    seat.slow_on = "Big.txt"
    assert _finish(seat, home) == finish_from.UPLOAD_WAIT
    assert _stage(seat, home, _result(tmp_path, {"Big.txt": SAME_LENGTH})) == "finish_begun"
    assert _finish(seat, home) == "delivered"
    assert [(n, d) for n, d, _f in seat.files.values()] == [("Big.txt", NOTES)]


def test_a_second_cut_short_on_a_new_staging_is_fixable_again(tmp_path: Path, home: Path) -> None:
    """The second-time hand-off counts per cut-short staging. FALSIFIER: drop the ``staged ==`` condition from
    handover_from_worker ``cut_short`` and a new cut short is handed to SMD at its first refusal."""
    seat, result = _cut_short(tmp_path, home)
    seat.files.pop("fi-2")
    for _ in range(2):
        assert _stage(seat, home, result) == handover_from_worker.CHECK_FAILED  # refused, then SMD's
    assert _findings(home)[0]["fixable"] is False
    changed = _result(tmp_path, {"Letter.txt": LETTER, "Summary.txt": b"An invented summary.\n", "Notes.txt": b"x\n"})
    assert _stage(seat, home, changed) == handover_staged.ENDING
    seat.die_on = "Notes.txt"
    with pytest.raises(KeyboardInterrupt):
        _finish(seat, home)
    assert _finish(seat, home) == matter_copies.CUT_SHORT
    seat.files.pop([i for i, (n, _d, _f) in seat.files.items() if n == "Notes.txt"][0])
    assert _stage(seat, home, changed) == handover_from_worker.CHECK_FAILED
    (found,) = _findings(home)
    assert found["code"] == matter_copies.UNCHANGED and found["fixable"] is True


def test_a_copy_is_found_by_the_bytes_as_staged_as_well_as_the_bytes_code_would_file() -> None:
    """FALSIFIER: compare only the bytes code would file (``held``) in ``copies``, and a file the matter holds as the
    lead staged it is filed again."""
    on = matter_copies.Against(lambda: [{"id": "f-1", "name": "A.txt", "size": len(NOTES)}], {"f-1": _sha(NOTES)}.get)
    (found,) = matter_copies.copies([("A.txt", NOTES, NOTES + b"scrubbed")], on)
    assert found["code"] == matter_copies.COPY


def test_a_matter_whose_files_cannot_be_listed_files_nothing_and_waits(tmp_path: Path, home: Path) -> None:
    """A stale or missing listing is not evidence of absence. FALSIFIER: read a failed listing as empty and the
    file is staged blind."""
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", NOTES, "")})
    seat.fail = {"matter_listing"}
    assert _stage(seat, home, _result(tmp_path, {"Copy.txt": NOTES})) == handover_from_worker.MATTER_UNREAD
    (found,) = _findings(home)
    assert found["code"] == matter_copies.UNREAD and '"Copy.txt"' in found["say"]
    _nothing_held_or_sent(seat, home)


def test_a_same_size_file_whose_bytes_cannot_be_read_files_nothing_and_waits(tmp_path: Path, home: Path) -> None:
    """FALSIFIER: read an unanswered read_sha as "different" and a file that landed is filed again."""
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", NOTES, "")})
    seat.fail = {"read_sha"}
    assert _stage(seat, home, _result(tmp_path, {"Copy.txt": NOTES})) == handover_from_worker.MATTER_UNREAD
    assert seat.ops.count("read_sha") == 1  # once a check, never twice
    _nothing_held_or_sent(seat, home)
    seat.fail = set()
    assert _stage(seat, home, _result(tmp_path, {"Other.txt": LETTER})) == handover_staged.ENDING  # no same size


# -- an unread match has a bound: past it the document is filed as new, and said so --------------------------------


def _past_the_bound(home: Path) -> None:
    from document_deliverables.support import verify_wait

    waits = home / matter_copies.WAITS
    got = json.loads(waits.read_text())
    waits.write_text(json.dumps({k: v - verify_wait.WAIT_S - 1 for k, v in got.items()}))


def test_a_same_size_file_that_never_reads_holds_the_result_only_to_the_bound(tmp_path: Path, home: Path) -> None:
    """FALSIFIER: no bound and a finished document waits for ever on a placeholder that never reads."""
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", NOTES, "")})
    seat.fail = {"read_sha"}
    result = _result(tmp_path, {"Copy.txt": NOTES})
    assert _stage(seat, home, result) == handover_from_worker.MATTER_UNREAD
    assert _stage(seat, home, result) == handover_from_worker.MATTER_UNREAD  # inside the bound: still held
    _past_the_bound(home)
    assert _stage(seat, home, result) == handover_staged.ENDING  # filed as new
    notes = json.loads((home / result_check.CHECK_JSON).read_text())["notes"]
    assert [n["code"] for n in notes if n["code"] == matter_copies.IDENTITY_UNPROVEN] == [
        matter_copies.IDENTITY_UNPROVEN
    ]


def test_a_listing_that_never_reads_holds_the_result_only_to_the_bound(tmp_path: Path, home: Path) -> None:
    """FALSIFIER: bound only the bytes read and a seat that never lists holds the document for ever."""
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", NOTES, "")})
    seat.fail = {"matter_listing"}
    result = _result(tmp_path, {"Copy.txt": NOTES})
    assert _stage(seat, home, result) == handover_from_worker.MATTER_UNREAD
    _past_the_bound(home)
    assert _stage(seat, home, result) == handover_staged.ENDING


def test_a_match_read_once_is_not_downloaded_again_while_the_file_is_unchanged(tmp_path: Path, home: Path) -> None:
    """FALSIFIER: keep no proven read and every same-size file is downloaded on every check."""
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", SAME_LENGTH, "")})
    result = _result(tmp_path, {"Copy.txt": NOTES})
    assert _stage(seat, home, result) == handover_staged.ENDING
    shutil.rmtree(home / handover_staged.OUT)
    assert _stage(seat, home, result) == handover_staged.ENDING
    assert seat.ops.count("read_sha") == 1
    seat.files["f-9"] = ("Clinic Notes.txt", NOTES, "")  # changed since (same size, new change time): read again
    shutil.rmtree(home / handover_staged.OUT)
    assert _stage(seat, home, result) == handover_from_worker.CHECK_FAILED
    assert seat.ops.count("read_sha") == 2 and _findings(home)[0]["code"] == matter_copies.COPY


def test_a_listed_file_of_no_bytes_is_never_read_as_a_match() -> None:
    """A placeholder left empty can never equal a staged file. FALSIFIER: count a size of 0 as a match to read and an
    empty staged file waits on every placeholder."""
    asked: list[str] = []
    on = matter_copies.Against(lambda: [{"id": "f-1", "name": "A.txt", "size": 0}], lambda f: asked.append(f) or None)
    assert matter_copies.copies([("A.txt", b"", b"")], on) == [] and asked == []


def test_a_listing_with_no_change_time_never_reuses_a_proven_read(tmp_path: Path, home: Path) -> None:
    """A same-size edit with no change time to show it: read again. FALSIFIER: key the kept read by size alone (or
    by the creation time) and an edit saved since is taken for the bytes read before."""
    seat = MatterSeat({"f-9": ("Clinic Notes.txt", SAME_LENGTH, "")})
    seat.modified = False
    result = _result(tmp_path, {"Copy.txt": NOTES})
    assert _stage(seat, home, result) == handover_staged.ENDING
    seat.files["f-9"] = ("Clinic Notes.txt", NOTES, "")  # edited since, same size
    shutil.rmtree(home / handover_staged.OUT)
    assert _stage(seat, home, result) == handover_from_worker.CHECK_FAILED
    assert seat.ops.count("read_sha") == 2 and _findings(home)[0]["code"] == matter_copies.COPY
