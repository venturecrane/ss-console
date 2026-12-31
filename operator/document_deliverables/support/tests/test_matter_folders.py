"""A lead's new file goes into the folder the matter already has, never a second one of the same name
(matter_folders.py, through handover_from_worker ``stage_result`` and finish_from ``finish``). The seat is a fake
that keeps the matter's folders and files; every name, id and byte is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import finish_from, handover_from_worker, handover_staged, lead_says, matter_folders
from document_deliverables.support import result_check
from document_deliverables.support.tests.test_matter_copies import OWED, MatterSeat, _finish, _findings, _result, _stage


class FolderSeat(MatterSeat):
    """The matter's folders by id (name, parent) as well as its files; a file given no folder id makes a folder of
    its name at the top, as the seat's own filing does (seat_scripts.py ``FOLDER_HEAD``)."""

    def __init__(self, folders: dict[str, tuple[str, str]], files: dict[str, tuple[str, bytes, str]]) -> None:
        super().__init__({i: (n, d, fo) for i, (n, d, fo) in files.items()})
        self.tree = dict(folders)  # id -> (name, parent id)
        self.into: list[tuple[str, str]] = []  # (file name, folder id) of each filing
        self.unread = False  # the folders cannot be listed (an outage)

    def _path(self, fid: str) -> str:
        name, parent = self.tree[fid]
        return (self._path(parent) if parent else "") + "/" + name

    def _make(self, name: str, parent: str) -> str:
        fid = f"fo-{len(self.tree) + 1}"
        self.tree[fid] = (name, parent)
        return fid

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "matter_folders":
            self.ops.append(op)
            if self.unread:
                return {"ok": False, "error": "seat_unreachable"}
            rows = [
                {"id": i, "name": n, "parentId": p or None, "path": self._path(i)} for i, (n, p) in self.tree.items()
            ]
            files = [{"folderId": fo, "created": f"2026-01-0{n + 1}"} for n, (_i, (_n, _d, fo)) in
                     enumerate(self.files.items())]  # fmt: skip
            return {"ok": True, "folders": rows, "files": files}
        if op == "make_folder":
            self.ops.append(op)
            return {"ok": True, "folder_id": self._make(args["name"], args["parent_id"])}
        return super().__call__(op, args)

    def _file(self, args: dict[str, Any]) -> dict[str, Any]:
        data = Path(args["path"]).read_bytes()
        folder = args["folder_id"] or self._make(args["folder_name"], "")
        self.into.append((args["name"], folder))
        fid = f"fi-{len(self.files) + 1}"
        self.files[fid] = (args["name"], data, folder)
        return {"ok": True, "folder_id": folder, "file_id": fid, "name": args["name"], "bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest()}  # fmt: skip


@pytest.fixture
def home(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv(handover_staged.INBOX_ENV, str(tmp_path / "inbox"))
    h = tmp_path / "workrunner" / OWED
    h.mkdir(parents=True)
    return h


DOC = b"An invented pleading, every word made up.\n"
OLD = b"An invented older document.\n"


def _file_into(tmp: Path, home: Path, seat: FolderSeat, folder: str) -> str:
    result = _result(tmp, {"Invented Pleading.txt": DOC})
    result["files"][0]["folder_name"] = folder
    assert _stage(seat, home, result) == handover_staged.ENDING
    return _finish(seat, home)


def test_a_file_named_into_a_folder_the_matter_has_goes_into_it(tmp_path: Path, home: Path) -> None:
    """The unseen variation: the lead's name differs from the folder's in case and a trailing space. FALSIFIER:
    drop the ``target`` call from finish_from ``file_all`` and a second "Pleadings" is made."""
    seat = FolderSeat({"fo-1": ("Pleadings", "")}, {"f-1": ("Old.txt", OLD, "fo-1")})
    assert _file_into(tmp_path, home, seat, "pleadings ") == "delivered"
    assert seat.into == [("Invented Pleading.txt", "fo-1")]
    assert [n for n, _p in seat.tree.values()] == ["Pleadings"]


def test_a_folder_the_matter_does_not_have_is_made_once(tmp_path: Path, home: Path) -> None:
    seat = FolderSeat({"fo-1": ("Pleadings", "")}, {})
    assert _file_into(tmp_path, home, seat, "Correspondence") == "delivered"
    assert seat.tree["fo-2"] == ("Correspondence", "") and seat.into == [("Invented Pleading.txt", "fo-2")]


def test_a_path_files_under_the_folders_that_exist_and_makes_only_the_rest(tmp_path: Path, home: Path) -> None:
    """FALSIFIER: make the whole path as one folder name (the old filing) and "Discovery/Responses/Set One" is one
    top-level folder."""
    seat = FolderSeat({"fo-1": ("Discovery", "")}, {})
    assert _file_into(tmp_path, home, seat, "Discovery/Responses/Set One") == "delivered"
    assert seat.tree["fo-2"] == ("Responses", "fo-1") and seat.tree["fo-3"] == ("Set One", "fo-2")
    assert seat.into == [("Invented Pleading.txt", "fo-3")]


def test_of_two_folders_of_one_name_the_one_holding_the_matters_files_is_used(tmp_path: Path, home: Path) -> None:
    """A matter that already has an empty copy beside the firm's folder. FALSIFIER: take the first listed in
    ``_pick`` and the file goes into the empty copy."""
    seat = FolderSeat({"fo-1": ("Pleadings", ""), "fo-2": ("Pleadings", "")}, {"f-1": ("Old.txt", OLD, "fo-2")})
    assert _file_into(tmp_path, home, seat, "Pleadings") == "delivered"
    assert seat.into == [("Invented Pleading.txt", "fo-2")] and len(seat.tree) == 2


def test_a_name_two_folders_have_at_different_paths_is_refused_naming_each(tmp_path: Path, home: Path) -> None:
    """Not guessed: the lead is told each path, and nothing is filed or sent. FALSIFIER: take the first match in
    ``find`` and the file goes into a folder the lead may not mean."""
    seat = FolderSeat({"fo-1": ("Plaintiff", ""), "fo-2": ("Defendant", ""), "fo-3": ("Responses", "fo-1"),
                       "fo-4": ("Responses", "fo-2")}, {})  # fmt: skip
    result = _result(tmp_path, {"Invented Pleading.txt": DOC})
    result["files"][0]["folder_name"] = "Responses"
    assert _stage(seat, home, result) == handover_from_worker.CHECK_FAILED
    (found,) = _findings(home)
    assert found["code"] == matter_folders.AMBIGUOUS
    assert '"Defendant/Responses", "Plaintiff/Responses"' in found["say"]
    assert not (home / handover_staged.OUT).exists() and seat.into == []
    result["files"][0]["folder_name"] = "Plaintiff/Responses"  # named by its path: filed there
    assert _stage(seat, home, result) == handover_staged.ENDING and _finish(seat, home) == "delivered"
    assert seat.into == [("Invented Pleading.txt", "fo-3")]


def test_a_folder_name_settled_only_at_filing_time_files_nothing(tmp_path: Path, home: Path) -> None:
    """A second folder of the name made after the check: the finish files nothing and says so in words the lead
    reads. FALSIFIER: drop the ``startswith("file_")`` stop and the file is filed into a guessed folder."""
    seat = FolderSeat({"fo-1": ("Plaintiff", ""), "fo-3": ("Responses", "fo-1")}, {})
    result = _result(tmp_path, {"Invented Pleading.txt": DOC})
    result["files"][0]["folder_name"] = "Responses"
    assert _stage(seat, home, result) == handover_staged.ENDING
    seat.tree |= {"fo-2": ("Defendant", ""), "fo-4": ("Responses", "fo-2")}
    assert _finish(seat, home) == matter_folders.FILE_AMBIGUOUS and seat.into == []
    assert lead_says.BY_VERB["finish", matter_folders.FILE_AMBIGUOUS]
    filed = home / handover_staged.FINISH_HOME / finish_from.FINISH_FILED
    assert not filed.exists() or not json.loads(filed.read_text() or "{}")  # no filing begun


def test_a_new_file_beside_a_revision_lands_in_the_revised_files_folder_with_no_lookup(tmp_path: Path) -> None:
    """A revision's delivered folder (``first_folder``) is where its new files go, as before: never looked up or
    made. FALSIFIER: resolve every new file's folder and the new file leaves its original's side."""
    seat = FolderSeat({"fo-9": ("Drafts", "")}, {})
    out, home = tmp_path / "out", tmp_path / "finish"
    (out / "filed").mkdir(parents=True)
    home.mkdir()
    (out / "filed" / "Invented Pleading.txt").write_bytes(DOC)
    filing = {"kind": "new", "name": "Invented Pleading.txt", "kept": "Invented Pleading.txt", "folder_name": "Other",
              "sha256": hashlib.sha256(DOC).hexdigest(), "bytes": len(DOC), "dry_file_id": "staged-1"}  # fmt: skip
    m = {"matter_id": "matter-invented-77", "filings": [filing]}
    got = finish_from.file_all(seat, home, out, m, lambda f: str(f["folder_name"]), first_folder="fo-9")
    assert isinstance(got, list) and seat.into == [("Invented Pleading.txt", "fo-9")]
    assert "matter_folders" not in seat.ops


def test_the_rule_in_one_place() -> None:
    """find: an empty name resolves nothing; copies with no files are told apart by the seat's order."""
    tree = [{"id": "a", "path": "/Pleadings"}, {"id": "b", "path": "/Pleadings"}]
    assert matter_folders.find(tree, [], "") == {}
    assert matter_folders.find(tree, [], "PLEADINGS")["folder_id"] == "a"
    got = matter_folders.find(tree, [{"folderId": "b", "created": "2026-01-01"}], "Pleadings")
    assert got == {"folder_id": "b", "path": "Pleadings", "why": "most_files"}
    assert result_check.CHECK_JSON  # the check's file, read by the stage tests above


def _when(monkeypatch: pytest.MonkeyPatch, at: float) -> None:
    monkeypatch.setattr(matter_folders.time, "time", lambda: at)


def test_folders_that_cannot_be_read_are_never_filed_into_by_name(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """An outage at filing time: nothing is filed (the seat would make a new top-level folder of the name), the
    filing waits, and past verify_wait WAIT_S it ends ``file_folders_unread``, nothing filed. FALSIFIER: return ""
    on an unread listing (the old target) and a second "Pleadings" is made at the top."""
    from document_deliverables.support.verify_wait import WAIT_S

    seat = FolderSeat({"fo-1": ("Pleadings", "")}, {})
    result = _result(tmp_path, {"Invented Pleading.txt": DOC})
    result["files"][0]["folder_name"] = "Pleadings/Set One"
    assert _stage(seat, home, result) == handover_staged.ENDING
    seat.unread = True
    _when(monkeypatch, 1000.0)
    assert _finish(seat, home) == matter_folders.WAIT
    _when(monkeypatch, 1000.0 + WAIT_S)
    assert _finish(seat, home) == matter_folders.WAIT
    _when(monkeypatch, 1001.0 + WAIT_S)
    assert _finish(seat, home) == matter_folders.UNREAD
    assert seat.into == [] and len(seat.tree) == 1


def test_a_listing_read_again_in_time_files_into_the_matters_folder(
    tmp_path: Path, home: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seat = FolderSeat({"fo-1": ("Pleadings", "")}, {})
    seat.unread = True
    _when(monkeypatch, 1000.0)
    assert _file_into(tmp_path, home, seat, "Pleadings") == matter_folders.WAIT  # unread at the check too: staged
    seat.unread = False
    assert _finish(seat, home) == "delivered" and seat.into == [("Invented Pleading.txt", "fo-1")]
    assert not (home / handover_staged.FINISH_HOME / matter_folders.UNREAD_AT).exists()


def test_folders_differing_only_in_case_are_one_folder_never_refused(tmp_path: Path, home: Path) -> None:
    """ "/Pleadings" and "/PLEADINGS": the lead's own spelling wins when it is one of them; else the one holding most
    of the matter's files; the choice recorded. FALSIFIER: tell paths apart raw in ``find`` and every filing here
    is refused for good."""
    tree = {"fo-1": ("Pleadings", ""), "fo-2": ("PLEADINGS", "")}
    files = {"f-1": ("A.txt", OLD, "fo-2"), "f-2": ("B.txt", OLD, "fo-2")}
    seat = FolderSeat(tree, files)
    assert _file_into(tmp_path, home, seat, "Pleadings") == "delivered"
    assert seat.into == [("Invented Pleading.txt", "fo-1")]
    chosen = json.loads((home / handover_staged.FINISH_HOME / matter_folders.CHOSEN).read_text())
    assert chosen["Pleadings"] == {"path": "Pleadings", "why": "exact"}
    assert matter_folders.find(
        [{"id": "fo-1", "path": "/Pleadings"}, {"id": "fo-2", "path": "/PLEADINGS"}],
        [{"folderId": "fo-2"}, {"folderId": "fo-2"}], "pleadings ")["folder_id"] == "fo-2"  # fmt: skip


def test_a_plain_name_found_only_nested_is_used_once_and_recorded() -> None:
    """Trailing punctuation and look-alike quotes fold; a nested folder of the name is used only when one path has
    it, and why says so. FALSIFIER: drop the trailing-punctuation trim in ``norm`` and "Client’s Letters." makes
    a new folder."""
    tree = [{"id": "a", "path": "/Matter/Client's Letters"}]
    assert matter_folders.find(tree, [], "Client\u2019s Letters.") == {
        "folder_id": "a", "path": "Matter/Client's Letters", "why": "nested"}  # fmt: skip
    two = tree + [{"id": "b", "path": "/Other/Client's Letters"}]
    assert "ambiguous" in matter_folders.find(two, [], "Client's Letters")
