"""The replay of requests the agents made. Each is a whole request run on the stand, so its folders are those the code
leaves today. Every value is invented."""

from __future__ import annotations

import json
import shutil
import socket
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.delivery import save
from document_deliverables.matter_file import files
from document_deliverables.plumbing import LISTING, STAGED
from document_deliverables.coordinator import thread
from document_deliverables.tests import replay_saved
from document_deliverables.tests.plumbing.fake_seat import MATTER, ROW, _block_name, sha
from document_deliverables.tests.stand import Stand, stand
from document_deliverables.tests.test_replay_saved import ONE, Saved, tree
from document_deliverables.tests.test_strip import word

__all__ = ["stand"]  # the fixture
FAR, MEMO, LIST = "matter-2", "01MEMO", "01LIST"
PAPER = b"%PDF- an invented paper"


def lists(stand: Stand) -> None:
    row = thread.still_ours(stand.seat, stand.row_home)
    assert not isinstance(row, str) and files.list_files(stand.seat, stand.row_home, row, lambda _line: None)


def new(stand: Stand, name: str = "Plover.docx", folder: str = "Work", **more: Any) -> dict[str, Any]:
    return {"path": stand.work(name, f"Words of {name}."), "folder_name": folder, **more}


def one_new(stand: Stand) -> None:
    stand.does["worker"] = lambda: stand.back("new_document", "Plover is there.", new(stand))


def version_beside_new(stand: Stand) -> None:
    """A new version, a file in a folder that is there, and one in two folders that are not."""
    fid = stand.seat.add_file("Heron.docx", word("Theirs."))

    def works() -> None:
        lists(stand)
        stand.fetch(fid)
        stand.back("revision", "Heron is changed.", {"path": stand.work(words="Ours too."), "file_id": fid},
                   new(stand), new(stand, "Wren.docx", "Drafts/Wren"))  # fmt: skip

    stand.does["worker"] = works


def papers(stand: Stand) -> None:
    """A records reply: no document made, two papers of the file attached, one of them cut to pages."""
    fids = [stand.seat.add_file(n, PAPER + n.encode()) for n in ("Heron.pdf", "Wren.pdf")]

    def works() -> None:
        lists(stand)
        for fid in fids:
            stand.fetch(fid)
        stand.back("answer", "Both are attached.", attach=[{"file_id": fids[0], "pages": "2-3"}, {"file_id": fids[1]}])

    stand.does["worker"] = works


def two_matters(stand: Stand) -> None:
    """Two tasks on two matters, a paper beside them, and a word on what was not made."""
    stand.seat.add_matter(FAR, "1002", "Invented Two")
    stand.seat.rows[ROW]["envelope"] = {}
    stand.seat.ask(ROW, LIST, FAR, "listing", asked="the list")
    stand.seat.ask(ROW, MEMO, MATTER)
    stand.judged(0, json.dumps({"built": [LIST]}))
    fid = stand.seat.add_file("Heron.pdf", PAPER)

    def works() -> None:
        stand.fetch(fid)
        stand.back("new_document", "Both.", new(stand, "Lark.docx", task=LIST), new(stand, task=MEMO), left="a brief",
                   attach=[{"file_id": fid, "task": MEMO}])  # fmt: skip

    stand.does["worker"] = works


def run_made(stand: Stand) -> None:
    """A ready-made run's document, handed back from the request's own folder; its judge adds a block to the record."""
    stand.judged(0, json.dumps({_block_name(): {"pages": 3}}))

    def works() -> None:
        (stand.row_home / "ready").mkdir()
        (stand.row_home / "ready" / "Lark.docx").write_bytes(word("As the run made it."))
        stand.back("new_document", "It is made.",
                   {"path": str(stand.row_home / "ready" / "Lark.docx"), "folder_name": "Work"})  # fmt: skip

    stand.does["worker"] = works


