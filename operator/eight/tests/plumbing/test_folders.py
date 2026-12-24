"""The folder a file goes into: found, or made once whatever is lost on the way. Every value is invented."""

from __future__ import annotations

from pathlib import Path

import pytest

from eight.plumbing import folders as folders_py
from eight.plumbing import upload
from eight.plumbing.upload import NotSaved
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, MATTER, FakeSeat
from eight.tests.plumbing.test_upload import LOST, code, ops_of
from eight.tests.plumbing.test_upload import clock as clock


def folders(seat: FakeSeat, *rows: tuple[str, str]) -> None:
    held = [{"id": i, "name": p.rpartition("/")[2], "parentId": "", "path": p} for i, p in rows]
    seat._op_matter_folders = lambda matter_id: {  # type: ignore[method-assign]
        **{"ok": True, "folders": held},
        "files": [{"folderId": "b", "created": "2026-01-02"}, {"folderId": "d", "created": "2026-01-01"}],
    }


def test_the_folder_is_found_by_its_name_or_path(tmp_path: Path) -> None:
    seat = FakeSeat()
    folders(
        seat, ("a", "/Work"), ("b", "/Work/Drafts"), ("c", "/Old/Papers"), ("d", "/Work/drafts."), ("e", "/It\u2019s")
    )

    def found(name: str) -> str:
        return upload.folder_for(seat, MATTER, name, tmp_path / "making.json")

    assert [found(n) for n in ("Work", " work ", "Work/Drafts", "Papers", "It's")] == ["a", "a", "b", "c", "e"]
    assert found("Work/drafts.") == "d" and not seat.writes()  # as it is written, before the fuller one


def test_a_name_two_places_share_is_never_guessed(tmp_path: Path) -> None:
    seat = FakeSeat()
    folders(seat, ("a", "/One/Drafts"), ("b", "/Two/Drafts"))
    with pytest.raises(NotSaved) as stopped:
        upload.folder_for(seat, MATTER, "Drafts", tmp_path / "making.json")
    assert (stopped.value.code, stopped.value.what) == ("folder_name_ambiguous", ("One/Drafts", "Two/Drafts"))


def test_missing_folders_are_made_once_under_the_one_there_is(tmp_path: Path) -> None:
    seat = FakeSeat()
    folders(seat, ("a", "/Work"))  # and the list stays as it was, as a slow one does
    got = {upload.folder_for(seat, MATTER, "Work/New/Newer", tmp_path / "making.json") for _ in range(3)}
    made = seat.writes()
    assert len(got) == 1 and [m["name"] for m in made] == ["New", "Newer"] and made[0]["parent_id"] == "a"


def test_folders_not_read_is_a_wait(tmp_path: Path) -> None:
    seat, making = FakeSeat(), tmp_path / "making.json"
    assert code(lambda: upload.folder_for(seat, MATTER, " / ", making)) == ("no_folder", False)
    seat.unreachable(1)
    assert code(lambda: upload.folder_for(seat, MATTER, "New", making)) == ("folders_unread", False)


@pytest.mark.parametrize(("when", "error"), [(BEFORE, LOST), (AFTER, LOST), (AFTER, "no_folder")])
def test_a_folder_whose_making_was_not_answered_is_never_made_again(
    tmp_path: Path, clock: list[float], when: str, error: str
) -> None:
    seat, making = FakeSeat(), tmp_path / "making.json"
    seat.late_folders = 2
    seat.fail(when, error, "make_folder")
    for wait, said in ((0, "folder_not_seen_yet"), (300, "folder_not_seen_yet"), (700, "folder_never_seen")):
        clock[0] += wait
        assert code(lambda: upload.folder_for(seat, MATTER, "New", making)) == (said, True)
    assert ops_of(seat) == ["make_folder"]
    if when == AFTER:  # seen at last, it is used
        assert upload.folder_for(seat, MATTER, "New", making) in seat.matters[MATTER]["folders"]


def test_a_folder_made_is_used_by_its_id_however_long_the_list_lags(
    tmp_path: Path, clock: list[float], monkeypatch: pytest.MonkeyPatch
) -> None:
    seat, making, order = FakeSeat(), tmp_path / "making.json", []  # type: tuple[FakeSeat, Path, list[str]]
    seat.late_folders = 99
    sync, call = folders_py.os.fsync, seat.call
    monkeypatch.setattr(folders_py.os, "fsync", lambda fd: (order.append("on disk"), sync(fd))[1])
    monkeypatch.setattr(seat, "call", lambda op, **a: (order.append(op), call(op, **a))[1])
    first = upload.folder_for(seat, MATTER, "New", making)
    assert order[:2] == ["matter_folders", "on disk"] and order.index("make_folder") > 1
    clock[0] += 100_000
    assert upload.folder_for(seat, MATTER, "New", making) == first and ops_of(seat) == ["make_folder"]
