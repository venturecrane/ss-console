"""Each call as a plain function, and an answer of the wrong shape never taken for a good one; then the real seat's reads
through them, so what it answers is held to those same shapes. No network: every value is invented."""

from __future__ import annotations

import base64
import hashlib
import inspect
import json
import shlex
import subprocess
from pathlib import Path
from typing import Any

import httpx
import pytest
from jobs import case_turn

from eight.plumbing import CUT_OFF, NOTHING_SENT, OPS, SENDS, UNREACHABLE, ops
from eight.plumbing import reads
from eight.plumbing import seat as real
from eight.tests.plumbing.fake_seat import FOLDER, MATTER, ROW, FakeSeat
from eight.tests.plumbing.test_seat import APP, REPO, Wire, done, play, today
from eight.tests.plumbing.test_seat import seat as seat, wire as wire

GIVEN: dict[str, Any] = {"files": {}, "names": ["a"], "pages": [1], "record": {"owed_id": ROW}, "write": {"id": "w"}}


class Says:
    """A seat that gives one answer, and keeps what it was asked."""

    def __init__(self, answer: Any) -> None:
        self.answer, self.asked = answer, []  # type: tuple[Any, list[tuple[str, dict[str, Any]]]]

    def call(self, op: str, **args: Any) -> Any:
        self.asked.append((op, args))
        return self.answer


def needed(op: str) -> dict[str, Any]:
    return {n: GIVEN.get(n, "x") for n in OPS[op].args.split() if not n.endswith("?")}


@pytest.mark.parametrize("op", OPS)
def test_each_call_has_its_function_and_sends_what_the_contract_names(op: str) -> None:
    takes = inspect.signature(getattr(ops, op)).parameters
    assert [n + "?" * (p.default is not p.empty) for n, p in takes.items()][1:] == OPS[op].args.split()
    seat = Says({"ok": False, "error": "a_refusal"})
    assert getattr(ops, op)(seat, **needed(op)) == {"ok": False, "error": "a_refusal"}
    default = {"about": "wording"} if op == "handover_prefer" else {}  # the one default with a word of its own
    assert seat.asked == [(op, needed(op) | default)]  # any other optional one left alone is not sent


@pytest.mark.parametrize("op", sorted(ops.SHAPES))
def test_a_good_answer_with_a_part_missing_or_wrong_is_no_answer(op: str) -> None:
    whole = {"ok": True, **{k: kind() for k, kind in ops.SHAPES[op].items()}}
    assert getattr(ops, op)(Says(whole), **needed(op)) == whole
    for key in ops.SHAPES[op]:
        for bad in ({k: v for k, v in whole.items() if k != key}, {**whole, key: None}):
            got = getattr(ops, op)(Says(bad), **needed(op))
            assert got == {"ok": False, "error": "no_payload", "malformed": [key]}
            assert ops.lost(got)  # so a write is looked for, never sent again


@pytest.mark.parametrize("answer", [None, [], {}, {"ok": 1}, {"ok": False}, {"ok": False, "error": ""}])
def test_what_is_no_answer_at_all_is_said_as_none(answer: Any) -> None:
    got = ops.end_upload(Says(answer), write={}, error=None)
    assert (got["ok"], got["error"]) == (False, "no_payload")


def test_a_reclaim_must_say_when() -> None:
    assert ops.handover_answered(Says({"ok": True, "claimed_at": "t"}), owed_id=ROW, reclaim=True)["ok"]
    assert not ops.handover_answered(Says({"ok": True, "answered": False}), owed_id=ROW, reclaim=True)["ok"]


def test_lost_is_only_what_may_have_happened() -> None:
    def lost(code: str) -> bool:
        return ops.lost({"ok": False, "error": code})

    assert all(lost(c) and lost(f"{c}:why") for c in UNREACHABLE) and all(map(lost, CUT_OFF))
    assert not any(map(lost, NOTHING_SENT | {"version_refused", "no_folder"})) and not ops.lost({"ok": True})


