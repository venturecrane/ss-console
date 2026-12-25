"""The replay of saved requests can fail, touches nothing it reads, and prints no name. Each request is held by the code
that held the real ones (``handover_from_worker.stage_result``). Every value is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from records_contract import first_copy

from workrunner_adapters import handover_from_worker
from workrunner_adapters.result_check import Checked

from eight import finish, save
from eight.plumbing import CASE_FILES, LISTING
from eight.plumbing.seat import MOST_BYTES
from eight.tests import replay_saved
from eight.tests.plumbing.fake_seat import FakeSeat
from eight.tests.test_strip import word

ONE, TWO, THREE = (f"01HZZZZZZZZZZZZZZZZZZZZZZ{n}" for n in range(3))
MATTER, PLACE, SAY = "matter-1", "Invented/Work", "Invented words."


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def tree(root: Path) -> dict[str, tuple[int, str]]:
    return {str(p): (p.stat().st_mtime_ns, "" if p.is_dir() else sha(p.read_bytes())) for p in [root, *root.rglob("*")]}


class Saved:
    """A workrunner folder of delivered requests."""

    def __init__(self, at: Path) -> None:
        self.root, self.made = at / "workrunner", at / "made"
        self.root.mkdir()
        self.made.mkdir()

    def new(self, name: str, data: bytes) -> dict[str, Any]:
        (self.made / name).write_bytes(data)
        return {"path": str(self.made / name), "name": name, "folder_name": PLACE}

    def version(self, row: str, fid: str, name: str, was: bytes, now: bytes) -> dict[str, Any]:
        """The hand-back of a new version of a file ``row`` had fetched."""
        kept = self.root / row / CASE_FILES / f"{fid} {name}"
        kept.parent.mkdir(parents=True, exist_ok=True)
        kept.write_bytes(was)
        first_copy.keep(self.root / row, fid, sha(was))
        return {**self.new(name, now), "file_id": fid, "base_sha256": sha(was)}

    def listed(self, row: str, *files: tuple[str, str, int]) -> None:
        """The matter's list as last laid out, names without their ending: (id, name, size)."""
        rows = [{"id": i, "name": Path(n).stem, "ext": Path(n).suffix, "size": size, "folderId": "d-1", "folder": PLACE,
                 "updated": "2026-01-01T00:00:00Z"} for i, n, size in files]  # fmt: skip
        (self.root / row / LISTING).parent.mkdir(parents=True, exist_ok=True)
        (self.root / row / LISTING).write_text(json.dumps(rows))

    def add(self, row: str, form: str, *files: dict[str, Any]) -> Path:
        home, seat = self.root / row, FakeSeat()
        seat.add_matter(MATTER, "1", "")
        seat.add_row(row, matter_id=MATTER)
        end = handover_from_worker.stage_result(
            seat, home, row, {"form": form, "message": SAY, "files": [*files]},
            check=lambda *_a, **_k: Checked(True, [], [*files]),
        )  # fmt: skip
        assert end == "staged_for_check"
        (home / "finish").mkdir()
        (home / "finish" / "finish-filed.json").write_text('{"0": {"file_id": "f-9"}}')
        (home / "delivered.json").write_text("{}")
        return home


@pytest.fixture
def saved(tmp_path: Path) -> Saved:
    return Saved(tmp_path)


