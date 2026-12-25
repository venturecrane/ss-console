"""The comparison of saved cases can fail, touches nothing it was not given, and never counts what it did not compare.
Each saved case is made by today's own finish. Every value is invented."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import handover_from_worker, row_tools

from eight import finish, finish_new, save
from eight.plumbing import CASE_FILES, LISTING, files
from eight.tests import compare_saved

ANSWER, NEW, REVISION = (f"01HZZZZZZZZZZZZZZZZZZZZZZ{n}" for n in range(3))
MATTER = "matter-1"
#: ``Draft.txt`` is listed with its ending in both places, as a few real ones are.
LISTED = [
    {"id": "f-1", "name": "Draft.txt", "ext": ".txt", "size": 11, "folderId": "d-1", "folder": "/Invented/Work"},
    {"id": "f-2", "name": "Photograph", "ext": ".jpg", "size": 9, "folderId": "", "folder": ""},
]
WORDS = b"their words"


def tree(home: Path) -> dict[str, tuple[int, str]]:
    return {str(p.relative_to(home)): (p.stat().st_mtime_ns, "" if p.is_dir() else hashlib.sha256(p.read_bytes()).hexdigest())
            for p in [home, *sorted(home.rglob("*"))]}  # fmt: skip


class Saved:
    """A folder of saved row homes, each laid and staged by today's tool, then marked as its finish leaves it."""

    def __init__(self, root: Path) -> None:
        self.home, self.scratch, self.work = root / "workrunner", root / "scratch", root / "work"
        self.home.mkdir()
        self.work.mkdir()

    def add(self, row: str, form: str, *made: dict[str, Any], listed: bool = True) -> Path:
        home = self.home / row

        def seat(op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "pull_files":
                for name in args["files"].values():
                    Path(args["dest"], name).write_bytes(WORDS)
                return {"ok": True, "sha256": {i: hashlib.sha256(WORDS).hexdigest() for i in args["files"]}}
            return {"ok": True, "row": {"id": row, "matter_id": MATTER}, "files": LISTED, "folders": []}

        home.mkdir()
        if listed:
            (home / LISTING).parent.mkdir()
            (home / LISTING).write_text(json.dumps(LISTED, indent=1))
            row_tools.fetch(seat, home, {"matter_id": MATTER}, ["f-1"])
        result = {
            "form": form,
            "message": "Invented words." if not made else "Draft.txt and Plover.txt.",
            "files": [*made],
        }
        end = handover_from_worker.stage_result(seat, home, row, result, check=finish.ready_to_save)
        assert end == "staged_for_check"
        (home / "finish").mkdir()
        (home / "finish" / "finish-filed.json").write_text('{"0": {"file_id": "f-9"}}')
        (home / "delivered.json").write_text("{}")
        return home

    def file(self, name: str) -> str:
        (self.work / name).write_text("their words and ours")
        return str(self.work / name)

    def answer(self) -> Path:
        return self.add(ANSWER, "answer", listed=False)

    def new(self) -> Path:
        return self.add(NEW, "new_document", {"path": self.file("Plover.txt"), "folder_name": "Invented/Work"})

    def revision(self) -> Path:
        return self.add(REVISION, "revision", {"path": self.file("Draft.txt"), "file_id": "f-1"})

    def go(self) -> int:
        return compare_saved.main(["--home", str(self.home), "--scratch", str(self.scratch)])


@pytest.fixture
def saved(tmp_path: Path) -> Saved:
    return Saved(tmp_path)


def test_every_kind_the_same_passes_and_nothing_saved_is_touched_or_said(
    saved: Saved, capsys: pytest.CaptureFixture[str]
) -> None:
    for make in (saved.answer, saved.new, saved.revision):
        make()
    before = tree(saved.home)
    capsys.readouterr()  # what today's own tools said as the cases were made
    assert saved.go() == 0
    said = capsys.readouterr()
    assert said.out.splitlines() == [
        "compared 3, differ 0, skipped 0 (not delivered 0, not comparable 0)",
        "answer: 1 compared", "new document: 1 compared", "revision: 1 compared",
        "listed names: 4, fetched files: 2, left out, named by an older listing: 0",
    ]  # fmt: skip
    assert said.err == "" and tree(saved.home) == before and not list(saved.scratch.iterdir())


def test_a_name_joined_to_its_ending_without_looking_is_a_difference(
    saved: Saved, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def joined(home: Path, fid: str) -> str:
        f = next(f for f in json.loads((home / LISTING).read_text()) if f["id"] == fid)
        return f"{fid} {f['name']}{f['ext']}"

    saved.revision()
    assert saved.go() == 2  # the one case alone is the same, and two kinds were not compared
    monkeypatch.setattr(files, "_shown", joined)
    capsys.readouterr()
    assert saved.go() == 1
    (line,) = [x for x in capsys.readouterr().out.splitlines() if x.startswith("differs")]
    assert line == f"differs {REVISION}: shown_name"


@pytest.mark.parametrize("chronology", [False, True])
def test_a_name_only_listed_is_compared_too_whatever_the_case(
    saved: Saved, monkeypatch: pytest.MonkeyPatch, chronology: bool
) -> None:
    real, record = files._shown, saved.new() / "staged" / "record.json"
    record.write_text(json.dumps(json.loads(record.read_text()) | ({"chronology": {}} if chronology else {})))
    monkeypatch.setattr(files, "_shown", lambda home, fid: real(home, fid) + ("x" if fid == "f-2" else ""))
    assert saved.go() == 1


def test_a_base_missing_on_the_standalone_side_is_a_difference(
    saved: Saved, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real = compare_saved.lay

    def loses(case: compare_saved.Case) -> None:
        real(case)
        next((case.b / CASE_FILES).glob("f-1 *")).unlink()

    saved.revision()
    monkeypatch.setattr(compare_saved, "lay", loses)
    assert saved.go() == 1
    assert f"differs {REVISION}: fetched, ending, saves, form, reply, named" in capsys.readouterr().out


def test_a_request_in_flight_is_skipped_and_never_touched(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    home = saved.new()
    (home / "delivered.json").unlink()
    before = tree(saved.home)
    assert saved.go() == 2 and tree(saved.home) == before
    assert "compared 0, differ 0, skipped 1 (not delivered 1, not comparable 0)" in capsys.readouterr().out


@pytest.mark.parametrize("planted", ["a byte", "a word of the reply", "the folder", "the base", "a send too many"])
def test_anything_the_new_code_would_save_or_say_otherwise_is_a_difference(
    saved: Saved, planted: str, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    real, sends = finish_new.Route._readied, save.ops.send_file

    def readied(self: Any, row: Any) -> dict[str, Any]:
        plan = real(self, row)
        (f,) = plan["files"]
        if planted == "a byte":
            Path(f["path"]).write_bytes(b"other bytes")
            f |= {"sha256": hashlib.sha256(b"other bytes").hexdigest()}
        return plan | {"message": "Other words."} if planted == "a word of the reply" else plan

    def twice(seat: Any, **args: str) -> Any:
        return sends(seat, **args) and sends(seat, **args)

    def elsewhere(seat: Any, **args: str) -> Any:
        return sends(seat, **{**args, "folder_name": "Else"})

    def unlooked(home: Path, seat: Any, matter: str, f: dict[str, Any], files: Any) -> dict[str, str]:
        seat.held[f["file_id"]] = Path(f["path"])
        return {"version": "1", "folder_id": "", "name": f["name"]}

    monkeypatch.setattr(finish_new.Route, "_readied", readied)
    if planted in ("the folder", "a send too many"):
        monkeypatch.setattr(save.ops, "send_file", twice if planted == "a send too many" else elsewhere)
    if planted == "the base":
        monkeypatch.setattr(save, "_unchanged", unlooked)
    row = (saved.revision() if planted == "the base" else saved.new()).name
    assert saved.go() == 1
    (line,) = [x for x in capsys.readouterr().out.splitlines() if x.startswith("differs")]
    said = {"a byte": "saves, named", "a word of the reply": "reply"}
    assert line == f"differs {row}: {said.get(planted, 'saves')}"


def test_a_case_with_no_check_written_is_not_counted(
    saved: Saved, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    saved.answer()  # its saved home holds the check.json of its own day, which must not pass for this one's
    assert (saved.home / ANSWER / "check.json").is_file()
    monkeypatch.setattr(handover_from_worker, "stage_result", lambda *_a, **_k: "stage_busy")
    assert saved.go() == 2
    said = capsys.readouterr().out
    assert "compared 0," in said and "not comparable: check_not_written 1" in said


def test_a_kind_with_no_case_is_never_a_pass(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    saved.answer()
    assert saved.go() == 2
    said = capsys.readouterr().out.splitlines()
    assert said[1:4] == ["answer: 1 compared", "new document: not compared", "revision: not compared"]


@pytest.mark.parametrize(("lose", "code"), [
    (LISTING, "matter_listing"),  # whether the matter holds it already cannot be asked
    ("staged/filed", "filed_bytes"),
    ("staged/dry-manifest.json", "saved_files_unread"),
])  # fmt: skip
def test_what_was_not_saved_is_said_and_never_made_up(
    saved: Saved, lose: str, code: str, capsys: pytest.CaptureFixture[str]
) -> None:
    gone = saved.new() / lose
    gone.rename(saved.work / "gone")
    assert saved.go() == 2 and f"not comparable: {code} 1" in capsys.readouterr().out


def test_a_case_both_sides_refuse_alike_is_not_counted(saved: Saved, capsys: pytest.CaptureFixture[str]) -> None:
    record = saved.answer() / "staged" / "record.json"
    record.write_text(json.dumps(json.loads(record.read_text()) | {"message": "Her number is 219-09-9999."}))
    assert saved.go() == 2 and "not comparable: refused_on_both_sides 1" in capsys.readouterr().out


def test_it_refuses_a_scratch_inside_the_home_around_it_or_not_empty(saved: Saved) -> None:
    saved.answer()
    before = tree(saved.home)
    saved.scratch.mkdir()
    (saved.scratch / "kept").touch()
    for scratch in (saved.home / "scratch", saved.home, saved.home.parent, saved.scratch):
        with pytest.raises(SystemExit) as stopped:
            compare_saved.main(["--home", str(saved.home), "--scratch", str(scratch)])
        assert stopped.value.code == 3
    assert tree(saved.home) == before and (saved.scratch / "kept").exists()
