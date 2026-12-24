"""The one ending: files saved once, one reply, whatever dies on the way. ``Case`` is one request ready to finish."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from eight.plumbing import Row, check, files, reply, save, since, thread, upload
from eight.tests.plumbing import fake_seat as fake
from eight.tests.plumbing.fake_seat import (
    AFTER,
    BEFORE,
    HALF,
    MATTER,
    ROW,
    FakeSeat,
    cut_at_first_period,
    killed_everywhere,
)
from jobs.proof import readback

LARGE = b"L" * 1500


@pytest.fixture(autouse=True)
def quick(monkeypatch: pytest.MonkeyPatch) -> None:
    """No waiting, and files past 1000 bytes go straight to the store."""
    monkeypatch.setattr(readback, "READBACK_PAUSE_SECONDS", 0.0)
    monkeypatch.setattr(upload, "read_limit", lambda: 1000)


class Case:
    """A request on a workspace of its own, its work done and handed back."""

    def __init__(self, root: Path) -> None:
        self.seat, self.home, self.work = FakeSeat(), root / "workrunner" / ROW, root / "work"
        for folder in (self.home, self.work, root / "inbox"):
            folder.mkdir(parents=True)
        (root / "inbox" / f"task-monitor-1-{ROW}.md").write_text("take")
        self.root, self.result, self.readings = root, self.work / "result.json", 0
        self.checks = 0
        self.settings: dict[str, Any] = {}
        self.reads().answers()

    def lay(self, step: str = "") -> None:
        """An agent's own ``thread``: the conversation laid out as it is now. ``step``: a Lead's."""
        row = thread.still_ours(self.seat, self.home)
        assert isinstance(row, Row) and since.lay(self.seat, self.home, row, lambda line: None, step)

    def reads(self) -> Case:
        """A Lead's step, which lays the conversation out."""
        self.readings += 1
        self.lay(f"lead {self.readings}")
        return self

    def checked(self, meanwhile: Any = lambda: None, words: str = "right", step: str = "") -> None:
        """The Checker's step, and what happens while it reads."""
        self.checks += 1

        def run() -> str:
            meanwhile()
            return words

        assert check.checked(self.home, self.result, step or f"check {self.checks}", run, "right".__eq__) == words

    def fetch(self, fid: str) -> None:
        assert files.fetch(self.seat, self.home, Row(ROW, "", "", "", MATTER), [fid], lambda line: None)

    def hand_back(self, form: str, message: str, *made: dict[str, Any], **more: Any) -> None:
        self.result.write_text(json.dumps({"form": form, "message": message, "files": list(made), **more}))
        self.checked()

    def answers(self) -> Case:
        self.hand_back("answer", "The answer is four.")
        return self

    def new(self, *made: tuple[str, bytes], folder: str = "Work/Sent") -> Case:
        given = []
        for name, data in made or [("Report.txt", b"the work")]:
            (self.work / name).write_bytes(data)
            given.append({"path": str(self.work / name), "name": name, "folder_name": folder})
        self.hand_back("new_document", "Saved: " + ", ".join(f["name"] for f in given), *given)
        return self

    def revises(self, *names: str, data: bytes = b"new words") -> Case:
        given = []
        for name in names or ("Draft.txt",):
            fid = self.seat.add_file(name, b"old words")
            self.fetch(fid)
            (self.work / name).write_bytes(data)
            given.append({"path": str(self.work / name), "file_id": fid})
        self.hand_back("revision", "Revised: " + ", ".join(names or ("Draft.txt",)), *given)
        return self

    def finish(self) -> str:
        return reply.finish(self.seat, self.home, self.result, settings=self.settings)

    def until_done(self, tries: int = 6) -> str:
        code = ""
        for _ in range(tries):
            if not (code := self.finish()).startswith("not_yet"):
                break
        return code

    def saves(self) -> int:
        return sum(w["op"] in SAVING for w in self.seat.writes(landed=True))


SAVING = ("send_file", "send_version", "begin_file", "begin_version", "put_bytes", "make_folder")


@pytest.fixture
def case(tmp_path: Path) -> Case:
    return Case(tmp_path / "ops")


def sound(c: Case) -> None:
    """What must hold after any death: one reply at most, every file it names there, and nothing saved after it."""
    assert not c.seat.repeated() and len(c.seat.replies) <= 1
    there = {(f["id"], f["sha256"]) for f in c.seat.files()}
    for record in c.seat.deliveries.values():
        assert all((f["file_id"], f["sha256"]) in there for f in record.get("files", []))
        ops = [w["op"] for w in c.seat.writes(landed=True)]
        assert not set(ops[ops.index("handover_deliver") :]) & set(SAVING)
    places = [(f["folder"], f["name"]) for f in c.seat.files()]
    assert len(places) == len(set(places))
    folders = [(f["name"], f["parent"]) for f in c.seat.matters[MATTER]["folders"].values()]
    assert len(folders) == len(set(folders))


def kills(root: Path, setup: Any, again: int = 5, end: Any = None) -> dict[str, set[str]]:
    """Every death at every call: what the last try after each ended with, by when the death struck."""
    count: Iterator[int] = iter(range(10**6))
    ends: dict[str, set[str]] = {}

    def check(c: Case) -> None:
        sound(c)
        ends.setdefault(c.seat.faults[0].when, set()).add((end or Case.finish)(c))
        sound(c)

    def make() -> Case:
        c = Case(root / str(next(count)))
        setup(c)
        return c

    cuts = killed_everywhere(make, end or Case.finish, lambda c: c.seat, check, again)
    assert cuts >= 12
    return ends


