"""The real seat with its ways out faked: no network, no ssh. Every value is invented.

What it asks is held against today's own door for the same call, while that is there; the programs it sends are run
here against an invented connector.
"""

from __future__ import annotations

import contextlib
import hashlib
import io
import json
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest

from eight.plumbing import CUT_OFF, NOTHING_SENT, OPS, UNREACHABLE, ops
from eight.plumbing import reads, scripts
from eight.plumbing import seat as real
from eight.tests.plumbing.fake_seat import ROW

REPO = Path(__file__).resolve().parents[4]
APP, M, F = "hermes-example", "matter-1", "file-1"
Run = Callable[..., subprocess.CompletedProcess[bytes]]


def done(out: Any = b"", code: int = 0, err: bytes = b"") -> subprocess.CompletedProcess[bytes]:
    said = out if isinstance(out, bytes) else b"@@SEAT@@" + json.dumps(out).encode() + b"\n"
    return subprocess.CompletedProcess([], code, said, err)


class Wire:
    """The subprocess layer: each call kept, answered by ``says`` in turn, its last one for ever."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[str], bytes, dict[str, str]]] = []
        self.says: list[Any] = [done({"ok": True})]
        self.slept: list[float] = []
        self.clock, self.takes = 0.0, 0.0  # what a call takes, on this clock

    def run(self, argv: list[str], **kw: Any) -> subprocess.CompletedProcess[bytes]:
        self.calls.append((argv, kw.get("input", b""), kw.get("env") or {}))
        line, self.clock = argv[-1], self.clock + self.takes
        if argv[0] == "fly" and ("umask 077" in line or " rm -f " in line):
            return done()
        say = self.says.pop(0) if len(self.says) > 1 else self.says[0]
        if isinstance(say, BaseException):
            raise say
        return say

    def lines(self) -> list[str]:
        """The commands, without the ones that place a file or take it away."""
        return [a[-1] for a, _i, _e in self.calls if "umask 077" not in a[-1] and " rm -f " not in a[-1]]


@pytest.fixture
def wire(monkeypatch: pytest.MonkeyPatch) -> Wire:
    made = Wire()

    def sleep(seconds: float) -> None:
        made.slept.append(seconds)
        made.clock += seconds

    monkeypatch.setattr(subprocess, "run", made.run)
    monkeypatch.setattr(real.time, "sleep", sleep)
    monkeypatch.setattr(real.time, "monotonic", lambda: made.clock)
    return made


@pytest.fixture
def seat(wire: Wire) -> real.RealSeat:
    return real.RealSeat(APP, REPO, log=lambda _line: None)


def today(name: str = "seat_calls") -> Any:
    if not (REPO / "operator" / "workrunner_adapters" / f"{name}.py").exists():
        pytest.skip("today's door is gone")
    return __import__(f"workrunner_adapters.{name}", fromlist=["x"])


# -- what is asked, against today's door -------------------------------------------------------------------------------

RECORD = {"owed_id": ROW, "form": "answer", "files": [], "message": "Invented words."}
BROKER: dict[str, dict[str, Any]] = {
    "handover_row": {"owed_id": ROW},
    "handover_mail": {"owed_id": ROW},
    "handover_answered": {"owed_id": ROW, "reclaim": True},
    "handover_stage": {"owed_id": ROW},
    "handover_end": {"owed_id": ROW, "code": "cost_limit"},
    "handover_matter": {"owed_id": ROW, "number": "INV-0001", "id": M},
    "handover_prefer": {"owed_id": ROW, "quote": "Invented words.", "kind": "a_kind", "signer": "Avery Quill"},
    "handover_deliver": {"record": RECORD},
    "answer_thread": {"request_ref": "<a@example.test>", "since": "2026-01-05T10:00:00Z"},
}


@pytest.mark.parametrize("op", BROKER)
def test_the_brokers_calls_are_todays_to_the_letter(
    op: str, wire: Wire, seat: real.RealSeat, monkeypatch: pytest.MonkeyPatch
) -> None:
    old = today().RealSeat(APP, REPO, log=lambda _line: None)
    monkeypatch.setattr(real.secrets, "token_hex", lambda _n: "0a1b2c3d")
    assert old(op, BROKER[op]) == {"ok": True}
    theirs, wire.calls = wire.calls, []
    assert seat.call(op, **BROKER[op]) == {"ok": True}
    assert wire.calls == theirs
    assert all("smd-workspace-call:workspace:" in argv[-1] for argv, _i, _e in wire.calls)


CONNECTORS: dict[str, dict[str, Any]] = {
    "make_folder": {"matter_id": M, "name": 'A "new" one', "parent_id": "d"},
    "cases": {"words": "Vale  v. Ash"},
}


@pytest.mark.parametrize("op", CONNECTORS)
def test_the_connectors_calls_are_todays_to_the_letter(op: str, wire: Wire, seat: real.RealSeat) -> None:
    old = today().RealSeat(APP, REPO, log=lambda _line: None)
    old(op, CONNECTORS[op])
    seat.call(op, **CONNECTORS[op])
    theirs, ours = wire.calls
    assert ours == theirs and ours[2]["SMD_ACTOR"] == "workrunner"
    assert ours[2]["SMD_SEAT_CALL"].startswith("smd-workspace-call:workspace:") and ours[2]["SMD_SEAT_TIMEOUT"]


def test_a_small_file_is_placed_for_the_agent_user_sent_and_taken_away(
    wire: Wire, seat: real.RealSeat, tmp_path: Path
) -> None:
    path = tmp_path / "a.docx"
    path.write_bytes(b"invented")
    seat.call("send_file", matter_id=M, folder_id="d", folder_name="", name="a.docx", path=str(path))
    spool = f"/tmp/smd-workrunner-{hashlib.sha256(b'invented').hexdigest()[:16]}"
    put, sent, gone = wire.calls
    assert put[1] == b"invented" and f"cat > {spool} && chown hermes {spool}" in put[0][-1]
    assert spool in sent[0][-1] and gone[0][-1].endswith(f"rm -f {spool}")


# -- tries -------------------------------------------------------------------------------------------------------------

READS = sorted(op for op, o in OPS.items() if o.read and op in real.WAYS)
WRITES = sorted(op for op, o in OPS.items() if not o.read and op in real.WAYS)
ARGS: dict[str, Any] = {"owed_id": ROW, "code": "cost_limit", "write": {"write_id": "w"}, "error": None}


def given(op: str, tmp_path: Path) -> dict[str, Any]:
    (tmp_path / "a").write_bytes(b"invented")
    names = [n for n in OPS[op].args.split() if not n.endswith("?")]
    return {n: ARGS.get(n, str(tmp_path / "a") if n == "path" else "x") for n in names}


@pytest.mark.parametrize("op", READS)
def test_a_read_waits_a_restart_out(op: str, wire: Wire, seat: real.RealSeat, tmp_path: Path) -> None:
    wire.says = [done(code=255)] * 5 + [subprocess.TimeoutExpired("x", 1), done({"ok": True})]
    assert seat.call(op, **given(op, tmp_path)) == {"ok": True}
    assert len(wire.lines()) == 7 and wire.slept == [10, 20, 30, 60, 60, 60]


def test_a_read_gives_up_in_the_end_with_its_code(wire: Wire, seat: real.RealSeat) -> None:
    wire.says = [done(code=255)]
    assert seat.call("handover_row", owed_id=ROW)["error"] == "seat_unreachable:no_answer_from_the_seat"
    assert len(wire.calls) == 8 and wire.slept == list(real.RESTART_PAUSES)
    wire.takes, wire.calls, wire.slept = 40.0, [], []
    assert not seat.call("handover_row", owed_id=ROW)["ok"]
    assert wire.slept == [10, 20, 30, 60]  # no try begins past the bound, however long each one takes
    wire.takes = 0.0
    for say, code in ((subprocess.TimeoutExpired("x", 1), "timeout_expired"), (done(), "no_payload")):
        wire.says, wire.calls = [say], []
        assert seat.call("handover_row", owed_id=ROW) == {"ok": False, "error": code} and len(wire.calls) == 3
    wire.says, wire.calls = [done({"ok": False, "error": "already_delivered"})], []
    assert seat.call("handover_row", owed_id=ROW)["error"] == "already_delivered" and len(wire.calls) == 1


LOST = [done(code=255), done(), done(b"@@SEAT@@{half"), done(code=1, err=real.CRASHED), done(b"@@SEAT@@")]
LOST += [subprocess.TimeoutExpired("x", 1), ConnectionResetError()]


@pytest.mark.parametrize("say", LOST)
@pytest.mark.parametrize("op", WRITES)
def test_a_write_is_asked_once_and_a_lost_answer_says_it_may_have_happened(
    op: str, say: Any, wire: Wire, seat: real.RealSeat, tmp_path: Path
) -> None:
    wire.says = [say]
    got = seat.call(op, **given(op, tmp_path))
    assert ops.lost(got) and got["error"].partition(":")[0] in UNREACHABLE | CUT_OFF
    assert len(wire.lines()) == 1 and not wire.slept


@pytest.mark.parametrize("op", ["send_file", "send_version", "handover_matter", "handover_prefer"])
@pytest.mark.parametrize(
    ("put", "code"),
    [
        (done(code=255), ["seat_unreachable:nothing_placed"]),
        (subprocess.TimeoutExpired("x", 1), ["seat_unreachable:nothing_placed"]),
        (done(b"@@SEAT@@NOT_PLACED", 1), ["spool_failed", "record_not_placed"]),
    ],
)
def test_what_was_never_placed_was_never_sent(
    op: str, put: Any, code: list[str], wire: Wire, seat: real.RealSeat, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(argv: list[str], **kw: Any) -> Any:
        wire.calls.append((argv, b"", {}))
        if isinstance(put, BaseException):
            raise put  # and the taking away fails too, which hides nothing
        return put

    monkeypatch.setattr(subprocess, "run", run)
    got = seat.call(op, **given(op, tmp_path))
    assert got["error"] in code and got["error"] in NOTHING_SENT and not ops.lost(got) and not wire.lines()


def test_a_broker_not_up_is_the_seat_out_of_reach(wire: Wire, seat: real.RealSeat) -> None:
    wire.says = [done({"ok": False, "error": "broker_unreachable"}), done({"ok": True, "row": {}})]
    assert seat.call("handover_row", owed_id=ROW)["ok"]


@pytest.mark.parametrize(
    ("op", "args", "code"),
    [
        ("handover_row", {"owed_id": "../x"}, "bad_id"),
        ("handover_deliver", {"record": {"owed_id": ""}}, "bad_id"),
        ("handover_end", {"owed_id": ROW, "code": "deadline"}, "bad_id"),
        ("answer_thread", {"request_ref": "r", "since": ""}, "bad_ref"),
        ("cases", {"words": "  "}, "bad_words"),
        ("cases", {"words": "x" * 121}, "bad_words"),
        ("page_readings", {"sha256": "x", "pages": [1]}, "bad_query"),
        ("firm_files", {"names": ["../secret"]}, "bad_query"),
        (
            "begin_file",
            {"matter_id": M, "folder_id": "", "folder_name": "New", "name": "a", "sha256": "s"},
            "no_folder",
        ),
        ("put_bytes", {"url": "http://example.test/x", "path": __file__}, "upload_refused"),
    ],
)
def test_a_bad_question_never_leaves(op: str, args: dict[str, Any], code: str, wire: Wire, seat: real.RealSeat) -> None:
    assert seat.call(op, **args) == {"ok": False, "error": code} and not wire.calls


def test_a_misspelled_call_raises_and_every_other_is_answered(seat: real.RealSeat, wire: Wire) -> None:
    for op, args in (("handover_row", {}), ("handover_row", {"owed_id": ROW, "dry": True})):
        with pytest.raises(TypeError):
            seat.call(op, **args)
    held = {op for op in OPS if op in real.WAYS or hasattr(reads, op)}
    assert set(OPS) - held <= {"handover_deliver", "put_bytes"} and not wire.calls


# -- the programs, run against an invented connector -------------------------------------------------------------------


class Client:
    """The connector's client: what it holds, and what it was told to write."""

    def __init__(self) -> None:
        self.wrote: list[tuple[Any, ...]] = []
        self.fails: Exception | None = None
        self.answer: Any = None
        person = {"firstName": "Rowan", "lastName": "Vale", "birthLastName": "Thorn", "birthDate": "1980-02-03T00:00"}
        file = {"versionId": "v1", "folder": {"id": "d"}, "name": "A", "fileExtension": ".docx", "isDeleted": False}
        self.held: dict[str, Any] = {
            f"/matters/{M}": {"clientIds": ["c1", None]},
            "/contacts/c1": {"person": {**person, "previousNames": "R. Ash; Rowan Ash"}},
            f"/matters/{M}/documents/files/{F}": file,
            "/matters": {"value": [{"id": "1", "number": "INV-1"}, {"id": "1"}, {"id": "2", "title": "Two"}]},
        }

    def get(self, path: str, **_asked: Any) -> Any:
        return self.held.get(path)

    def request(self, _verb: str, path: str) -> Any:
        if self.fails:
            raise self.fails
        return self.held.get(path)

    def __getattr__(self, name: str) -> Any:
        def write(*args: Any, **more: Any) -> Any:
            self.wrote.append((name, args, more))
            if self.fails:
                raise self.fails
            if self.answer is not None:
                return self.answer
            return SimpleNamespace(file_id="f9", url="https://store.example.test/x", write={"write_id": "w"})

        return write


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Client:
    made = Client()

    class SearchFailed(Exception): ...

    parts: dict[str, dict[str, Any]] = {
        "": {},
        ".client": {"build_client_from_env": lambda: made},
        ".form_letter_facts": {"responsible_attorney": lambda _c, m: "Avery Quill" if m else None},
        ".server": {"_attach_captions_to_list": lambda _c, rows: [m.update(caption="c") for m in rows["value"]]},
        ".matter_resolution": {"SearchFailed": SearchFailed, "MAX_NAME_CONTACTS": 9}
        | {
            "contacts_by_name": lambda _c, _w: [{"id": "c1"}],
            "_get": lambda *_a, **_k: [{"id": "3", "number": "INV-3"}],
        },
    }
    for name, held in parts.items():
        module = ModuleType(f"smokeball_connector{name}")
        module.__dict__.update(held)
        monkeypatch.setitem(sys.modules, module.__name__, module)
        if name:
            setattr(sys.modules["smokeball_connector"], name[1:], module)
    return made


