"""Each file saved once, on the plan's matter, whatever is lost on the way. Every value is invented."""

from __future__ import annotations

import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from records_contract import first_copy

from document_deliverables.delivery import save
from document_deliverables.plumbing import NOTHING_SENT
from document_deliverables.delivery.save import Stop
from document_deliverables.tests.plumbing.fake_seat import (
    AFTER,
    BEFORE,
    FOLDER,
    HALF,
    MATTER,
    Call,
    FakeSeat,
    Killed,
    sha,
)

LOST = "connection_reset_error"
SENDS = ("make_folder", "send_file", "send_version")


@pytest.fixture(autouse=True)
def slept(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    said: list[float] = []
    monkeypatch.setattr(save.time, "sleep", said.append)
    return said


def code(ask: Callable[[], Any]) -> str:
    with pytest.raises(Stop) as stopped:
        ask()
    return stopped.value.code


def sent(seat: FakeSeat) -> list[str]:
    return [c.op for c in seat.calls if c.op in SENDS]


class Home:
    """A plan of files, and the request's home it is saved from."""

    def __init__(self, root: Path) -> None:
        self.home, self.seat, self.files = root / "row", FakeSeat(), list[dict[str, Any]]()
        self.home.mkdir(parents=True)

    def new(self, name: str = "Work.docx", data: bytes = b"new words", folder: str = "Work") -> Home:
        return self._add(name, data, folder_name=folder, file_id="", base_sha256="")

    def version(self, was: bytes = b"their words", data: bytes = b"their words and ours", name: str = "B.docx") -> str:
        fid = self.seat.add_file(name, was)
        first_copy.keep(self.home, fid, sha(was))
        self._add(name, data, folder_name="", file_id=fid, base_sha256=sha(was))
        return fid

    def _add(self, name: str, data: bytes, **more: str) -> Home:
        path = self.home / f"{len(self.files)} {name}"
        path.write_bytes(data)
        self.files.append({"path": str(path), "name": name, "sha256": sha(data), "bytes": len(data), **more})
        return self

    def go(self) -> list[dict[str, Any]]:
        return save.save_all(self.home, self.seat, {"matter_id": MATTER, "files": self.files})


@pytest.fixture
def at(tmp_path: Path) -> Home:
    return Home(tmp_path)


def test_a_new_file_and_a_version_are_saved_once_however_often_it_is_asked(at: Home) -> None:
    fid = at.new().version()
    first = at.go()
    assert first == at.go() and sent(at.seat) == ["send_file", "send_version"]
    assert [(f["name"], f.get("revises")) for f in first] == [("Work.docx", None), ("B.docx", fid)]
    held = {f["id"]: f for f in at.seat.files()}
    assert [held[f["file_id"]]["sha256"] for f in first] == [f["sha256"] for f in first] and len(held) == 2


# -- the receipt -------------------------------------------------------------------------------------------------------


def test_every_send_has_its_receipt_on_the_disk_first(at: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    at.new(folder="Fresh").version()
    order, sync, call = list[str](), os.fsync, at.seat.call
    monkeypatch.setattr(os, "fsync", lambda fd: (order.append("disk"), sync(fd))[1])
    monkeypatch.setattr(at.seat, "call", lambda op, **a: (order.append(op), call(op, **a))[1])
    at.go()
    for op in SENDS:
        assert order[order.index(op) - 1] == "disk", op


@pytest.mark.parametrize("late", [0, 3])
@pytest.mark.parametrize("lost", [LOST, "timeout_expired", "a_refusal"])
def test_a_send_with_no_answer_is_looked_for_and_never_sent_again(at: Home, late: int, lost: str) -> None:
    at.new()
    at.seat.late_files = late
    at.seat.fail(AFTER, lost, "send_file")
    (saved,) = at.go()
    assert saved["file_id"] == at.seat.files()[0]["id"] and sent(at.seat) == ["send_file"]


@pytest.mark.parametrize(("when", "lost"), [(BEFORE, LOST), (HALF, LOST), (BEFORE, "timeout_expired")])
def test_a_send_that_left_nothing_to_find_is_looked_for_again_and_never_sent_again(
    at: Home, when: str, lost: str
) -> None:
    at.new()
    at.seat.fail(when, lost, "send_file")
    assert [code(at.go), code(at.go)] == [save.NOT_SHOWN] * 2 and sent(at.seat) == ["send_file"]


@pytest.mark.parametrize("op", SENDS)
@pytest.mark.parametrize("error", sorted(NOTHING_SENT))
def test_what_was_never_placed_is_simply_sent_the_next_time(at: Home, op: str, error: str) -> None:
    at.new(folder="Fresh") if op != "send_version" else at.version()
    at.seat.fail(BEFORE, error, op)
    assert code(at.go) == f"seat_error_{error}"
    assert at.go() and [w["op"] for w in at.seat.writes(landed=True)].count(op) == 1


@pytest.mark.parametrize("count", [2, 7])
def test_however_many_new_files_the_whole_list_of_the_matter_is_read_as_often_as_for_one(at: Home, count: int) -> None:
    """Reading it takes over a minute on a large matter: before the sends once, once for the folder, and per look."""
    for n in range(count):
        at.new(f"Paper {n}.pdf", b"words %d" % n, folder="Fresh")
    at.seat.late_files = 1
    saved = at.go()
    ops = [c.op for c in at.seat.calls]
    assert ops.count("send_file") == count == len({f["file_id"] for f in saved})
    assert ops.count("matter_listing") <= 3 and ops.count("matter_folders") == 2 and ops.count("make_folder") == 1


def test_one_of_several_lost_on_the_way_is_sent_the_next_time_and_the_others_are_not(at: Home) -> None:
    for n in range(3):
        at.new(f"Paper {n}.pdf", b"words %d" % n)
    at.seat.fail(BEFORE, "seat_unreachable:nothing_placed", "send_file")
    assert code(at.go).startswith("seat_error_")
    assert len({f["file_id"] for f in at.go()}) == 3 == len(at.seat.files())
    assert [w["op"] for w in at.seat.writes(landed=True)].count("send_file") == 3


def test_two_folders_whose_names_look_alike_each_get_their_own_file(at: Home) -> None:
    folders(at.seat, a=("Drafts", ""), b=("DRAFTS", ""))
    at.new("A.pdf", b"words a", folder="Drafts").new("B.pdf", b"words b", folder="DRAFTS").go()
    held = {f["name"]: f["folder"] for f in at.seat.files()}
    assert (held["A.pdf"], held["B.pdf"]) == ("a", "b")


@pytest.mark.parametrize("copy_first", [True, False])
def test_a_copy_of_the_new_version_asked_for_beside_it_is_a_file_of_its_own(at: Home, copy_first: bool) -> None:
    if copy_first:
        at.new("Final copy.docx", b"their words and ours")
    at.version()
    if not copy_first:
        at.new("Final copy.docx", b"their words and ours")
    saved = at.go()
    assert len({f["file_id"] for f in saved}) == 2 == len(at.seat.files()) and saved == at.go()


def test_the_same_bytes_twice_for_one_folder_are_one_file(at: Home) -> None:
    """However its folder is written, and when only the first of the two was known before a kill."""
    at.seat.late_files = 1
    one, two = at.new("A.pdf").new("B.pdf", folder=" work").go()
    assert one["file_id"] == two["file_id"] and sent(at.seat) == ["send_file"]
    save.receipt(at.home, "file-1").unlink()
    assert at.go() == [one, two] and sent(at.seat) == ["send_file"]


FOUR = {"a": ("One", ""), "b": ("Two", ""), "c": ("Three", ""), "d": ("Four", "a")}


@pytest.fixture
def four(at: Home) -> Home:
    """One paper planned for four folders of the matter."""
    folders(at.seat, **FOUR)
    for name in ("One", "Two", "Three", "One/Four"):
        at.new(folder=name)
    return at


def placed(at: Home, saved: list[dict[str, Any]]) -> list[str]:
    """The folder each file named as saved is in."""
    held = {f["id"]: f["folder"] for f in at.seat.files()}
    return [held[f["file_id"]] for f in saved]


def test_a_paper_planned_for_several_folders_is_saved_to_each(four: Home) -> None:
    four.seat.late_files = 1
    saved = four.go()
    assert placed(four, saved) == ["a", "b", "c", "d"] and len({f["file_id"] for f in saved}) == 4
    assert four.go() == saved and sent(four.seat) == ["send_file"] * 4


def losing(at: Home, folder: str, landed: bool) -> None:
    """The send to this folder gets no answer; ``landed``: it took effect all the same."""
    call = at.seat.call

    def lost(op: str, **args: Any) -> dict[str, Any]:
        if op != "send_file" or args["folder_id"] != folder:
            return call(op, **args)
        if landed:
            call(op, **args)
        else:
            at.seat.calls.append(Call(op, args))
        return {"ok": False, "error": LOST}

    at.seat.call = lost  # type: ignore[method-assign]


@pytest.mark.parametrize("folder", ["a", "b", "d"])
def test_a_lost_answer_on_one_of_several_sends_none_of_them_twice(four: Home, folder: str) -> None:
    losing(four, folder, landed=True)
    four.seat.late_files = 12  # not shown for a whole try, and found at the next
    assert code(four.go) == save.NOT_SHOWN
    assert placed(four, four.go()) == ["a", "b", "c", "d"] and sent(four.seat) == ["send_file"] * 4


def test_one_of_several_that_never_landed_is_not_proven_by_the_others(four: Home) -> None:
    losing(four, "b", landed=False)
    assert [code(four.go), code(four.go)] == [save.NOT_SHOWN] * 2
    assert sent(four.seat) == ["send_file"] * 4 and len(four.seat.files()) == 3


@pytest.mark.parametrize("cut", range(4))
def test_a_run_that_died_at_any_of_the_sends_is_taken_up_where_it_was(four: Home, cut: int) -> None:
    call, asks = four.seat.call, list[str]()

    def dies(op: str, **args: Any) -> dict[str, Any]:
        got = call(op, **args)
        asks.append(op)
        if op == "send_file" and asks.count(op) == cut + 1:
            raise Killed
        return got

    four.seat.call = dies  # type: ignore[method-assign]
    with pytest.raises(Killed):
        four.go()
    assert placed(four, four.go()) == ["a", "b", "c", "d"] and sent(four.seat) == ["send_file"] * 4


def told_one_id(at: Home, fid: str, *files: int) -> None:
    """The receipts as the release before kept them: no folder in any, and one id in all."""
    for n in files:
        save.receipt(at.home, f"file-{n}").parent.mkdir(parents=True, exist_ok=True)
        save.keep(save.receipt(at.home, f"file-{n}"), {"file_id": fid})


@pytest.mark.parametrize(("lies", "new"), [("a", "bcd"), ("c", "abd"), ("e", "bcd")])
def test_receipts_that_all_name_one_file_have_the_missing_ones_sent_once(four: Home, lies: str, new: str) -> None:
    """In the first folder, where it was sent; in another, where the client had it; or moved out of all four since."""
    folders(four.seat, **FOUR, e=("Elsewhere", ""))
    fid = four.seat.add_file("Work.docx", b"new words", folder=lies)
    told_one_id(four, fid, 0, 1, 2, 3)
    saved = four.go()
    assert sorted(set(placed(four, saved)) - {lies}) == list(new) and len({f["file_id"] for f in saved}) == 4
    assert four.go() == saved and sent(four.seat) == ["send_file"] * 3


def test_receipts_of_the_release_before_are_right_after_a_second_kill_too(four: Home) -> None:
    told_one_id(four, four.seat.add_file("Work.docx", b"new words", folder="a"), 0, 1, 2, 3)
    four.seat.fail(BEFORE, "seat_unreachable:nothing_placed", "send_file")
    assert code(four.go).startswith("seat_error_")
    four.seat.fail(AFTER, None, "send_file")
    with pytest.raises(Killed):
        four.go()
    assert placed(four, four.go()) == ["a", "b", "c", "d"] and not four.seat.repeated()


def test_one_receipt_of_the_release_before_is_still_the_file_wherever_it_is_now(at: Home) -> None:
    folders(at.seat, a=("Work", ""), b=("Elsewhere", ""))
    told_one_id(at.new(), fid := at.seat.add_file("Work.docx", b"new words", folder="b"), 0)
    assert at.go()[0]["file_id"] == fid and not sent(at.seat)


def test_a_file_moved_after_it_was_seen_is_neither_sent_again_nor_taken_for_another(at: Home) -> None:
    """Moved into the very folder a second one was sent to and never came: that one is still not shown."""
    folders(at.seat, a=("One", ""), b=("Two", ""))
    at.new(folder="One").new(folder="Two")
    losing(at, "b", landed=False)
    assert code(at.go) == save.NOT_SHOWN
    (first,) = at.seat.files()
    at.seat.matters[MATTER]["files"][first["id"]]["folder"] = "b"
    assert code(at.go) == save.NOT_SHOWN and sent(at.seat) == ["send_file"] * 2


def test_the_folder_it_was_sent_to_is_where_it_is_looked_for_whatever_it_is_called_now(at: Home) -> None:
    folders(at.seat, a=("Work", ""))
    at.new().seat.late_files = 99
    assert code(at.go) == save.NOT_SHOWN
    folders(at.seat, a=("Renamed", ""))
    at.seat.late_files, at.seat._unlisted = 0, {}
    assert placed(at, at.go()) == ["a"] and sent(at.seat) == ["send_file"]


def test_the_same_bytes_on_two_matters_are_a_file_on_each(at: Home) -> None:
    """Each in the folder of its name there, and one matter's never proves the other's."""
    at.seat.add_matter("matter-2", "2", "Another")
    at.new().new()
    at.files[1]["matter_id"] = "matter-2"
    one, two = at.go()
    assert [f["id"] for m in (MATTER, "matter-2") for f in at.seat.files(m)] == [one["file_id"], two["file_id"]]
    assert one["file_id"] != two["file_id"] and sent(at.seat) == ["send_file"] * 2


def test_a_file_already_in_the_folder_with_these_bytes_is_the_one_saved(at: Home) -> None:
    """Under any name, and whoever put it there. One of its name with other bytes is not it."""
    at.seat.add_file("Work.docx", b"old words")
    at.new()
    (saved,) = at.go()
    assert sent(at.seat) == ["send_file"]
    again = Home(at.home.parent / "again").new("Other.docx")
    again.seat = at.seat
    assert again.go()[0]["file_id"] == saved["file_id"] and sent(at.seat) == ["send_file"]


def test_the_clients_own_copy_in_one_of_two_folders_is_that_folders_alone(at: Home) -> None:
    folders(at.seat, a=("One", ""), b=("Two", ""), top=("Top", ""))
    theirs = at.seat.add_file("Their name.docx", b"new words", folder="b")
    saved = at.new(folder="One").new(folder="Two").new(folder="Fresh").go()
    assert saved[1]["file_id"] == theirs and placed(at, saved)[:2] == ["a", "b"]
    assert len(set(placed(at, saved))) == 3 and sent(at.seat).count("send_file") == 2


def test_a_copy_at_the_top_of_the_matter_is_no_proof(at: Home) -> None:
    listing = at.seat._op_matter_listing
    loose = at.seat.add_file("Work.docx", b"new words")

    def rows(matter_id: str, within: float = 0) -> dict[str, Any]:
        got = listing(matter_id)
        return got | {
            "files": [r | ({"folderId": None, "folder": ""} if r["id"] == loose else {}) for r in got["files"]]
        }

    at.seat._op_matter_listing = rows  # type: ignore[method-assign]
    assert at.new().go()[0]["file_id"] != loose and sent(at.seat) == ["send_file"]


def test_a_look_that_failed_is_asked_again_and_a_receipt_nobody_can_read_stops_it(at: Home) -> None:
    at.new()
    at.seat.fail(BEFORE, "seat_unreachable", "matter_listing")
    assert code(at.go) == "seat_error_seat_unreachable" and not sent(at.seat)
    at.seat.fail(BEFORE, "a_refusal", "matter_listing")
    assert code(at.go) == "save_refused_a_refusal"
    save.receipt(at.home, "file-0").parent.mkdir(exist_ok=True)
    save.receipt(at.home, "file-0").write_text("{half")
    assert code(at.go) == "record_unreadable" and not sent(at.seat)


# -- the client's own file ---------------------------------------------------------------------------------------------


def test_a_file_the_client_changed_is_never_written_over(at: Home) -> None:
    other, fid = at.version(name="A.docx"), at.version()
    at.seat.matters[MATTER]["files"][fid] |= {"data": b"newer words", "version": 2}
    with pytest.raises(Stop) as stopped:
        at.go()
    assert (stopped.value.code, stopped.value.say) == ("client_changed_the_file", save.FETCH_AGAIN)
    assert not sent(at.seat) and not save.began(at.home)  # not the other one either: no set is left half revised
    assert first_copy.marked(at.home, fid) and first_copy.marked(at.home, other)


def test_a_change_between_the_look_and_the_send_is_refused_and_found_the_next_time(at: Home) -> None:
    fid = at.version()
    call, f = at.seat.call, at.seat.matters[MATTER]["files"][fid]

    def edited(op: str, **args: Any) -> dict[str, Any]:
        if op == "send_version":
            f.update(data=b"newer words", version=2)
        return call(op, **args)

    at.seat.call = edited  # type: ignore[method-assign]
    assert code(at.go) == "seat_error_version_refused" and not save.began(at.home)
    assert code(at.go) == "client_changed_the_file" and f["data"] == b"newer words"


def test_a_change_found_once_part_is_saved_is_smds(at: Home) -> None:
    fid = at.new().version()
    at.seat.fail(BEFORE, "seat_unreachable:nothing_placed", "send_version")
    assert code(at.go).startswith("seat_error_")
    at.seat.matters[MATTER]["files"][fid] |= {"data": b"newer words", "version": 2}
    with pytest.raises(Stop) as stopped:
        at.go()
    assert (stopped.value.code, stopped.value.say) == ("client_changed_a_file_after_part_was_saved", "")
    assert not first_copy.marked(at.home, fid)


def test_a_version_the_reads_are_slow_to_show_is_waited_for_and_never_sent_again(at: Home, slept: list[float]) -> None:
    at.version()
    at.seat.late_versions = 5
    assert at.go()[0]["sha256"] == sha(b"their words and ours") and sent(at.seat) == ["send_version"]
    assert [s for s in slept if s] == [save.READBACK_PAUSE_SECONDS] * 5


def test_a_version_not_shown_for_longer_than_that_is_found_later_and_still_never_sent_again(at: Home) -> None:
    fid = at.version()
    at.seat.late_versions = 12
    assert code(at.go) == save.NOT_SHOWN and at.go()[0]["file_id"] == fid  # shown at last, it is the one saved
    assert sent(at.seat) == ["send_version"]


def _after(at: Home, seconds: float) -> None:
    """That long since the last send."""
    (path,) = (at.home / save.SAVES).glob("receipt-*.json")
    then = path.stat().st_mtime - seconds
    os.utime(path, (then, then))


@pytest.mark.parametrize("lost", [LOST, "timeout_expired", "seat_error:seat_call_returned_no_payload"])
def test_a_version_that_never_landed_is_sent_again_once_it_could_no_longer_land(at: Home, lost: str) -> None:
    fid = at.version()
    at.seat.fail(BEFORE, lost, "send_version")
    assert code(at.go) == save.NOT_SHOWN
    _after(at, save.LANDS_BY - 60)
    assert code(at.go) == save.NOT_SHOWN and sent(at.seat) == ["send_version"]  # it may land yet
    _after(at, 120)
    assert at.go()[0]["file_id"] == fid and sent(at.seat) == ["send_version"] * 2
    assert at.go()[0]["sha256"] == sha(b"their words and ours") and sent(at.seat) == ["send_version"] * 2


def test_a_second_send_that_breaks_too_waits_as_long_again(at: Home) -> None:
    at.version()
    at.seat.fail(BEFORE, LOST, "send_version", times=2)
    assert code(at.go) == save.NOT_SHOWN
    _after(at, save.LANDS_BY + 1)
    assert [code(at.go), code(at.go)] == [save.NOT_SHOWN] * 2 and sent(at.seat) == ["send_version"] * 2


@pytest.mark.parametrize("error", ["version_refused", *sorted(NOTHING_SENT)])
def test_a_second_send_that_is_refused_keeps_the_first_ones_receipt(at: Home, error: str) -> None:
    at.version()
    at.seat.fail(BEFORE, LOST, "send_version")
    assert code(at.go) == save.NOT_SHOWN
    _after(at, save.LANDS_BY + 1)
    at.seat.fail(BEFORE, error, "send_version")
    assert code(at.go) == save.NOT_SHOWN and save.began(at.home)


def test_a_file_the_client_changed_after_a_lost_send_is_never_written_over(at: Home) -> None:
    fid = at.version()
    at.seat.fail(BEFORE, LOST, "send_version")
    assert code(at.go) == save.NOT_SHOWN
    at.seat.matters[MATTER]["files"][fid] |= {"data": b"their newer words", "version": 2}
    _after(at, save.LANDS_BY + 1)
    assert code(at.go) == save.NOT_SHOWN and sent(at.seat) == ["send_version"]


def test_our_version_the_client_undid_is_never_put_back(at: Home) -> None:
    fid = at.version()
    at.go()
    at.seat.matters[MATTER]["files"][fid] |= {"data": b"their words", "version": 3}  # their own bytes, a newer version
    _after(at, save.LANDS_BY + 1)
    assert at.go()[0]["file_id"] == fid and sent(at.seat) == ["send_version"]  # proven once, so no longer asked of
    assert at.seat.matters[MATTER]["files"][fid]["data"] == b"their words"


def test_a_send_cut_off_with_this_program_or_before_this_rule_names_no_version_and_is_not_made_again(at: Home) -> None:
    fid = at.version()
    at.seat.fail(BEFORE, LOST, "send_version")
    assert code(at.go) == save.NOT_SHOWN
    save.keep(save.receipt(at.home, "file-0"), {"file_id": fid})
    _after(at, save.LANDS_BY * 9)
    assert code(at.go) == save.NOT_SHOWN and sent(at.seat) == ["send_version"]


def test_the_wait_is_counted_from_the_end_of_a_send_however_long_it_took(
    at: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    at.version()
    call = at.seat.call

    def slow(op: str, **args: Any) -> Any:
        got = call(op, **args)
        if op == "send_version":
            _after(at, save.LANDS_BY + 60)
        return got

    monkeypatch.setattr(at.seat, "call", slow)
    at.seat.fail(BEFORE, "timeout_expired", "send_version")
    assert [code(at.go), code(at.go)] == [save.NOT_SHOWN] * 2 and sent(at.seat) == ["send_version"]


def test_a_version_seen_once_is_never_sent_again_even_over_the_very_version_it_replaced(at: Home) -> None:
    fid = at.version()
    at.seat.fail(AFTER, LOST, "send_version")
    at.go()
    at.seat.matters[MATTER]["files"][fid] |= {"data": b"their words", "version": 1}  # the client put it back
    _after(at, save.LANDS_BY + 1)
    assert at.go()[0]["file_id"] == fid and sent(at.seat) == ["send_version"]
    assert at.seat.matters[MATTER]["files"][fid]["data"] == b"their words"


def test_a_new_file_with_no_answer_is_never_sent_again_however_long_ago(at: Home) -> None:
    at.new()
    at.seat.fail(BEFORE, LOST, "send_file")
    assert code(at.go) == save.NOT_SHOWN
    for path in (at.home / save.SAVES).glob("receipt-*.json"):
        os.utime(path, (1.0, 1.0))
    assert code(at.go) == save.NOT_SHOWN and sent(at.seat).count("send_file") == 1


def test_a_file_that_is_gone_is_smds(at: Home) -> None:
    del at.seat.matters[MATTER]["files"][at.version()]
    assert code(at.go) == "delivered_file_gone" and not sent(at.seat)


# -- the folder --------------------------------------------------------------------------------------------------------


def folders(seat: FakeSeat, **held: tuple[str, str]) -> None:
    seat.matters[MATTER]["folders"] = {i: {"name": name, "parent": parent} for i, (name, parent) in held.items()}


def test_the_folder_is_found_by_its_name_or_path(at: Home) -> None:
    folders(at.seat, a=("Work", ""), b=("Drafts", "a"), c=("Papers", "e"), d=("drafts.", "a"), e=("It\u2019s", ""))
    at.seat.add_file("x.txt", b"x", folder="b")

    def found(name: str) -> str:
        return save.folder_for(at.home, at.seat, MATTER, name)

    assert [found(n) for n in ("Work", " work ", "Work/Drafts", "Papers", "It's")] == ["a", "a", "b", "c", "e"]
    assert found("Work/drafts.") == "d" and not sent(at.seat)  # as it is written, before the fuller one


def test_a_name_two_places_share_goes_back_to_be_named_whole_before_anything_is_saved(at: Home) -> None:
    folders(at.seat, a=("One", ""), b=("Two", ""), c=("Drafts", "a"), d=("Drafts", "b"))
    at.new(folder="One").new(folder="Drafts")
    with pytest.raises(Stop) as stopped:
        at.go()
    assert "One/Drafts, Two/Drafts" in stopped.value.say and not sent(at.seat)


def test_missing_folders_are_made_once_each_under_the_one_there_is(at: Home) -> None:
    at.seat.late_folders = 99
    got = {save.folder_for(at.home, at.seat, MATTER, "Work/New/Newer") for _ in range(3)}
    made = at.seat.writes()
    assert len(got) == 1 and [(m["name"], m["parent_id"]) for m in made][0] == ("New", FOLDER) and len(made) == 2


@pytest.mark.parametrize(("when", "said"), [(AFTER, ""), (BEFORE, "seat_error_folder_not_seen")])
def test_a_folder_whose_making_was_not_answered_is_never_made_again(at: Home, when: str, said: str) -> None:
    at.new(folder="New")
    at.seat.late_folders = 2
    at.seat.fail(when, LOST, "make_folder")
    if said:
        assert [code(at.go), code(at.go)] == [said] * 2
    else:
        assert at.go()
    assert sent(at.seat).count("make_folder") == 1