def test_the_fake_seats_answers_have_the_shapes(tmp_path: Path) -> None:
    seat, path = FakeSeat(), tmp_path / "a.docx"
    path.write_bytes(b"invented")
    fid = seat.add_file("b.docx", b"other")
    asked: dict[str, dict[str, Any]] = {
        "handover_row": {"owed_id": ROW},
        "handover_mail": {"owed_id": ROW},
        "matter_listing": {"matter_id": MATTER},
        "matter_folders": {"matter_id": MATTER},
        "file_meta": {"matter_id": MATTER, "file_id": fid},
        "read_sha": {"matter_id": MATTER, "file_id": fid},
        "library": {"kind": "", "dest": str(tmp_path)},
        "working_notes": {"names": ["all"]},
        "make_folder": {"matter_id": MATTER, "name": "New"},
        "send_file": {"matter_id": MATTER, "folder_id": FOLDER, "folder_name": "", "name": "a.docx", "path": str(path)},
    }
    assert {op: getattr(ops, op)(seat, **args).get("malformed") for op, args in asked.items()} == dict.fromkeys(asked)
    assert "send_file" in SENDS and len(seat.calls) == len(asked)


# -- the real seat's reads ---------------------------------------------------------------------------------------------


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


RUN = subprocess.run


@pytest.fixture
def here(wire: Wire, monkeypatch: pytest.MonkeyPatch) -> list[list[str]]:
    """Root's programs run here instead: each command line's program and words, as the seat would run them."""
    ran: list[list[str]] = []

    def run(argv: list[str], **_kw: Any) -> subprocess.CompletedProcess[bytes]:
        words = shlex.split(argv[-1])
        if "-I" not in words:  # the one shell line, which says what is at a path
            return RUN(words[words.index("sh") :], capture_output=True, check=False)
        code, *args = words[words.index("-I") + 2 :]
        ran.append(args)
        got = play(code, *args)
        return done(got) if got is not None else done(code=1, err=real.CRASHED)

    monkeypatch.setattr(subprocess, "run", run)
    return ran


def test_the_library_is_read_raw_and_laid_by_its_bytes(
    here: list[list[str]], seat: real.RealSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reads, "CONFIG", str(tmp_path))
    dest, root = tmp_path / "out", tmp_path / "specs" / "library"
    dest.mkdir()
    assert ops.library(seat, kind="a_kind", dest=str(dest)) == {"ok": True, "files": [], "kinds": [], "attorneys": []}
    (root / "files").mkdir(parents=True)
    assert ops.library(seat, kind="", dest=str(dest))["error"] == "library_unreadable"  # a library, and no ledger

    def entry(data: bytes, contract: str, at: str, attorney: str | None, kind: str = "a_kind") -> dict[str, Any]:
        (root / "files" / f"{sha(data)}.docx").write_bytes(data)
        return {"kind": kind, "contract": contract, "attorney": attorney, "set_type": None, "file_id": at,
                "sha256": sha(data), "accepted_at": at, "version": "1"}  # fmt: skip

    rows = [entry(b"late", "example", "2", "avery  Quill"), entry(b"early", "marked", "1", None)]
    rows += [entry(b"form", "court_form", "0", None), entry(b"other", "example", "3", None, "another")]
    (root / "accepted.json").write_text(json.dumps({"entries": rows}))
    got = ops.library(seat, kind="a_kind", dest=str(dest))
    assert [(f["role"], f["attorney"], f["accepted_at"]) for f in got["files"]] == [
        ("base", None, "1"),
        ("examples", "avery quill", "2"),
    ]
    assert got["kinds"] == ["a_kind", "another"] and got["attorneys"] == ["avery quill"]
    assert {p.name for p in dest.iterdir()} == {f"{sha(b'late')}.docx", f"{sha(b'early')}.docx"}
    (root / "files" / f"{sha(b'late')}.docx").write_bytes(b"changed")
    assert ops.library(seat, kind="a_kind", dest=str(dest))["error"] == "library_unreadable"