def play(code: str, *args: str) -> Any:
    """A program as the seat runs it, and what it says; None when it broke."""
    out, was = io.StringIO(), sys.argv
    sys.argv = ["-c", *args]
    try:
        with contextlib.redirect_stdout(out), contextlib.suppress(SystemExit):
            exec(code, {"__name__": "__main__"})  # noqa: S102 - our own program, run as the seat runs it
    except Exception:  # noqa: BLE001 - a program that broke says nothing, whatever broke it
        return None
    finally:
        sys.argv = was
    return json.loads(out.getvalue().split("@@SEAT@@")[1])


def told(name: str, *args: str) -> Any:
    return play(scripts.PROGRAMS[name], *args)


SAME = {
    "cases": "seat_scripts.CASES_SCRIPT",
    "responsible_attorney": "seat_scripts.ATTORNEY_SCRIPT",
    "file_meta": "seat_scripts.META_SCRIPT",
    "files_meta": "seat_pull.FILES_META_SCRIPT",
    "page_readings": "seat_order.PAGES_SCRIPT",
    "library": "seat_scripts.LIBRARY_SCRIPT",
    "working_notes": "working_notes.SEAT",
    "make_folder": "matter_folders.MAKE_SCRIPT",
    "send_file": "seat_scripts.FILE_SCRIPT",
    "end_upload": "seat_scripts.END_SCRIPT",
}
CHANGED = {"send_version": "VERSION_SCRIPT", "begin_file": "BEGIN_FILE_SCRIPT", "begin_version": "BEGIN_VERSION_SCRIPT"}