def changed_meanwhile(stand: Stand) -> None:
    """The client edits the file after it was fetched, so the first try saves nothing and the second goes over the edit."""
    fid = stand.seat.add_file("Heron.docx", word("Theirs."))
    stand.revises(fid=fid)
    stand.revises("fix refused", fid, "Edited, and ours.")
    stand.does["checker"] = lambda: stand.seat.matters[MATTER]["files"][fid].update(data=word("Edited."), version=2)


def act_waits(stand: Stand) -> None:
    """The Operator's note holds an act that waits, and code puts its line under the reply."""
    note = "Not done: this act waits. The act's line: [act 7K2M9P4Q] make the folder Drafts"
    stand.seat.rows[ROW]["envelope"] = {"seat_notes": [{"request_ref": "r", "text": note}]}
    one_new(stand)


def several_folders(stand: Stand) -> None:
    """One paper for a folder that is there and two that are not, listed once for each the reply names."""
    stand.does["worker"] = lambda: stand.back("new_document", "Plover is in Work, Drafts and Drafts/Old.",
                                              *(new(stand, folder=f) for f in ("Work", "Drafts", "Drafts/Old")))  # fmt: skip


def there_already(stand: Stand) -> None:
    """A document handed back that the matter holds already: found by its bytes, and never sent."""
    fid = stand.seat.add_file("Plover.docx", word("Words of Plover.docx."))

    def works() -> None:
        lists(stand)
        stand.back("new_document", "Plover is there.", new(stand))
        assert sha((stand.rec.work / "Plover.docx").read_bytes()) == stand.seat.files()[0]["sha256"], fid

    stand.does["worker"] = works


SHAPES: dict[Callable[[Stand], None], str] = {
    one_new: "saves=1 new=1 versions=0 staged=1",
    version_beside_new: "saves=3 new=2 versions=1 staged=3",
    papers: "saves=0 new=0 versions=0 staged=0",
    two_matters: "saves=2 new=2 versions=0 staged=2 run=as_recorded",
    run_made: "saves=1 new=1 versions=0 staged=1 run=as_recorded",
    changed_meanwhile: "saves=1 new=0 versions=1 staged=1",
    several_folders: "saves=3 new=3 versions=0 staged=3",
    act_waits: "saves=1 new=1 versions=0 staged=1",
    there_already: "saves=0 new=0 versions=0 staged=1",
}


@pytest.fixture(autouse=True)
def alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(replay_saved, "replay", _alone(replay_saved.replay))


def _alone(replays: Callable[[Path], Any]) -> Callable[[Path], Any]:
    """The replay, with no program to start and no network to reach."""

    def replay(saved: Path) -> Any:
        def no(*_a: Any, **_k: Any) -> Any:
            raise AssertionError("the replay reached out")

        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(subprocess, "Popen", no)
            patch.setattr(socket, "socket", no)
            return replays(saved)

    return replay


def made(stand: Stand, shape: Callable[[Stand], None] = one_new) -> Path:
    shape(stand)
    assert stand.go() == "filed" and len(stand.replies()) == 1
    return stand.row_home


def go(stand: Stand, capsys: pytest.CaptureFixture[str]) -> tuple[int, list[str]]:
    capsys.readouterr()
    code, said = replay_saved.main([str(stand.home / "workrunner")]), capsys.readouterr()
    assert said.err == "" and not any(n in said.out for n in ("Heron", "Plover", "Wren", "Lark", "Drafts", MATTER, FAR))
    return code, said.out.splitlines()


def edit(path: Path, change: Callable[[Any], Any]) -> None:
    held = json.loads(path.read_text())
    change(held)
    path.write_text(json.dumps(held))


