"""The real seat with its ways out faked: no network, no ssh. Every value is invented.

What it asks is held against today's own door for the same call, while that is there; the programs it sends are run
here against an invented connector.
"""

from __future__ import annotations

import contextlib
import io
import json
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from eight.plumbing import CUT_OFF, NOTHING_SENT, OPS, UNREACHABLE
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

BROKER: dict[str, dict[str, Any]] = {
    "handover_row": {"owed_id": ROW},
    "handover_mail": {"owed_id": ROW},
    "handover_matter": {"owed_id": ROW, "number": "INV-0001", "id": M},
    "answer_thread": {"request_ref": "<a@example.test>", "since": "2026-01-05T10:00:00Z"},
}


@pytest.mark.parametrize("op", BROKER)
def test_the_brokers_calls_are_todays_to_the_letter(op: str, wire: Wire, seat: real.RealSeat) -> None:
    old = today().RealSeat(APP, REPO, log=lambda _line: None)
    assert old(op, BROKER[op]) == {"ok": True}
    theirs, wire.calls = wire.calls, []
    assert seat.call(op, **BROKER[op]) == {"ok": True}
    assert wire.calls == theirs
    assert all("smd-workspace-call:workspace:" in argv[-1] for argv, _i, _e in wire.calls)


def test_the_connectors_call_is_todays_to_the_letter(wire: Wire, seat: real.RealSeat) -> None:
    old, asked = today().RealSeat(APP, REPO, log=lambda _line: None), {"words": "Vale  v. Ash"}
    old("cases", asked)
    seat.call("cases", **asked)
    theirs, ours = wire.calls
    assert ours[:2] == theirs[:2] and "SMD_ACTOR" not in ours[2]  # it only reads, so it names no writer
    assert ours[2]["SMD_SEAT_CALL"].startswith("smd-workspace-call:workspace:") and ours[2]["SMD_SEAT_TIMEOUT"]


# -- tries -------------------------------------------------------------------------------------------------------------

READS = sorted(op for op, o in OPS.items() if o.read and op in real.WAYS)
SET = {"owed_id": ROW, "number": "1001", "id": M}


def given(op: str) -> dict[str, Any]:
    return {n: ROW if n == "owed_id" else "x" for n in OPS[op].args.split()}


@pytest.mark.parametrize("op", READS)
def test_a_read_waits_a_restart_out(op: str, wire: Wire, seat: real.RealSeat) -> None:
    wire.says = [done(code=255)] * 5 + [subprocess.TimeoutExpired("x", 1), done({"ok": True})]
    assert seat.call(op, **given(op)) == {"ok": True}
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
def test_the_write_is_asked_once_and_a_lost_answer_says_it_may_have_happened(
    say: Any, wire: Wire, seat: real.RealSeat
) -> None:
    wire.says = [say]
    code = seat.call("handover_matter", **SET)["error"]
    assert code not in NOTHING_SENT and code.partition(":")[0] in UNREACHABLE | CUT_OFF
    assert len(wire.lines()) == 1 and not wire.slept


@pytest.mark.parametrize(
    ("put", "code"),
    [
        (done(code=255), "seat_unreachable:nothing_placed"),
        (subprocess.TimeoutExpired("x", 1), "seat_unreachable:nothing_placed"),
        (done(b"@@SEAT@@NOT_PLACED", 1), "record_not_placed"),
    ],
)
def test_what_was_never_placed_was_never_sent(
    put: Any, code: str, wire: Wire, seat: real.RealSeat, monkeypatch: pytest.MonkeyPatch
) -> None:
    def run(argv: list[str], **kw: Any) -> Any:
        wire.calls.append((argv, b"", {}))
        if isinstance(put, BaseException):
            raise put  # and the taking away fails too, which hides nothing
        return put

    monkeypatch.setattr(subprocess, "run", run)
    assert seat.call("handover_matter", **SET)["error"] == code and code in NOTHING_SENT and not wire.lines()


def test_a_broker_not_up_is_the_seat_out_of_reach(wire: Wire, seat: real.RealSeat) -> None:
    wire.says = [done({"ok": False, "error": "broker_unreachable"}), done({"ok": True, "row": {}})]
    assert seat.call("handover_row", owed_id=ROW)["ok"]


@pytest.mark.parametrize(
    ("op", "args", "code"),
    [
        ("handover_row", {"owed_id": "../x"}, "bad_id"),
        ("handover_matter", {**SET, "owed_id": ""}, "bad_id"),
        ("answer_thread", {"request_ref": "r", "since": ""}, "bad_ref"),
        ("cases", {"words": "  "}, "bad_words"),
        ("cases", {"words": "x" * 121}, "bad_words"),
        ("page_readings", {"sha256": "x", "pages": [1]}, "bad_query"),
        ("firm_files", {"names": ["../secret"]}, "bad_query"),
    ],
)
def test_a_bad_question_never_leaves(op: str, args: dict[str, Any], code: str, wire: Wire, seat: real.RealSeat) -> None:
    assert seat.call(op, **args) == {"ok": False, "error": code} and not wire.calls


def test_a_misspelled_call_raises_and_every_other_is_answered(seat: real.RealSeat, wire: Wire) -> None:
    for op, args in (("handover_row", {}), ("handover_row", {"owed_id": ROW, "dry": True})):
        with pytest.raises(TypeError):
            seat.call(op, **args)
    assert all(op in real.WAYS or hasattr(reads, op) for op in OPS) and not wire.calls


# -- the programs, run against an invented connector -------------------------------------------------------------------


class Client:
    """The connector's client: what it holds."""

    held: dict[str, Any] = {
        f"/matters/{M}": {"clientIds": ["c1", None]},
        "/matters": {"value": [{"id": "1", "number": "INV-1"}, {"id": "1"}, {"id": "2", "title": "Two"}]},
    }

    def get(self, path: str, **_asked: Any) -> Any:
        return self.held.get(path)

    def request(self, verb: str, path: str) -> Any:
        assert (verb, path) == ("GET", f"/matters/{M}/documents/files/{F}")
        return {"name": "A", "fileExtension": ".docx", "isDeleted": False}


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
    "files_meta": "seat_pull.FILES_META_SCRIPT",
    "page_readings": "seat_order.PAGES_SCRIPT",
    "library": "seat_scripts.LIBRARY_SCRIPT",
    "working_notes": "working_notes.SEAT",
}


@pytest.mark.parametrize("name", SAME)
def test_a_program_is_todays_to_the_byte(name: str) -> None:
    module, constant = SAME[name].split(".")
    assert set(scripts.PROGRAMS) == set(SAME)
    assert scripts.PROGRAMS[name] == getattr(today(module), constant)


def test_what_the_connectors_programs_say(client: Client, seat: real.RealSeat, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(seat, "connector", lambda *a: told(*a) or {"ok": False, "error": "no_payload"})
    found = seat.call("cases", words="Vale")
    assert found["ok"] and [m["id"] for m in found["matters"]] == ["1", "2", "3"] and found["more"] is False
    assert seat.call("responsible_attorney", matter_id=M) == {"ok": True, "name": "Avery Quill"}
    assert seat.call("responsible_attorney", matter_id="none") == {"ok": True, "name": ""}
    (row,) = told("files_meta", M, F)["files"]
    assert (row["id"], row["file"]["name"], row["file"]["isDeleted"]) == (F, "A", False)