def test_a_firms_file_not_there_is_told_from_one_not_read(
    here: list[list[str]], seat: real.RealSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(reads, "CONFIG", str(tmp_path))
    (tmp_path / "a.json").write_text("caf\u00e9", encoding="utf-8")
    assert ops.firm_files(seat, names=["a.json", "b.json"])["files"] == {"a.json": "caf\u00e9", "b.json": None}
    (tmp_path / "b.json").mkdir()
    assert ops.firm_files(seat, names=["a.json", "b.json"])["error"] == "seat_unreachable:half_a_file_from_the_seat"


def test_smds_notes_are_taken_only_when_they_are_roots_own(
    here: list[list[str]], seat: real.RealSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    home = tmp_path.resolve() / "notes"
    home.mkdir(mode=0o700)
    monkeypatch.setattr(reads, "NOTES", str(home))
    monkeypatch.setattr(reads, "NOTE_BYTES", 10)
    for name, text in (("all", "A note."), ("long", "x" * 11), ("open", "A note.")):
        (home / f"{name}.txt").write_text(text)
        (home / f"{name}.txt").chmod(0o666 if name == "open" else 0o600)
    (home / "link.txt").symlink_to(home / "all.txt")
    assert ops.working_notes(seat, names=["all", "long", "open", "link", "none"])["notes"] == {
        "all": [sha(b"A note."), "A note."],
        "long": ["over 10 bytes", ""],
        "open": ["not root's own", ""],
        "link": ["not root's own", ""],
        "none": ["none", ""],
    }


def test_who_is_an_attorney_is_the_rosters_word_and_never_a_guess(
    here: list[list[str]], seat: real.RealSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from jobs.attorneys import roster

    waits, root = set(), real.RealSeat.root
    monkeypatch.setattr(real.RealSeat, "root", lambda *a, **k: (waits.add(k.get("wait")), root(*a, **k))[1])
    fake = FakeSeat()
    monkeypatch.setattr(roster, "DEFAULT_DIR", str(tmp_path))
    held = tmp_path / roster.FILE_NAME
    for text in (None, " ", "{half", next(iter(fake.firm_files.values()))):
        if text is not None:
            held.write_text(text)
        fake.firm_files = {"attorneys/attorneys.json": text or ""}
        for email in ("avery.quill@example.test", "nobody@example.test", ""):
            assert ops.attorney_of(seat, email=email) == ops.attorney_of(fake, email=email)
    held.write_bytes(b"\xff{}")
    assert ops.attorney_of(seat, email="")["error"] == "roster_unusable"
    assert not here and waits == {reads.SHORT_S}  # no program of ours ran there, and nothing waited long on it


def test_pages_kept_on_the_seat(here: list[list[str]], seat: real.RealSeat, tmp_path: Path) -> None:
    from jobs.matter.store import PageStore

    seat.layout["JOBS_TEXTCACHE"] = str(tmp_path)
    assert PageStore(tmp_path, lane="a").put(sha(b"a"), 1, "0a1b2c3d4e5f", "Invented.", MATTER, stop_reason="end_turn")
    assert ops.page_readings(seat, sha256=sha(b"a"), pages=[1, 2])["pages"] == {"1": "Invented.", "2": None}


def test_an_attachment_is_whole_or_not_there(wire: Wire, seat: real.RealSeat, tmp_path: Path) -> None:
    dest, data = tmp_path / "a.pdf", b"invented bytes"
    ask: dict[str, Any] = {"graph_message_id": "g", "attachment_id": "a", "dest": str(dest)}
    whole = {"ok": True, "name": "a.pdf", "sha256": sha(data)}

    def piece(at: int, to: int, **more: Any) -> Any:
        return done({**whole, "size": len(data), "offset": at, "b64": b64(data[at:to]), **more})

    pieces = done({"ok": False, "error": "file_in_pieces"})
    good = {**whole, "bytes": len(data)}
    for says in ([done({**whole, "b64": b64(data)})], [pieces, piece(0, 5), piece(5, 14)]):
        wire.says = [*says, done()]
        assert ops.answer_file(seat, **ask) == good and dest.read_bytes() == data
        dest.unlink()
    bad = [[done({**whole, "b64": b64(b"other")})], [done({**whole, "b64": "%"})], [pieces, piece(0, 0)]]
    bad += [[pieces, piece(0, 5), piece(6, 14)], [pieces, piece(0, 5), piece(5, 14, sha256=sha(b"b"))]]
    for says in bad:
        wire.says = [*says, done()]
        assert ops.answer_file(seat, **ask) == {"ok": False, "error": "file_unreadable"} and not list(
            tmp_path.iterdir()
        )


class Ssh:
    """The jobs runner's own ssh seat, holding three files, one of them the same bytes as another."""

    bytes = {"f1": b"one", "f2": b"one", "f3": b"three"}

    def __init__(self, _slug: str, probe: str) -> None:
        self.probe, self.mark = probe, None

    def list_files(self, _matter_id: str) -> list[dict[str, Any]]:
        assert self.mark == "workspace"
        row = {"id": "f1", "name": "A", "ext": ".pdf", "size": 3, "folderId": "d", "created": "c", "modified": None}
        return [{**row, "deleted": False}, {**row, "id": "f9", "deleted": True}]

    def folder_tree(self, _matter_id: str) -> list[dict[str, Any]]:
        return [{"id": "d", "name": "Sent", "parentId": None, "path": "/Work/Sent", "more": 1}]

    def mint(self, _matter_id: str, ids: list[str]) -> list[dict[str, Any]]:
        return [{"id": i, "url": f"https://store.example.test/{i}", "size": len(self.bytes[i])} for i in ids]

    def fetch(self, url: str, dest: Path, _size: Any) -> int:
        return dest.write_bytes(self.bytes[url.rpartition("/")[2]])


def test_a_matters_files_and_folders(wire: Wire, seat: real.RealSeat, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(real, "SshSeat", Ssh)
    monkeypatch.setattr("jobs.seat.SshSeat", Ssh)
    old = today().RealSeat(APP, REPO, log=lambda _line: None)
    for op in ("matter_listing", "matter_folders"):
        got = getattr(ops, op)(seat, matter_id=MATTER)
        assert got == old(op, {"matter_id": MATTER}) and len(got["files"]) == 1


def test_a_files_bytes_as_they_are_now(wire: Wire, seat: real.RealSeat, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(real, "SshSeat", Ssh)
    meta = {"ok": True, "version": "v", "folder_id": "d", "name": "A.pdf", "deleted": False}
    wire.says = [done(meta)]
    good = {"ok": True, "sha256": sha(b"three"), "folder_id": "d", "name": "A.pdf"}
    assert ops.read_sha(seat, matter_id=MATTER, file_id="f3") == good
    wire.says = [done({**meta, "deleted": True})]
    assert ops.read_sha(seat, matter_id=MATTER, file_id="f3")["error"] == "not_readable"
    wire.says = [done(code=1, err=real.CRASHED)]
    assert ops.read_sha(seat, matter_id=MATTER, file_id="f3")["error"] == "no_payload"  # could not look: never "gone"


def test_files_come_by_id_each_named_when_it_did_not(
    wire: Wire, seat: real.RealSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(real, "SshSeat", Ssh)
    dest, status = tmp_path / "files", {"f4": 404}
    dest.mkdir()

    def files_meta(_name: str, _matter_id: str, ids: str) -> dict[str, Any]:
        row = {"name": "A", "fileExtension": ".pdf", "isDeleted": False, "dateCreated": "2026-01-05"}
        return {"ok": True, "files": [{"id": i, "status": status.get(i), "file": None if i in status else row}
                                      for i in ids.split(",")]}  # fmt: skip

    monkeypatch.setattr(seat, "connector", files_meta)

    def pull(*ids: str, **more: Any) -> dict[str, Any]:
        names = {i: f"{i[:2]}.pdf" for i in ids}
        return ops.pull_files(seat, matter_id=MATTER, files=names, dest=str(dest), **more)

    got = pull("f1", "f2", "f3")
    assert got["sha256"] == {"f1": sha(b"one"), "f2": sha(b"one"), "f3": sha(b"three")} and not got["failed"]
    assert {p.name: p.read_bytes() for p in dest.iterdir()} == {f"{i}.pdf": Ssh.bytes[i] for i in Ssh.bytes}
    for p in dest.iterdir():
        p.unlink()
    got = pull("f1", "f4", "no/id")
    assert (got["error"], got["failed"]) == ("delivered_file_missing", {"f4": "not_held", "no/id": "not_held"})
    assert [p.name for p in tmp_path.iterdir()] == ["files"]  # nothing of the pull itself is left
    got = pull("f1", "f4", partial=True)
    assert got["ok"] and list(got["sha256"]) == ["f1"] and got["failed"] == {"f4": "not_held"}
    status["f4"] = 429
    assert pull("f4", partial=True)["failed"] == {"f4": "not_downloaded"} and wire.slept[-2:] == [20, 20]
    assert pull("f1", "f1x")["error"] == "ambiguous_delivery"
    monkeypatch.setattr(real.time, "sleep", lambda _s: status.clear())  # the pause clears it
    status["f3"] = 429
    assert pull("f3")["sha256"] == {"f3": sha(b"three")}

    def full(_path: Path, target: Path) -> None:
        target.write_bytes(b"th")
        raise OSError(28, "No space left on device")

    monkeypatch.setattr(reads.shutil, "copyfile", full)
    assert pull("f3", partial=True)["failed"] == {"f3": "no_space"} and not (dest / "f3.pdf").exists()  # never half


def test_the_stores_address_is_in_no_error_and_no_log(
    wire: Wire, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    said: list[str] = []
    seat, path = real.RealSeat(APP, REPO, log=said.append), tmp_path / "a"
    path.write_bytes(b"invented")
    url, sent = "https://store.example.test/x?signature=Zebra", []  # type: tuple[str, list[Any]]
    ends: list[tuple[Any, str]] = [
        (httpx.Response(200), ""),
        (httpx.Response(403), "upload_refused"),
        (httpx.ConnectError(url), "upload_refused"),
        (httpx.ReadTimeout(url), "upload_failed"),
        (httpx.RemoteProtocolError(url), "upload_failed"),
    ]
    for end, code in ends:

        def put(asked: str, content: Any, end: Any = end, **more: Any) -> Any:
            sent.append((asked, content.read(), more["headers"]))
            if isinstance(end, Exception):
                raise end
            return end

        monkeypatch.setattr(httpx, "put", put)
        got = ops.put_bytes(seat, url=url, path=str(path))
        assert got == ({"ok": False, "error": code} if code else {"ok": True})
    assert sent == [(url, b"invented", {"Content-Type": "", "Content-Length": "8"})] * len(ends)
    assert "Zebra" not in " ".join(said) and len(said) == len(ends)


def test_a_rehearsal_opens_no_live_seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("FLY_API_TOKEN", "set")
    home = tmp_path / "case" / ROW
    home.mkdir(parents=True)
    assert real.open_seat(APP, REPO, home).slug == "example"
    (tmp_path / "case" / "REHEARSAL").write_text("{}")
    with pytest.raises(RuntimeError, match="no live seat"):
        real.open_seat(APP, REPO, home)
    monkeypatch.setenv("OPS_REHEARSAL_CASE", str(home))
    with pytest.raises(RuntimeError, match="no live seat"):
        real.open_seat(APP, REPO, tmp_path)


def test_the_seats_token_is_read_here_when_an_agents_shell_has_none(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("FLY_API_TOKEN", "")
    (tmp_path / ".ops-secrets").write_text("export FLY_API_TOKEN='an invented one'\n")
    real.open_seat(APP, REPO, tmp_path)
    assert real.os.environ["FLY_API_TOKEN"] == "an invented one" and "invented" not in "".join(capsys.readouterr())


@pytest.mark.parametrize("queued", [0.0, 100.0])
def test_a_wait_for_a_listing_turn_is_no_part_of_a_restart(
    queued: float, seat: real.RealSeat, wire: Wire, monkeypatch: pytest.MonkeyPatch
) -> None:
    had = [0.0]

    def lost(_seat: Any, matter_id: str) -> Any:
        had[0], wire.clock = had[0] + queued, wire.clock + queued
        raise reads.SeatUnreachable(matter_id)

    monkeypatch.setattr(reads, "matter_listing", lost)
    monkeypatch.setattr(case_turn, "waited", lambda: had[0])
    assert not ops.matter_listing(seat, matter_id=MATTER)["ok"]
    assert wire.slept == list(real.RESTART_PAUSES)  # every pause, however long each try stood in line
