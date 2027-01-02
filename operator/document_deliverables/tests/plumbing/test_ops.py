"""Each call as a plain function, and an answer of the wrong shape never taken for a good one; then the real seat's reads
through them, so what it answers is held to those same shapes. No network: every value is invented."""

from __future__ import annotations

import base64
import hashlib
import importlib
import inspect
import json
import shlex
import sqlite3
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any
from unittest import mock

import pytest
from tasks import seat_layout
from document_deliverables.seat.calls import seat_errors
from document_deliverables.seat.wire import case_turn

from document_deliverables.plumbing import OPS
from document_deliverables.seat import ops
from document_deliverables.seat import reads
from document_deliverables.seat import door as real
from shared.d1_client import D1Client
from document_deliverables.seat.wire.seat_env import SEAT_TOKEN
from tasks.wording_rules_store import OPERATOR_EMAILS
from document_deliverables.tests.plumbing.fake_seat import FOLDER, MATTER, ROW, WORDING, FakeSeat
from document_deliverables.tests.plumbing.test_seat import APP, REPO, Wire, done, play, today
from document_deliverables.tests.plumbing.test_seat import seat as seat, wire as wire

GIVEN: dict[str, Any] = {"files": {}, "names": ["a"], "pages": [1], "record": {}, "requests": []}


def _call(op: str) -> Any:
    """The function of a call: a request the seat handed on is ``handed`` here and ``handover`` in the seat's own words."""
    return getattr(ops, op.replace("handover_", "handed_"))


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
    takes = inspect.signature(_call(op)).parameters
    if "args" not in takes:  # a send names what it takes where it is asked, and the seat's door holds it to it
        assert [n + "?" * (p.default is not p.empty) for n, p in takes.items()][1:] == OPS[op].args.split()
    seat = Says({"ok": False, "error": "a_refusal"})
    assert _call(op)(seat, **needed(op)) == {"ok": False, "error": "a_refusal"}
    assert seat.asked == [(op, needed(op))]  # an optional one left alone is not sent


def test_a_claim_moved_says_when_and_nothing_else() -> None:
    whole = {"ok": True, "claimed_at": "2026-01-05T11:00:00Z"}
    assert ops.handed_answered(Says(whole), owed_id=ROW, reclaim=True) == whole
    assert ops.handed_answered(Says({"ok": True}), owed_id=ROW, reclaim=True)["malformed"] == ["claimed_at"]


@pytest.mark.parametrize("op", sorted(OPS))
def test_a_good_answer_with_a_part_missing_or_wrong_is_no_answer(op: str) -> None:
    whole = {"ok": True, **{k: kind() for k, kind in OPS[op].holds.items()}}
    assert _call(op)(Says(whole), **needed(op)) == whole
    for key in OPS[op].holds:
        for bad in ({k: v for k, v in whole.items() if k != key}, {**whole, key: None}):
            got = _call(op)(Says(bad), **needed(op))
            assert got == {"ok": False, "error": "no_payload", "malformed": [key]}


@pytest.mark.parametrize("answer", [None, [], {}, {"ok": 1}, {"ok": False}, {"ok": False, "error": ""}])
def test_what_is_no_answer_at_all_is_said_as_none(answer: Any) -> None:
    got = ops.handed_matter(Says(answer), owed_id=ROW, number="1001", id=MATTER)
    assert (got["ok"], got["error"]) == (False, "no_payload")


