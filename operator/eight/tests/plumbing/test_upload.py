"""One file saved: against the fake seat, which doubles whatever it is asked twice. Every value is invented."""

from __future__ import annotations

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from eight.plumbing import save, upload
from eight.plumbing.upload import NotSaved, Saved
from eight.tests.plumbing.fake_seat import AFTER, BEFORE, FOLDER, MATTER, FakeSeat, Killed, cut_at_first_period
from eight.tests.plumbing.fake_seat import killed_everywhere, sha

NAME, SMALL, LARGE = "Invented paper.docx", b"small paper", b"large paper " * 200
LOST = "connection_reset_error"


@pytest.fixture(autouse=True)
def clock(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Time that moves only when somebody waits, and a small read limit."""
    now = [1_000_000.0]
    monkeypatch.setattr(upload.time, "time", lambda: now[0])
    monkeypatch.setattr(upload.time, "sleep", lambda s: now.__setitem__(0, now[0] + s))
    monkeypatch.setattr(upload, "read_limit", lambda: 1000)
    return now


class Work:
    """One file of one request and the least a caller must do around it: its receipt, written before the save."""

    def __init__(self, home: Path, data: bytes = SMALL, revises: bytes | None = None, seat: FakeSeat | None = None):
        home.mkdir(parents=True, exist_ok=True)
        self.home, self.seat = home, seat or FakeSeat()
        self.data, self.path = data, home / NAME
        self.path.write_bytes(data)
        self.begun, self.receipt, self.making = home / "begun.json", home / "receipt", home / "making.json"
        self.revises = revises
        self.file_id = self.seat.add_file(NAME, revises) if revises is not None else ""
        self.codes: list[str] = []

    def new(self, folder: str = FOLDER) -> Saved:
        args: dict[str, Any] = {"matter_id": MATTER, "folder_id": folder, "name": NAME}
        return upload.save_new(self.seat, **args, path=str(self.path), begun=self.begun)

    def version(self) -> Saved:
        base = sha(self.revises or b"")
        return upload.save_version(
            self.seat, matter_id=MATTER, file_id=self.file_id, base_sha256=base, path=str(self.path)
        )

    def _save(self) -> str | None:
        if self.revises is not None:
            if self.receipt.exists():
                landed = upload.version_landed(self.seat, MATTER, self.file_id, sha(self.data))
                return self.file_id if landed else None
            self.receipt.write_text("sending")
            return self.version().file_id
        folder = upload.folder_for(self.seat, MATTER, "Finished", self.making)
        if self.receipt.exists() and not self.begun.exists():
            return upload.on_matter(self.seat, MATTER, folder, NAME, sha(self.data))
        self.receipt.write_text("sending")
        return self.new(folder).file_id

    def run(self) -> str | None:
        try:
            return self._save()
        except NotSaved as exc:
            self.codes.append(exc.code)
            if not exc.maybe:
                self.receipt.unlink(missing_ok=True)
            return None

    def ours(self) -> list[dict[str, Any]]:
        return [f for f in self.seat.files() if f["sha256"] == sha(self.data)]


@pytest.fixture
def work(tmp_path: Path) -> Callable[..., Work]:
    made: list[Work] = []

    def make(*args: Any, **more: Any) -> Work:
        made.append(Work(tmp_path / str(len(made)), *args, **more))
        return made[-1]

    return make


def code(run: Callable[[], Any]) -> tuple[str, bool]:
    with pytest.raises(NotSaved) as stopped:
        run()
    return stopped.value.code, stopped.value.maybe


def ops_of(seat: FakeSeat) -> list[str]:
    return [w["op"] for w in seat.writes()]


# -- a death at every call ---------------------------------------------------------------------------------------------


@pytest.mark.parametrize("wait", [0.0, 700.0])
@pytest.mark.parametrize(("data", "revises"), [(SMALL, None), (LARGE, None), (SMALL, b"was"), (LARGE, b"was")])
def test_no_death_and_no_lost_answer_ever_leaves_two(
    work: Callable[..., Work], clock: list[float], data: bytes, revises: bytes | None, wait: float
) -> None:
    def run(w: Work) -> None:
        w.run()
        clock[0] += wait

    def check(w: Work) -> None:
        assert len(w.ours()) <= 1
        assert len([f for f in w.seat.files() if f["name"] == NAME]) <= 1
        assert len(w.seat.matters[MATTER]["folders"]) <= 2

    cuts = killed_everywhere(lambda: work(data, revises), run, lambda w: w.seat, check, again=3)
    assert cuts > 12


@pytest.mark.parametrize("when", [BEFORE, AFTER])
@pytest.mark.parametrize("op", ["put_bytes", "read_sha", "end_upload"])
def test_a_large_file_cut_short_anywhere_is_finished_on_a_later_try(
    work: Callable[..., Work], clock: list[float], op: str, when: str
) -> None:
    w = work(LARGE)
    w.seat.fail(when, None, op)
    with pytest.raises(Killed):
        w.run()
    for _ in range(4):
        clock[0] += 700
        w.run()
    assert len(w.ours()) == 1 and w.run() and not w.seat.repeated()


# -- a new file --------------------------------------------------------------------------------------------------------


def test_a_new_file_is_sent_once_and_read_back(work: Callable[..., Work]) -> None:
    w = work()
    got = w.new()
    assert got == Saved(got.file_id, FOLDER, NAME, len(SMALL), sha(SMALL))
    assert ops_of(w.seat) == ["send_file"] and w.new() == got and ops_of(w.seat) == ["send_file"]


def test_a_lost_answer_says_maybe_and_the_first_file_is_found_never_a_second_made(work: Callable[..., Work]) -> None:
    w = work()
    w.seat.fail(AFTER, LOST, "send_file")
    assert w.new().sha256 == sha(SMALL)  # the lost answer is looked for at once
    assert upload.on_matter(w.seat, MATTER, FOLDER, NAME, sha(SMALL)) == w.ours()[0]["id"]


def test_a_second_send_would_make_a_second_file_so_a_send_not_seen_is_told_as_maybe(
    work: Callable[..., Work], monkeypatch: pytest.MonkeyPatch
) -> None:
    w = work()
    listing = w.seat._op_matter_listing
    monkeypatch.setattr(w.seat, "_op_matter_listing", lambda matter_id: {"ok": True, "files": []})
    assert code(w.new) == ("not_read_back", True)
    assert code(w.new) == ("not_read_back", True)
    assert w.seat.repeated()  # the seat itself keeps no key: what the caller's receipt is for
    monkeypatch.setattr(w.seat, "_op_matter_listing", listing)
    assert upload.on_matter(w.seat, MATTER, FOLDER, NAME, sha(SMALL)) in {f["id"] for f in w.ours()}


@pytest.mark.parametrize("error", ["spool_failed", "seat_unreachable:nothing_placed", "no_folder"])
def test_a_send_the_seat_never_took_is_not_a_maybe(work: Callable[..., Work], error: str) -> None:
    w = work()
    w.seat.fail(BEFORE, error, "send_file")
    assert code(w.new) == (error, False)


def test_a_failure_nobody_has_a_name_for_is_a_maybe(work: Callable[..., Work]) -> None:
    for w, run in ((w := work(), w.new), (w := work(SMALL, b"was"), w.version)):
        w.seat.fail(BEFORE, "some_new_error", "send_file")
        w.seat.fail(BEFORE, "some_new_error", "send_version")
        assert code(run) == ("not_read_back", True)


def test_a_file_the_clients_system_lists_late_or_renames_is_known_by_its_bytes(work: Callable[..., Work]) -> None:
    w = work()
    w.seat.late_files, w.seat.kept_name = 3, cut_at_first_period
    args: dict[str, Any] = {"matter_id": MATTER, "folder_id": FOLDER, "name": "01.02 paper.docx"}
    got = upload.save_new(w.seat, **args, path=str(w.path), begun=w.begun)
    assert got.sha256 == sha(SMALL) and [f["name"] for f in w.seat.files()] == ["01.docx"]
    assert upload.on_matter(w.seat, *args.values(), sha(SMALL), len(SMALL)) == got.file_id
    assert upload.save_new(w.seat, **args, path=str(w.path), begun=w.begun) == got and len(w.seat.files()) == 1


def test_nobody_could_look_is_never_not_there(work: Callable[..., Work]) -> None:
    w = work()
    w.seat.unreachable(1)
    assert code(w.new) == ("seat_unreachable", False) and not ops_of(w.seat)
    w.seat.fail(BEFORE, "seat_unreachable", "read_sha")
    w.seat.add_file(NAME, SMALL)
    assert code(lambda: upload.on_matter(w.seat, MATTER, FOLDER, NAME, sha(SMALL)))[0] == "seat_unreachable"


def test_the_same_name_with_other_bytes_is_not_ours(work: Callable[..., Work]) -> None:
    w = work()
    w.seat.add_file(NAME, b"the firm's own")
    assert upload.on_matter(w.seat, MATTER, FOLDER, NAME, sha(SMALL)) is None
    w.new()
    assert len(w.seat.files()) == 2


def test_no_folder_is_never_saved_by_name(work: Callable[..., Work]) -> None:
    w = work()
    assert code(lambda: w.new("")) == ("no_folder", False) and not w.seat.calls


# -- a large file ------------------------------------------------------------------------------------------------------


def test_a_large_file_goes_from_here_and_its_address_is_written_nowhere(work: Callable[..., Work]) -> None:
    w = work(LARGE)
    seen: list[str] = []
    put = w.seat._op_put_bytes
    w.seat._op_put_bytes = lambda url, path: (seen.append(w.begun.read_text() + "|" + url), put(url, path))[1]  # type: ignore[method-assign]
    got = w.new()
    record, url = seen[0].split("|")
    assert json.loads(record)["file_id"] == got.file_id and url not in record
    assert ops_of(w.seat) == ["begin_file", "put_bytes", "end_upload"] and not w.begun.exists()
    assert w.seat.writes()[-1]["error"] is None


def test_a_large_file_the_firm_wrote_on_since_is_left_alone(work: Callable[..., Work], clock: list[float]) -> None:
    w = work(LARGE)
    w.seat.fail(BEFORE, "upload_failed", "put_bytes")
    assert code(w.new) == ("upload_pending", True)
    next(iter(w.seat.matters[MATTER]["files"].values()))["data"] = b"the firm's own"
    clock[0] += 700
    assert code(w.new) == ("begun_file_changed", True) and w.seat.files()[0]["sha256"] == sha(b"the firm's own")


def test_a_large_file_is_sent_again_only_after_the_wait_and_twice_at_most(
    work: Callable[..., Work], clock: list[float]
) -> None:
    w = work(LARGE)
    w.seat.fail(BEFORE, "upload_failed", "put_bytes", times=9)
    assert code(w.new) == code(w.new) == ("upload_pending", True)
    clock[0] += 700
    assert code(w.new) == ("upload_pending", True)
    clock[0] += 700
    assert code(w.new) == ("upload_never_read", True)
    assert ops_of(w.seat).count("put_bytes") == 2 and ops_of(w.seat).count("begin_file") == 1


@pytest.mark.parametrize("listed", [False, True])
@pytest.mark.parametrize("when", [BEFORE, AFTER])
def test_a_begin_whose_answer_was_lost_is_never_asked_for_again(
    work: Callable[..., Work], clock: list[float], when: str, listed: bool
) -> None:
    w = work(LARGE)
    w.seat.list_begun = listed
    theirs = w.seat.add_file(NAME, None)  # one of the firm's that cannot be read just now
    w.seat.fail(when, LOST, "begin_file")
    assert code(w.new) == ("upload_pending", True)
    clock[0] += 700
    if when == AFTER and listed:
        assert w.new().file_id != theirs  # its own empty file, found and filled
    else:
        assert code(w.new) == code(w.new) == ("begin_not_seen", True)
    assert ops_of(w.seat).count("begin_file") == 1
    assert next(f for f in w.seat.files() if f["id"] == theirs)["sha256"] is None


def test_a_begun_file_whose_record_cannot_be_read_is_waited_for_and_not_for_ever(
    work: Callable[..., Work], clock: list[float]
) -> None:
    w = work(LARGE)
    w.seat.fail(BEFORE, "upload_failed", "put_bytes", times=9)
    assert code(w.new) == ("upload_pending", True)
    clock[0] += 5000
    fault = w.seat.fail(BEFORE, "no_payload", "file_meta", times=1)
    assert code(w.new) == ("upload_pending", True)
    clock[0] += 5000
    assert code(w.new) == ("upload_pending", True)  # read this time: the wait begins again from nothing
    fault.times = 9
    for wait, said in ((700, "upload_pending"), (700, "upload_pending"), (700, "upload_never_read")):
        clock[0] += wait
        assert code(w.new) == (said, True)
    assert w.seat.writes()[-1]["op"] == "end_upload" and len(w.seat.files()) == 1


def test_a_begun_file_the_firm_deleted_is_begun_once_more(work: Callable[..., Work], clock: list[float]) -> None:
    w = work(LARGE)
    w.seat.fail(BEFORE, "upload_failed", "put_bytes")
    assert code(w.new)[0] == "upload_pending"
    w.seat.matters[MATTER]["files"].clear()
    clock[0] += 700
    w.seat.fail(BEFORE, "no_payload", "file_meta")
    assert code(w.new) == ("upload_pending", True)  # its record not read is never "gone"
    assert w.new().sha256 == sha(LARGE) and len(w.seat.files()) == 1


def test_a_record_that_cannot_be_read_stops_the_save(work: Callable[..., Work]) -> None:
    w = work(LARGE)
    w.begun.write_text("{half")
    assert code(w.new) == ("record_unreadable", True) and not w.seat.writes()


# -- a new version -----------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("data", "asked"), [(SMALL, 1), (LARGE, 3)])
def test_a_version_that_shows_late_is_read_again_never_sent_again(
    work: Callable[..., Work], data: bytes, asked: int
) -> None:
    w = work(data, b"was")
    w.seat.late_versions = 3
    assert w.version() == Saved(w.file_id, FOLDER, NAME, len(data), sha(data)) == w.version()
    assert len(w.seat.writes()) == asked and w.seat.files()[0]["version"] == 2


def test_a_version_never_seen_is_a_maybe(work: Callable[..., Work]) -> None:
    w = work(SMALL, b"was")
    w.seat.late_versions = 99
    assert code(w.version) == ("not_read_back", True)
    w.seat.matters[MATTER]["files"][w.file_id]["late"] = 0
    assert upload.version_landed(w.seat, MATTER, w.file_id, sha(SMALL))


def test_a_large_versions_begin_not_answered_saved_nothing_and_is_asked_again(work: Callable[..., Work]) -> None:
    w = work(LARGE, b"was")
    w.seat.fail(AFTER, "no_payload", "begin_version")
    assert code(w.version) == ("no_payload", False) and save.waits("no_payload")
    assert w.version().sha256 == sha(LARGE) and w.seat.files()[0]["version"] == 2 and len(w.seat.files()) == 1


@pytest.mark.parametrize("data", [SMALL, LARGE])
def test_a_file_the_firm_changed_or_that_moved_is_not_written_over(work: Callable[..., Work], data: bytes) -> None:
    w = work(data, b"was")
    w.seat.matters[MATTER]["files"][w.file_id]["data"] = b"the firm's own"
    assert code(w.version) == ("delivered_file_changed", False)
    w = work(data, b"was")
    w.seat.fail(BEFORE, "version_refused", "send_version" if data == SMALL else "begin_version")
    assert code(w.version) == ("version_refused", False)
    w.path = w.path.rename(w.path.with_suffix(".pdf"))
    assert code(w.version) == ("delivered_file_gone", False)
    w.seat.matters[MATTER]["files"].clear()
    assert code(w.version) == ("delivered_file_gone", False)
    w.seat.fail(BEFORE, "no_payload", "file_meta")  # could not be looked at: never "gone"
    assert code(w.version) == ("spool_failed", False) and not w.seat.writes(landed=True)


def test_the_read_limit_is_the_connectors_own(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.undo()
    assert upload.read_limit() == 25 * 1024 * 1024
