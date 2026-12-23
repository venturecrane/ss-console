"""A lead cannot stage a copy of a file the matter holds, and a staging a filing cut short is not sent again unchanged
(matter_copies.py, through handover_from_worker ``stage_result`` and finish_from ``finish``, as bin/ops-monitor runs
them). The seat is a fake that keeps the matter's files; every name, id and byte is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import finish_from, handover_from_worker, handover_staged, lead_says, matter_copies
from workrunner_adapters import result_check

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
        self.record: dict[str, Any] | None = None

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "handover_row":
            return {"ok": True, "supports": ["message"], "row": {"id": OWED, "reason": "request", "matter_id": MATTER,
                                                                 "envelope": {"lane": "drafting"}, "delivered": []}}  # fmt: skip
        if op == "matter_listing":
            rows = [{"id": i, "name": n, "size": len(d), "folder": fo} for i, (n, d, fo) in self.files.items()]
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
        return {"ok": True}

    def _file(self, args: dict[str, Any]) -> dict[str, Any]:
        data = Path(args["path"]).read_bytes()
        fid = f"fi-{len(self.files) + 1}"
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