def test_the_fake_seats_answers_have_the_shapes(tmp_path: Path) -> None:
    seat = FakeSeat()
    fid = seat.add_file("b.docx", b"other")
    (tmp_path / "w").write_bytes(b"work")
    put = {"matter_id": MATTER, "path": str(tmp_path / "w")}
    asked: dict[str, dict[str, Any]] = {
        "handover_row": {"owed_id": ROW},
        "handover_mail": {"owed_id": ROW},
        "matter_listing": {"matter_id": MATTER},
        "matter_folders": {"matter_id": MATTER},
        "read_sha": {"matter_id": MATTER, "file_id": fid},
        "make_folder": {"matter_id": MATTER, "name": "New"},
        "send_file": {**put, "folder_id": FOLDER, "folder_name": "Work", "name": "a.docx"},
        "send_version": {**put, "file_id": fid, "version": "v1", "folder_id": FOLDER, "name": "b.docx"},
        "handover_answered": {"owed_id": ROW},
        "pull_files": {"matter_id": MATTER, "files": {fid: "b.docx"}, "dest": str(tmp_path)},
        "handover_matter": {"owed_id": ROW, "number": "1001", "id": MATTER},
        "handover_stage": {"owed_id": ROW},
        "handover_rule": {"owed_id": ROW, "rule": "r", "proof": ["p"], "about": "wording", "how": "stated"},
        "handover_prefer": {"owed_id": ROW, "quote": ["p"], "kind": "memo", "signer": "s", "about": "wording"},
        "handover_attach": {"owed_id": ROW, "attach": [{"file_id": fid, "pages": "", "sha256": sha(b"other")}]},
        "handover_deliver": {"record": {"owed_id": ROW, "form": "answer", "message": "Yes."}},
        "library": {"kind": "", "dest": str(tmp_path)},
        "working_notes": {"names": ["all"]},
        "usage_report": {"requests": []},
        "knowledge_for": {"work": "memo", "person": "robin@example.test"},
    }
    assert {op: _call(op)(seat, **args).get("malformed") for op, args in asked.items()} == dict.fromkeys(asked)
    assert len(seat.calls) == len(asked)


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


# -- how a person likes to be worked with ------------------------------------------------------------------------------


ASKER = "robin@example.test"
Ways = Callable[..., dict[str, Any]]


def says(tmp_path: Path, body: str) -> str:
    """A stand-in for the broker's own Python on the seat, which is asked for the Knowledge Base's command."""
    file = tmp_path / "broker-python"
    asked = "assert sys.argv[1:3] == ['-m', 'workspace_broker.knowledge_for']"
    file.write_text(f"#!{sys.executable}\nimport json, sys\n{asked}\n{body}\n")
    file.chmod(0o755)
    return str(file)


#: A seat one version behind: it has no such module, and Python says so with no traceback.
BEHIND = "sys.exit('No module named workspace_broker.knowledge_for')"
RUN = subprocess.run  # before any fixture stands in for it