@pytest.mark.parametrize("name", SAME)
def test_a_program_is_todays_to_the_byte(name: str) -> None:
    module, constant = SAME[name].split(".")
    assert scripts.PROGRAMS[name] == getattr(today(module), constant)


def test_only_three_programs_differ_and_only_as_said() -> None:
    assert set(scripts.PROGRAMS) - set(SAME) == set(CHANGED)
    for name, constant in CHANGED.items():
        old, new = (t.splitlines() for t in (getattr(today("seat_scripts"), constant), scripts.PROGRAMS[name]))
        added = [line.strip() for line in new if line.strip() not in {o.strip() for o in old}]
        assert bool(added) == (name == "send_version")  # the two begins only lose lines


def test_the_changed_writes_do_what_todays_do_and_a_broken_one_says_nothing(client: Client, tmp_path: Path) -> None:
    old, spool = today("seat_scripts"), tmp_path / "spool"
    args = {"begin_file": (M, "d", "", "a", "s"), "begin_version": (M, F, "v1", "d", "a", "s")}
    args["send_version"] = (M, F, "v1", "d", "a", str(spool))
    for name, asked in args.items():
        spool.write_bytes(b"invented")
        said = told(name, *asked)
        spool.write_bytes(b"invented")
        assert said["ok"] and said == play(getattr(old, CHANGED[name]), *asked)
        assert spool.exists() == (name != "send_version")
        assert client.wrote[-1] == client.wrote[-2]
        client.fails = RuntimeError("the store closed the connection")
        spool.write_bytes(b"invented")
        assert told(name, *asked) is None  # it may have happened
        client.fails = None
    client.fails = RuntimeError("add_file_version: file 'x': its version changed; nothing sent")
    spool.write_bytes(b"invented")
    assert told("send_version", *args["send_version"]) == {"ok": False, "error": "version_refused"}
    assert not spool.exists()
    words = (REPO / "operator/connectors/smokeball/smokeball_connector/uploads.py").read_text()
    words = words.split("def begin_add_file_version(")[1].split("    def ")[0]  # each refusal there ends so, as we ask
    assert words.count("raise ") == 2 == len(re.findall(r'nothing sent"\)?\n', words))


def test_a_file_that_is_gone_is_told_from_one_that_could_not_be_read(
    client: Client, seat: real.RealSeat, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(seat, "connector", lambda *a: told(*a) or {"ok": False, "error": "no_payload"})
    assert seat.call("file_meta", matter_id=M, file_id=F)["version"] == "v1"
    assert seat.call("responsible_attorney", matter_id=M) == {"ok": True, "name": "Avery Quill"}
    assert seat.call("responsible_attorney", matter_id="none") == {"ok": True, "name": ""}
    client.fails = RuntimeError("no")
    for status, said in ((404, None), (500, "no_payload"), (429, "no_payload"), (403, "no_payload")):
        client.fails.status = status  # type: ignore[attr-defined]
        got = seat.call("file_meta", matter_id=M, file_id=F)
        assert got.get("error") == said and got.get("deleted", False) == (said is None)