#: A death inside a send, before it took effect or with only an empty file made: from here it looks like one that did,
#: so it is waited for (and then goes to SMD), never sent again.
UNPROVEN = {"already_delivered", "not_yet:not_read_back", "not_yet:folder_not_seen_yet"}
SETUPS = {
    "answer": Case.answers,
    "new": Case.new,
    "several": lambda c: c.new(("One.txt", b"one"), ("Two.txt", b"two"), ("Three.txt", b"three")),
    "revision": Case.revises,
    "two revisions": lambda c: c.revises("A.txt", "B.txt"),
    "one already there": lambda c: (
        c.seat.add_file("Else.txt", b"two"),
        c.new(("One.txt", b"one"), ("Two.txt", b"two")),
    ),
}


def shortened(c: Case, *made: tuple[str, bytes]) -> Case:
    """The client's system keeps each new file under its name up to the first period."""
    c.new(*made).seat.kept_name = cut_at_first_period
    return c


SETUPS["names shortened"] = lambda c: shortened(c, ("09.22 One.txt", b"one"), ("10.22 Two.txt", b"two"))


@pytest.mark.parametrize("setup", SETUPS.values(), ids=SETUPS)
def test_a_death_at_any_call_never_doubles_and_what_landed_is_still_delivered(tmp_path: Path, setup: Any) -> None:
    ends = kills(tmp_path, setup)
    assert ends[AFTER] == {"already_delivered"} and ends[HALF] | ends[BEFORE] <= UNPROVEN


@pytest.mark.parametrize(
    "setup",
    [
        lambda c: c.new(("Big.txt", LARGE)),
        lambda c: c.revises(data=LARGE),
        lambda c: shortened(c, ("09.22 Big.txt", LARGE)),
    ],
)
def test_a_death_with_a_large_file_never_doubles(tmp_path: Path, setup: Any) -> None:
    """A large file may wait out its own ten minutes first; it never ends with SMD for having been cut short."""
    ends = set().union(*kills(tmp_path, setup).values())
    assert "already_delivered" in ends and not [e for e in ends if e.startswith(("for_smd", "refused"))], ends


def test_a_large_file_cut_short_is_completed_when_its_wait_is_over(case: Case, monkeypatch: pytest.MonkeyPatch) -> None:
    case.new(("Big.txt", LARGE)).seat.fail(BEFORE, "connection_reset_error", "put_bytes")
    assert case.finish().startswith("not_yet") and not case.seat.replies
    monkeypatch.setattr(upload, "AGAIN_AFTER_S", 0.0)
    assert case.until_done() == "delivered"
    sound(case)
    assert [f["name"] for f in case.seat.files()] == ["Big.txt"]


def test_quiet_endings_survive_every_death_and_send_nothing(tmp_path: Path) -> None:
    def quiet(c: Case) -> str:
        return reply.end_quietly(c.seat, c.home, "already_answered", answered_by="m-1")

    assert set().union(*kills(tmp_path, Case.answers, end=quiet).values()) == {"already_delivered"}


def during(case: Case, op: str, act: Any) -> None:
    """``act`` happens on the client's side right after the first ``op`` lands."""
    real, done = getattr(case.seat, f"_op_{op}"), []

    def then(**args: Any) -> dict[str, Any]:
        got = real(**args)
        if not done:
            done.append(act())
        return got

    setattr(case.seat, f"_op_{op}", then)


# -- the harness itself can fail ---------------------------------------------------------------------------------------


def blind(c: Case) -> None:
    """The matter's list shows no new file yet: only the receipt is left to say that one went."""
    c.new().seat._op_matter_listing = lambda matter_id: {"ok": True, "files": []}  # type: ignore[method-assign]


def test_the_receipt_alone_prevents_a_second_file(tmp_path: Path) -> None:
    ends = set().union(*kills(tmp_path, blind).values())
    assert ends == {"not_yet:not_read_back", "not_yet:folder_not_seen_yet"}


def test_the_harness_catches_a_save_whose_receipt_is_not_kept(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Planted: the receipt never reaches the disk, on a matter whose list does not show a new file yet."""
    real = save.keep
    monkeypatch.setattr(save, "keep", lambda p, held: None if p.name == "file-1.json" else real(p, held))
    with pytest.raises(AssertionError, match="Report.txt"):
        kills(tmp_path, blind)


def test_the_harness_catches_a_receipt_written_after_the_send(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def late(self: Any, op: str, **args: Any) -> dict[str, Any]:
        got = self.seat.call(op, **args)
        if op == "send_file":
            self.sending()
        return got

    monkeypatch.setattr(save._Door, "call", late)
    with pytest.raises(AssertionError, match="Report.txt"):
        kills(tmp_path, blind)


def test_the_check_catches_a_file_saved_after_the_reply(case: Case) -> None:
    case.new().finish()
    case.seat.call(
        "send_file", matter_id=MATTER, folder_id=fake.FOLDER, folder_name="", name="x", path=str(case.result)
    )
    with pytest.raises(AssertionError):
        sound(case)