@pytest.mark.parametrize("shape", SHAPES, ids=lambda s: s.__name__)
def test_a_request_the_agents_made_matches_and_nothing_it_reads_is_touched(
    stand: Stand, shape: Callable[[Stand], None], tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    made(stand, shape)
    scratch = tmp_path / "scratch"
    scratch.mkdir()
    stand.patch.setattr(replay_saved.tempfile, "tempdir", str(scratch))
    before = tree(stand.home)
    assert go(stand, capsys) == (0, [f"{ROW} delivered {SHAPES[shape]}", "REPLAYED 1 match=1 differ=0 skipped=0"])
    assert tree(stand.home) == before and not list(scratch.iterdir())


@pytest.mark.parametrize(
    ("shape", "at", "change", "said"),
    [
        (one_new, save.SENT, lambda r: r["files"][0].update(name="Other.docx"), "saves:name"),
        (one_new, save.SENT, lambda r: r["files"][0].update(sha256="0" * 64), "saves:bytes"),
        (one_new, save.SENT, lambda r: r["files"].clear(), "saves:count"),
        (one_new, save.SENT, lambda r: r.update(message="Other words."), "reply:words"),
        (one_new, save.SENT, lambda r: r.update(form="revision"), "record:form"),
        (one_new, save.PLAN, lambda p: p["files"][0].update(folder_name="Other"), "saves:folder"),
        (version_beside_new, save.SENT, lambda r: r["files"][0].pop("revises"), "saves:kind"),
        (version_beside_new, save.SENT, lambda r: r["files"].reverse(), "saves:kind"),
        (papers, save.SENT, lambda r: r["attach"][0].update(pages="2-4"), "reply:papers"),
        (papers, save.SENT, lambda r: r["attach"].pop(), "reply:papers"),
        (two_matters, save.SENT, lambda r: r.update(left="other"), "record:left"),
        (two_matters, save.SENT, lambda r: r["files"][0].update(task=MEMO), "record:files"),
    ],
)  # fmt: skip
def test_a_record_of_something_else_is_a_difference_and_says_of_what(
    stand: Stand, shape: Any, at: str, change: Any, said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    edit(made(stand, shape) / at, change)
    code, lines = go(stand, capsys)
    assert code == 1 and said in lines[0].partition(" differs=")[2].split(",")
    assert lines[1] == "REPLAYED 1 match=0 differ=1 skipped=0"


def test_a_folder_made_that_is_not_made_again_is_a_difference(stand: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    home = made(stand, version_beside_new)
    for receipt in (home / save.SAVES).glob("receipt-folder-*.json"):
        receipt.unlink()  # so both are taken to have been there
    assert go(stand, capsys)[0] == 0
    (home / save.SAVES / "receipt-folder-0.json").write_text(json.dumps({"name": "Elsewhere", "folder_id": "f"}))
    code, lines = go(stand, capsys)
    assert code == 1 and lines[0].endswith(" differs=saves:folders_made")


def broken(what: str) -> Callable[..., Any]:
    sends = save.ops.send_file

    def send(seat: Any, **a: Any) -> Any:
        if what == "matter":
            here = next(iter(seat.matters[MATTER]["folders"]), "")
            return sends(seat, **{**a, "matter_id": MATTER, "folder_id": here})
        if what == "folder":
            other = seat._id("folder")
            seat.matters[a["matter_id"]]["folders"][other] = {"name": "Else", "parent": ""}
            return sends(seat, **{**a, "folder_id": other})
        return [sends(seat, **a), sends(seat, **a)][0]

    return send


@pytest.mark.parametrize(("what", "said"), [("matter", "ending"), ("folder", "ending"), ("twice", "saves:count")])
def test_a_save_changed_in_the_code_is_a_difference(
    stand: Stand, what: str, said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    """The records are as they were; it is the finish that now sends to the wrong place, or twice."""
    made(stand, two_matters)
    stand.patch.setattr(save.ops, "send_file", broken(what))
    code, lines = go(stand, capsys)
    assert code == 1 and said in lines[0].partition(" differs=")[2].split(",")


def test_every_file_put_on_the_requests_own_matter_is_a_difference(
    stand: Stand, capsys: pytest.CaptureFixture[str]
) -> None:
    made(stand, two_matters)
    held = save.save_all

    def all_on_one(home: Path, seat: Any, plan: Any) -> Any:
        return held(home, seat, {**plan, "files": [{**f, "matter_id": MATTER} for f in plan["files"]]})

    stand.patch.setattr(save, "save_all", all_on_one)
    code, lines = go(stand, capsys)
    assert code == 1 and "differs=" in lines[0]


def test_a_request_saved_before_files_had_tasks_is_replayed(stand: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    """As the finish kept it until 2026-12-26: one matter for the plan, and no task on anything."""
    home = made(stand, version_beside_new)

    def older(plan: Any) -> None:
        plan["matter_id"] = MATTER
        for f in plan["files"]:
            del f["task"], f["matter_id"]

    edit(home / save.PLAN, older)
    edit(home / save.SENT, lambda r: [f.pop("task") for f in r["files"]])
    edit(stand.rec.dir / "state.json", lambda s: s.pop("tasks"))
    assert go(stand, capsys)[0] == 0


def test_documents_tidied_away_are_taken_from_the_copies_set_aside(
    stand: Stand, capsys: pytest.CaptureFixture[str]
) -> None:
    home = made(stand, version_beside_new)
    for path in stand.rec.work.glob("*.docx"):
        path.unlink()
    code, lines = go(stand, capsys)
    assert code == 0 and lines[0].endswith(" staged=3 from_staged=3")
    next((home / STAGED / "filed").glob("2 *")).unlink()
    assert go(stand, capsys)[1][0] == f"{ROW} skipped:filed_bytes"


@pytest.mark.parametrize(
    ("shape", "gone", "said"),
    [
        (one_new, lambda s: (s.rec.work / "result.json").unlink(), "hand_back_gone"),
        (one_new, lambda s: (s.row_home / save.SENT).unlink(), "not_delivered"),
        (one_new, lambda s: (s.row_home / "delivered.json").unlink(), "not_delivered"),
        (one_new, lambda s: (s.row_home / save.PLAN).write_text("{"), "saved_files_unread"),
        (one_new, lambda s: edit(s.rec.work / "result.json", lambda r: r["files"][0].update(path="/x/A.docx")),
         "document_outside"),
        (version_beside_new, lambda s: shutil.rmtree(s.row_home / "case-files/files"), "base_not_kept"),
        (papers, lambda s: next((s.row_home / "case-files/files").iterdir()).write_bytes(b"newer"), "paper_not_kept"),
        (there_already, lambda s: edit(s.row_home / save.SENT, lambda r: r["files"][0].update(file_id="else")),
         "bytes_not_saved"),
    ],
)  # fmt: skip
def test_what_is_not_kept_is_skipped_and_never_a_match(
    stand: Stand, shape: Any, gone: Any, said: str, capsys: pytest.CaptureFixture[str]
) -> None:
    made(stand, shape)
    gone(stand)
    assert go(stand, capsys) == (2, [f"{ROW} skipped:{said}", "REPLAYED 0 match=0 differ=0 skipped=1"])


def test_both_shapes_are_replayed_from_one_place(
    stand: Stand, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    made(stand)
    (tmp_path / "older").mkdir()
    older = Saved(tmp_path / "older")
    older.add(ONE, "new_document", older.new("Wren.txt", b"wren"))
    shutil.copytree(older.root / ONE, stand.home / "workrunner" / ONE)
    code, lines = go(stand, capsys)
    assert code == 0 and [line.partition(" ")[0] for line in lines[:-1]] == sorted([ONE, ROW])
    assert lines[-1] == "REPLAYED 2 match=2 differ=0 skipped=0"


def test_a_listing_is_never_taken_for_another_matters(stand: Stand, capsys: pytest.CaptureFixture[str]) -> None:
    """The far matter has a file of the same name as one listed on the near one."""
    two_matters(stand)
    stand.seat.add_file("Lark.docx", word("Another Lark."))
    works = stand.does["worker"]
    stand.does["worker"] = lambda: (lists(stand), works())[0]
    assert stand.go() == "filed" and (stand.row_home / LISTING).is_file()
    assert go(stand, capsys)[0] == 0


def test_the_help_says_what_is_not_shown(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit):
        replay_saved.main(["--help"])
    said = capsys.readouterr().out
    assert all(
        x in said for x in ("the agents' judgment", "a ready-made run", "a wrong matter", "who the reply goes to")
    )