def go(saved: Saved, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    capsys.readouterr()
    code, said = replay_saved.main([str(saved.root)]), capsys.readouterr()
    assert said.err == ""
    return code, said.out.splitlines()


def later_drafts(saved: Saved, row: str = ONE) -> None:
    """Two later drafts, staged as new beside the files they are drafts of."""
    saved.listed(row, ("f-1", "Plover Memo.docx", 10), ("f-2", "Heron Outline.docx", 10))
    saved.add(row, "new_document", saved.new("Plover Memo - Revision 2.docx", word("two")),
              saved.new("Heron Outline v3.docx", word("three")))  # fmt: skip


def test_later_drafts_staged_as_new_are_caught_and_nothing_is_saved(
    saved: Saved, capsys: pytest.CaptureFixture[str]
) -> None:
    later_drafts(saved)
    assert go(saved, capsys) == (0, [
        f"{ONE} not_ready_to_save:later_draft saves=0 new=0 versions=0 staged=2",
        "REPLAYED 1 match=1 differ=0 skipped=0",
    ])  # fmt: skip


def test_without_the_later_draft_rule_they_are_saved_and_that_is_a_difference(
    saved: Saved, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    later_drafts(saved)
    monkeypatch.setattr(finish.drafts, "revises", lambda _home, _name: None)
    assert go(saved, capsys) == (1, [
        f"{ONE} delivered saves=2 new=2 versions=0 staged=2 differs=later_draft",
        "REPLAYED 1 match=0 differ=1 skipped=0",
    ])  # fmt: skip


def test_ten_files_with_one_over_the_seats_limit_are_all_saved(
    saved: Saved, capsys: pytest.CaptureFixture[str]
) -> None:
    saved.listed(ONE, ("f-1", "Their list.txt", 3))
    big = b"x" * (MOST_BYTES + 1)
    saved.add(ONE, "new_document", *(saved.new(f"Part {n}.txt", big if n == 4 else b"%d" % n) for n in range(10)))
    assert go(saved, capsys) == (0, [
        f"{ONE} delivered saves=10 new=10 versions=0 staged=10", "REPLAYED 1 match=1 differ=0 skipped=0",
    ])  # fmt: skip


def mixed(saved: Saved) -> None:
    """Not a shape the replay was built from: one request with a new version and a new file; one with an answer alone."""
    saved.listed(ONE, ("f-1", "Heron.txt", 5))
    saved.add(ONE, "revision", saved.version(ONE, "f-1", "Heron.txt", b"their", b"theirs and ours"),
              saved.new("Plover.txt", b"beside it"))  # fmt: skip
    saved.add(TWO, "answer")


def test_a_version_of_a_file_whose_folder_has_no_saved_name(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    mixed(saved)
    at = saved.root / ONE / LISTING
    at.write_text(json.dumps([f | {"folder": ""} for f in json.loads(at.read_text())]))
    code, lines = go(saved, capsys)
    assert code == 0 and lines[0] == f"{ONE} delivered saves=2 new=1 versions=1 staged=2"


def test_a_version_beside_a_new_file_and_an_answer_touch_nothing_and_name_nothing(
    saved: Saved, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    mixed(saved)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    monkeypatch.setattr(replay_saved.tempfile, "tempdir", str(scratch))
    before = tree(saved.root)
    assert go(saved, capsys) == (0, [
        f"{ONE} delivered saves=2 new=1 versions=1 staged=2", f"{TWO} delivered saves=0 new=0 versions=0 staged=0",
        "REPLAYED 2 match=2 differ=0 skipped=0",
    ])  # fmt: skip
    assert tree(saved.root) == before and not list(scratch.iterdir())


@pytest.mark.parametrize(
    ("planted", "said"),
    [("a byte", "saves"), ("the folder", "saves"), ("a file left out", "saves"), ("a word of the reply", "reply")],
)
def test_a_planted_difference_exits_1(
    saved: Saved, planted: str, said: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    readied = finish.Route._readied

    def other(self: Any, row: Any) -> dict[str, Any]:
        plan = readied(self, row)
        if planted == "a word of the reply":
            return plan | {"message": "Other words."}
        if planted == "a file left out":
            return plan | {"files": plan["files"][:-1]}
        if planted == "a byte":
            Path(plan["files"][-1]["path"]).write_bytes(b"other")
            plan["files"][-1]["sha256"] = sha(b"other")
        return plan

    sends = save.ops.send_file
    if planted == "the folder":
        monkeypatch.setattr(save.ops, "send_file", lambda seat, **a: sends(seat, **{**a, "folder_name": "Else"}))
    monkeypatch.setattr(finish.Route, "_readied", other)
    mixed(saved)
    code, lines = go(saved, capsys)
    assert code == 1 and "differs=" in lines[0] and said in lines[0].partition("differs=")[2].split(",")
    assert " differ=0 " not in lines[-1] and not any(n in "".join(lines) for n in ("Heron", "Plover", "Else"))


def test_an_error_is_a_difference_and_its_words_are_not_printed(
    saved: Saved, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def breaks(*_a: Any) -> None:
        raise RuntimeError("Heron.txt")

    mixed(saved)
    monkeypatch.setattr(finish.Route, "_saved", breaks)
    code, lines = go(saved, capsys)
    assert code == 1 and " raised_RuntimeError saves=0 " in lines[0] and "Heron" not in "".join(lines)


@pytest.mark.parametrize("where", ["first_copy.keep", "Case.saves", "Case.__init__"])
def test_an_error_of_the_replay_itself_is_a_difference_by_its_type_alone(
    saved: Saved, where: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def breaks(*_a: Any) -> None:
        raise LookupError(f"/invented/{ONE}/Heron.txt")

    mixed(saved)
    monkeypatch.setattr(f"eight.tests.replay_saved.{where}", breaks)
    code, lines = go(saved, capsys)
    assert code == 1 and lines[0] == f"{ONE} raised_LookupError" and len(lines) == 3  # and the next one is still read
    assert "/invented" not in "".join(lines) and "Heron" not in "".join(lines)


def test_what_cannot_be_rebuilt_is_skipped_and_never_a_match(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    mixed(saved)
    next((saved.root / ONE / CASE_FILES).glob("f-1 *")).write_bytes(b"a newer copy")
    gone = saved.add(THREE, "new_document", saved.new("Wren.txt", b"wren"))
    next((gone / "staged" / "filed").iterdir()).unlink()
    (saved.root / TWO / "staged" / "record.json").write_text("{")
    assert go(saved, capsys) == (2, [
        f"{ONE} skipped:base_not_kept", f"{TWO} skipped:saved_files_unread", f"{THREE} skipped:filed_bytes",
        "REPLAYED 0 match=0 differ=0 skipped=3",
    ])  # fmt: skip