@pytest.fixture
def ways(wire: Wire, seat: real.RealSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Ways:
    """A seat one version behind asked at the real door: each line it sends is run here, on files in ``tmp_path``."""
    monkeypatch.setattr(reads, "CONFIG", str(tmp_path))
    monkeypatch.setattr(seat_layout, "BROKER_ROOT", str(tmp_path))
    monkeypatch.setattr(seat_layout, "BROKER_PYTHON", says(tmp_path, BEHIND))

    def run(address: str, work: str = OPERATOR_EMAILS, **more: Any) -> dict[str, Any]:
        def sent(argv: list[str], **kw: Any) -> subprocess.CompletedProcess[Any]:
            if argv[0] == seat_layout.BROKER_PYTHON:  # the program's own ask, on the seat
                return RUN(argv, **kw)
            if argv[0] == "fly":  # root's look at a file of the firm's settings, and never at the notes
                words = shlex.split(argv[-1])
                assert "agent-state" not in argv[-1]
                return RUN(words[words.index("sh") :], capture_output=True, check=False)
            assert argv[0].endswith("seat-probe.sh")  # as the agent user, never as root
            got = play(argv[-1].replace("/opt/data", str(tmp_path)))
            return done(got) if got is not None else done(code=1, err=real.CRASHED)

        with mock.patch.object(subprocess, "run", sent):
            return ops.knowledge_for(seat, work=work, **({"person": address} if address else {}), **more)

    return run


@pytest.fixture
def kept(tmp_path: Path) -> Iterator[tuple[sqlite3.Connection, Callable[..., str]]]:
    """The seat's own store, its table made and its rows written by the seat's own code."""
    at = importlib.import_module("plugins.hermes-smd-peer-memory.store")
    db = sqlite3.connect(tmp_path / "agent-state.db", isolation_level=None)
    db.row_factory = sqlite3.Row

    base = D1Client(binding_name="unused", customer_slug="example", db_path=str(tmp_path / "agent-state.db"))
    at.ensure_schema(base)
    fixed = {"customer_slug": "example", "persona_slug": "rowan", "why": None, "session_id": "s"}

    def note(
        preference: str | None, peer_id: str = ASKER, how: str | None = None, source: str = "stated", **more: Any
    ) -> str:
        said = {"peer_id": peer_id, "preference": preference, "how_to_apply": how, "source": source}
        return at.record_preference(base, **fixed, **said, **more)

    yield db, note
    db.close()


def told(got: dict[str, Any]) -> list[str]:
    assert got["ok"] and not got["notes_unread"], got
    return [w for i in got["standards"] + got["relationships"] for w in i["words"]]


def test_no_database_and_no_table_are_no_notes(ways: Ways, tmp_path: Path) -> None:
    assert told(ways(ASKER)) == []
    assert not (tmp_path / "agent-state.db").exists()  # reading makes none
    sqlite3.connect(tmp_path / "agent-state.db").execute("CREATE TABLE other (a)")
    assert told(ways(ASKER)) == []


def test_a_seat_one_version_behind_gives_the_same_answer_from_its_files(ways: Ways, kept: Any, tmp_path: Path) -> None:
    """FALSIFIER: an unknown verb is an unread Knowledge Base, and every client not updated yet loses its rules."""
    file = tmp_path / WORDING
    file.parent.mkdir(parents=True)
    of_emails = {"text": "New topic, new paragraph.", "doc_kinds": [OPERATOR_EMAILS], "stated_on": "January 2, 2026"}
    memo = {"text": "Number the pages.", "doc_kinds": ["memo"], "attorney": "Avery Quill"}
    file.write_text(json.dumps({"rules": [of_emails, memo]}))
    (tmp_path / "attorneys").mkdir()
    (tmp_path / "attorneys/attorneys.json").write_text(
        json.dumps({"attorneys": [{"name": "Avery Quill", "emails": [ASKER]}]})
    )
    assert told(ways(ASKER)) == ["New topic, new paragraph."]
    _db, note = kept
    note("Short replies.")
    assert told(ways(ASKER)) == ["New topic, new paragraph.", "Short replies."]
    assert told(ways("avery quill", work="memo")) == ["Number the pages.", "Short replies."]
    assert told(ways("", work="memo")) == []
    assert told(ways("", work="memo", scheduled=True)) == [], "a Routine starts there too"
    file.write_text("{")
    assert ways(ASKER)["unread"] == ["wording"] and told(ways(ASKER)) == ["Short replies."]


@pytest.mark.parametrize(
    ("body", "error"),
    [
        ("print('@@SEAT@@' + json.dumps({'ok': False, 'error': 'bad_question'}))", "bad_question"),
        ("print('@@SEAT@@' + json.dumps({'ok': False, 'error': 'broker_unreachable'}))", "seat_unreachable"),
        ("raise ModuleNotFoundError('No module named workspace_broker.knowledge_for')", "no_payload"),
        ("", "no_payload"),
    ],
    ids=["refused", "broker_down", "broken", "silent"],
)
def test_only_a_seat_without_the_verb_is_read_as_before(
    ways: Ways, kept: Any, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, body: str, error: str
) -> None:
    """FALSIFIER: fall back on any failure, and what the seat would not say is said for it."""
    _db, note = kept
    note("Short replies.")
    monkeypatch.setattr(seat_layout, "BROKER_PYTHON", says(tmp_path, body))
    got = ways(ASKER)
    assert (got["ok"], got["error"].partition(":")[0]) == (False, error)


def test_the_seats_own_answer_is_passed_on_as_it_is(ways: Ways, tmp_path: Path, monkeypatch: Any) -> None:
    answer = {"ok": True, "name": "N", "notes_unread": ""}
    answer |= dict.fromkeys(("addresses", "standards", "unread", "relationships"), [])
    body = f"print('@@SEAT@@' + json.dumps({{**{answer!r}, 'asked': json.loads(sys.argv[3])}}))"
    monkeypatch.setattr(seat_layout, "BROKER_PYTHON", says(tmp_path, body))
    asked = {"work": "memo", "person": ASKER, "subject": "26-0101"}
    assert ways(ASKER, work="memo", subject="26-0101") == {**answer, "asked": asked}


def test_a_database_that_cannot_be_read_is_never_called_empty(ways: Ways, kept: Any, tmp_path: Path) -> None:
    db, note = kept
    note("Short replies.")
    real_connect = sqlite3.connect
    db.execute("BEGIN EXCLUSIVE")
    with mock.patch.object(sqlite3, "connect", lambda *a, **k: real_connect(*a, **k, timeout=0)):
        assert ways(ASKER)["notes_unread"] == "ways_unread"  # locked
    db.execute("ROLLBACK")
    assert told(ways(ASKER)) == ["Short replies."]
    (tmp_path / "agent-state.db").write_bytes(b"not a database at all, whatever its name says" * 40)
    assert ways(ASKER)["notes_unread"] == "ways_unread"


def test_only_a_persons_own_standing_preferences_are_sent(ways: Ways, kept: Any) -> None:
    """FALSIFIER: drop any one condition of the program's WHERE."""
    _db, note = kept
    note("Lead with the answer.", how="First line.", source="demonstrated")
    note("lead with the answer.", how="First line.", source="demonstrated")  # takes the first one's place
    note("From a page.", from_web=True)
    note("A fact to keep.", kind="memory")
    got = ways(ASKER)
    [only] = got["relationships"]
    assert [only[k] for k in ("source", "how", "words", "apply", "binds")] == [
        "demonstrated", "learned", ["lead with the answer."], "First line.", False]  # fmt: skip


def test_a_changed_or_ended_preference_is_never_sent(ways: Ways, kept: Any) -> None:
    """One email that changes how they work and asks for a document: its request is made after the tool answered."""
    _db, note = kept
    three = note("Three lines.")
    note("Of another.", peer_id="sam@example.test")
    note("Full detail.", replaces=[three[:8]])
    assert told(ways(ASKER)) == ["Full detail."]
    note(None, replaces=[note("Copy Priya.")[:8]])
    assert told(ways(ASKER)) == ["Full detail."]


def test_a_seat_several_people_share_sends_nothing_from_its_spaces(ways: Ways, kept: Any) -> None:
    _db, note = kept
    note("Private.", space="person:p1")
    note("Shared.", space="shared")
    assert told(ways(ASKER)) == []


def test_an_address_inside_another_never_crosses(ways: Ways, kept: Any) -> None:
    _db, note = kept
    for who in (ASKER, f"b{ASKER}", f"{ASKER}.au"):
        note(f"Of {who}.", peer_id=who)
    for who in (ASKER, f"b{ASKER}", f"{ASKER}.au"):
        assert told(ways(who)) == [f"Of {who}."]
    assert told(ways("robin")) == told(ways("")) == []


@pytest.mark.parametrize("odd", ["o'brien@example.test", '"a b"@example.test', "%@example.test", "' or '@'='@"])
def test_an_odd_address_is_only_ever_a_value(ways: Ways, kept: Any, odd: str) -> None:
    """FALSIFIER: put the address into the statement, or match it with LIKE."""
    _db, note = kept
    note("Somebody else's.")
    assert told(ways(odd)) == []
    note("Their own.", peer_id=odd)
    assert told(ways(odd)) == ["Their own."]


def test_the_newest_come_first_and_no_more_than_the_seat_itself_shows(ways: Ways, kept: Any) -> None:
    _db, note = kept
    for n in range(14):
        note(f"Note {n}.")
    cap = importlib.import_module("plugins.hermes-smd-peer-memory.store")._RENDER_CAP
    assert told(ways(ASKER)) == [f"Note {n}." for n in range(13, 13 - cap, -1)]


def test_pages_kept_on_the_seat(
    here: list[list[str]], seat: real.RealSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from document_deliverables.matter_file.papers.store import PageStore

    monkeypatch.setattr(reads.seat_layout, "TASKS_TEXTCACHE", str(tmp_path))
    assert PageStore(tmp_path, work_kind="a").put(
        sha(b"a"), 1, "0a1b2c3d4e5f", "Invented.", MATTER, stop_reason="end_turn"
    )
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
    """The task runner's own ssh seat, holding three files, one of them the same bytes as another."""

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


def test_a_matters_files(wire: Wire, seat: real.RealSeat, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(real, "SshSeat", Ssh)
    monkeypatch.setattr("document_deliverables.seat.wire.seat.SshSeat", Ssh)
    old = today().RealSeat(APP, REPO, log=lambda _line: None)
    got = ops.matter_listing(seat, matter_id=MATTER)
    assert got == old("matter_listing", {"matter_id": MATTER}) and len(got["files"]) == 1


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
    assert reads.why_not("[Errno 27] File too large: 'x' HTTP None") == "too_large"


def test_a_rehearsal_opens_no_live_seat(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv(SEAT_TOKEN, "set")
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
    monkeypatch.setenv(SEAT_TOKEN, "")
    (tmp_path / ".ops-secrets").write_text("export FLY_API_TOKEN='an invented one'\n")
    real.open_seat(APP, REPO, tmp_path)
    assert real.os.environ[SEAT_TOKEN] == "an invented one" and "invented" not in "".join(capsys.readouterr())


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
    assert wire.slept == list(seat_errors.RESTART_PAUSES)  # every pause, however long each try stood in line
