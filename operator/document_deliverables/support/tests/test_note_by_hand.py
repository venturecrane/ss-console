"""A hand note from a workspace (note_by_hand.py) and the seat ops it takes (seat_notes.py): the dry run is
the broker's preview, printed as the seat command prints it; the live run is ``note_send``; a lost answer
is asked again and converges; a filed document's words are read from the bytes that were hashed."""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import types
from contextlib import contextmanager
from pathlib import Path
from typing import Any

import pytest

from document_deliverables.support import note_by_hand
from document_deliverables.seat.calls import seat_notes

GRAPH = "AAMkREQUESTEMAIL000001="
PREVIEW = {
    "ok": True,
    "accepted": True,
    "mode": "reply",
    "sender": "colleague@firm.example",
    "cc": ["office@firm.example"],
    "subject": "Vasic rep letter",
    "received_at": "2026-12-08T17:00:00Z",
    "text": "The rep letter is filed.\n",
    "digest": "d" * 64,
    "task_id": "",
    "sent": None,
    "hand_filing": None,
}


class FakeSeat:
    """The seat ops, answered from ``answers`` (op -> list of answers, taken in turn); every call kept."""

    def __init__(self, **answers: list[dict[str, Any]]) -> None:
        self.answers = answers
        self.calls: list[tuple[str, dict[str, Any]]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        return self.answers[op].pop(0)


def _run(tmp_path: Path, seat: FakeSeat, *argv: str) -> int:
    words = tmp_path / "words.txt"
    words.write_text("The rep letter is filed.\n", encoding="utf-8")
    base = ["--seat-app", "hermes-firm", "--text-file", str(words), "--approved-by", "smd"]
    return note_by_hand.main([*argv, *base], call=seat)


def test_the_dry_run_prints_the_preview_and_records_nothing(tmp_path: Path, capsys) -> None:
    seat = FakeSeat(note_preview=[{"ok": True, "reply": PREVIEW}])
    assert _run(tmp_path, seat, GRAPH, "--dry-run") == 0
    out = capsys.readouterr().out
    assert "Cc: office@firm.example" in out and f"digest: {'d' * 64}" in out and "Nothing was recorded" in out
    assert [op for op, _ in seat.calls] == ["note_preview"]


def test_a_thread_waiting_on_a_hand_filing_is_shown_not_refused_in_the_dry_run(tmp_path: Path, capsys) -> None:
    wait = {"task_id": "01HAND", "why": "this thread's drafting task 01HAND was stopped by SMD"}
    seat = FakeSeat(note_preview=[{"ok": True, "reply": {**PREVIEW, "hand_filing": wait}}])
    assert _run(tmp_path, seat, GRAPH, "--dry-run") == 0
    assert "FILING NOT RECORDED YET" in capsys.readouterr().out


def test_the_live_run_sends_through_note_send_with_the_digest(tmp_path: Path, capsys) -> None:
    sent = {"ok": True, "outcome": "sent", "task_id": "01NOTE", "located": True}
    seat = FakeSeat(note_send=[{"ok": True, "reply": sent}])
    assert _run(tmp_path, seat, GRAPH, "--confirm", "d" * 64) == 0
    [(op, args)] = seat.calls
    assert op == "note_send" and args["request"]["confirm"] == "d" * 64 and args["request"]["graph_message_id"] == GRAPH
    assert "note task 01NOTE: sent (found in Sent Items)" in capsys.readouterr().out


def test_a_lost_answer_is_asked_again_and_converges(tmp_path: Path, capsys) -> None:
    already = {"ok": True, "outcome": "already_sent", "task_id": "01NOTE"}
    seat = FakeSeat(note_send=[{"ok": False, "error": "no_answer"}, {"ok": True, "reply": already}])
    assert _run(tmp_path, seat, GRAPH, "--confirm", "d" * 64) == 1
    assert _run(tmp_path, seat, GRAPH, "--confirm", "d" * 64) == 0
    assert "already sent" in capsys.readouterr().out


@pytest.mark.parametrize("error", ["broker_unreachable", "TimeoutExpired", "request_not_placed", None])
def test_any_seat_answer_that_is_not_the_brokers_is_no_answer_never_refused(tmp_path: Path, error, capsys) -> None:
    """FALSIFIER (review fix 1): treat only ``no_answer`` as a lost answer, and a send whose answer was lost
    to a timeout or a cut-off line is reported REFUSED (exit 2), inviting a second note in other words."""
    seat = FakeSeat(note_send=[{"ok": False, "error": error}])
    assert _run(tmp_path, seat, GRAPH, "--confirm", "d" * 64) == 1
    err = capsys.readouterr()
    assert "REFUSED" not in err.err and "run it again with the same words and digest" in err.out


def test_a_refusal_the_broker_returned_is_refused(tmp_path: Path) -> None:
    seat = FakeSeat(note_send=[{"ok": True, "reply": {"ok": False, "error": "forbidden", "message": "root only"}}])
    assert _run(tmp_path, seat, GRAPH, "--confirm", "d" * 64) == 2


@pytest.mark.parametrize("outcome,code", [("refused", 2), ("unknown", 1), ("failed", 1)])
def test_each_other_ending_has_its_exit(tmp_path: Path, outcome: str, code: int) -> None:
    seat = FakeSeat(note_send=[{"ok": True, "reply": {"ok": True, "outcome": outcome, "task_id": "", "why": "x"}}])
    assert _run(tmp_path, seat, GRAPH, "--confirm", "d" * 64) == code


def test_a_new_email_looks_up_its_numbers_on_the_seat_unless_plain(tmp_path: Path) -> None:
    scan = {"ok": True, "reply": {"ok": True, "accepted": True, "numbers": ["900417", "2026"]}}
    found = {"ok": True, "matters": [{"number": "900417", "found": True, "name": "Vasic v. Doe"}]}
    seat = FakeSeat(note_scan=[scan], note_matters=[found], note_preview=[{"ok": True, "reply": PREVIEW}])
    argv = ["--to", "admin@firm.example", "--subject", "Live", "--plain-number", "2026", "--dry-run"]
    assert _run(tmp_path, seat, *argv) == 0
    assert seat.calls[1] == ("note_matters", {"numbers": ["900417"]})
    req = seat.calls[2][1]["request"]
    assert req["matters"] == [{"number": "900417", "name": "Vasic v. Doe"}] and req["plain_numbers"] == ["2026"]


def test_a_number_that_is_not_a_matter_refuses(tmp_path: Path) -> None:
    scan = {"ok": True, "reply": {"ok": True, "accepted": True, "numbers": ["140"]}}
    seat = FakeSeat(note_scan=[scan], note_matters=[{"ok": True, "matters": [{"number": "140", "found": False}]}])
    assert _run(tmp_path, seat, "--to", "admin@firm.example", "--subject", "Live", "--dry-run") == 2


# -- the filed documents: words from the bytes that were hashed ------------------------------------


def test_a_filed_text_files_words_are_the_bytes_hashed(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: read the words with a second read of the path, and the file changed between the two reads
    hands the broker words of a file whose sha it never saw."""
    doc = tmp_path / "letter.txt"
    doc.write_bytes(b"Section 4127 applies.")
    monkeypatch.setattr(Path, "read_text", lambda *_a, **_k: "Section 9999 applies.")
    [got] = note_by_hand.filed_documents([str(doc)])
    assert got == {"sha256": hashlib.sha256(b"Section 4127 applies.").hexdigest(), "text": "Section 4127 applies."}


def test_a_filed_word_files_words_are_read_from_its_bytes(tmp_path: Path, monkeypatch) -> None:
    """FALSIFIER: hand the Word reader the path and it reads the file again."""
    seen: list[Any] = []
    fake = types.ModuleType("document_deliverables.matter_file.papers.word")
    fake.cells_once_docx_text = lambda src: seen.append(src) or "the words"  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "document_deliverables.matter_file.papers.word", fake)
    doc = tmp_path / "responses.docx"
    doc.write_bytes(b"PK word bytes")
    [got] = note_by_hand.filed_documents([str(doc)])
    assert seen == [b"PK word bytes"] and got["sha256"] == hashlib.sha256(b"PK word bytes").hexdigest()


def test_a_filed_file_of_another_kind_refuses(tmp_path: Path) -> None:
    doc = tmp_path / "photo.jpg"
    doc.write_bytes(b"x")
    with pytest.raises(note_by_hand.Refused):
        note_by_hand.filed_documents([str(doc)])


# -- the seat op: one JSON line to the broker's socket, as root, from a root-only file --------------


@contextmanager
def _broker(answer: dict[str, Any] | None):
    """A unix socket that answers one request with ``answer`` (None: closes without a word)."""
    folder = tempfile.mkdtemp(dir="/tmp", prefix="ns")
    path = os.path.join(folder, "b.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)
    got: list[dict[str, Any]] = []

    def serve() -> None:
        conn, _ = srv.accept()
        buf = b""
        while not buf.endswith(b"\n"):
            buf += conn.recv(65536)
        got.append(json.loads(buf))
        if answer is not None:
            conn.sendall(json.dumps(answer).encode() + b"\n")
        conn.close()

    t = threading.Thread(target=serve, daemon=True)
    t.start()
    try:
        yield path, got
    finally:
        srv.close()
        shutil.rmtree(folder, ignore_errors=True)


#: The task runner from this checkout, which the seat's tasks python has installed.
TASKS_ROOT = Path(__file__).resolve().parents[3] / "runners" / "tasks"
TASKS_PYTHON = "seat-jobs-python"  # stands for the seat layout's TASKS_PYTHON


def _here(argv: list[str]) -> subprocess.CompletedProcess[bytes]:
    """A seat command on this machine: the seat's pythons are this one, the task runner from this checkout
    on its path (so ``-I`` is dropped: it would ignore that path)."""
    if argv[0] in ("python3", TASKS_PYTHON):
        argv = [sys.executable, *[a for a in argv[1:] if a != "-I"]]
    env = {**os.environ, "PYTHONPATH": str(TASKS_ROOT)}
    return subprocess.run(argv, capture_output=True, timeout=30, check=False, env=env)  # noqa: S603 - the test's own python and fixed script


class LocalSeat(seat_notes.NoteOps):
    """The note ops with the seat's root shell replaced by this machine's python."""

    def __init__(self, sock: str) -> None:
        self.layout = {"TASKS_PYTHON": TASKS_PYTHON, "REQUESTS_DB": "/nonexistent"}
        self.sock = sock

    def _broker_socket(self) -> str:  # type: ignore[override]
        return self.sock

    def _root(self, argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        return _here(argv)

    @staticmethod
    def _payload(stdout: bytes) -> dict[str, Any]:
        text = stdout.decode()
        if "@@SEAT@@" not in text:
            return {"ok": False, "error": "no_payload"}
        return json.loads(text.split("@@SEAT@@", 1)[1].splitlines()[0])


def test_the_send_op_speaks_one_line_to_the_broker_and_returns_its_reply() -> None:
    reply = {"ok": True, "outcome": "sent", "task_id": "01NOTE"}
    with _broker(reply) as (path, got):
        seat = LocalSeat(path)
        seat._placed = _placed_here(seat)  # type: ignore[method-assign]
        out = seat.op_note_send({"graph_message_id": GRAPH, "text": "x", "confirm": "d"})
    assert out == {"ok": True, "reply": reply}
    assert got == [{"graph_message_id": GRAPH, "text": "x", "confirm": "d", "action": "note_send"}]


def test_a_broker_that_closes_without_a_word_is_no_answer_never_a_reply() -> None:
    with _broker(None) as (path, _got):
        seat = LocalSeat(path)
        seat._placed = _placed_here(seat)  # type: ignore[method-assign]
        assert seat.op_note_send({"text": "x"}) == {"ok": False, "error": "no_answer"}


def test_a_seat_connection_that_drops_mid_send_is_no_answer_never_raised() -> None:
    """FALSIFIER: pass the seat's bare "no payload" through, and the caller reads a refusal, not a lost
    answer to ask again."""
    seat = LocalSeat("/nonexistent.sock")
    seat._placed = _placed_here(seat)  # type: ignore[method-assign]
    seat._root = lambda argv, stdin=b"": subprocess.CompletedProcess(argv, 255, b"", b"")  # type: ignore[method-assign]
    assert seat.op_note_send({"text": "x"}) == {"ok": False, "error": "no_answer"}


@contextmanager
def _silent_broker():
    """A unix socket that takes the request and never answers (a broker busy reading the mailbox)."""
    folder = tempfile.mkdtemp(dir="/tmp", prefix="ns")
    path = os.path.join(folder, "b.sock")
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    srv.bind(path)
    srv.listen(1)
    held: list[socket.socket] = []
    t = threading.Thread(target=lambda: held.append(srv.accept()[0]), daemon=True)
    t.start()
    try:
        yield path
    finally:
        for conn in held:
            conn.close()
        srv.close()
        shutil.rmtree(folder, ignore_errors=True)


def _script(sock: str, timeout: str = "1") -> dict[str, Any]:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, dir="/tmp") as f:
        json.dump({"action": "note_send", "text": "x"}, f)
    try:
        done = _here([TASKS_PYTHON, "-I", "-c", seat_notes.BROKER_SCRIPT, sock, f.name, timeout])
    finally:
        os.unlink(f.name)
    return json.loads(done.stdout.decode().split("@@SEAT@@", 1)[1].splitlines()[0])


def test_a_broker_that_took_the_request_and_timed_out_is_no_answer_not_unreachable() -> None:
    """FALSIFIER (review fix 1): answer ``broker_unreachable`` for any socket error, and a send whose
    answer timed out after the request reached the broker reads as one that never reached it."""
    with _silent_broker() as path:
        got = _script(path)
    assert got == {"ok": False, "error": "no_answer", "why": "TimeoutError"}


def test_only_a_socket_that_will_not_connect_is_broker_unreachable() -> None:
    got = _script("/nonexistent-ns/b.sock")
    assert got["ok"] is False and got["error"] == "broker_unreachable"


def test_the_preview_op_asks_for_the_send_preview() -> None:
    with _broker({"ok": True, "accepted": True}) as (path, got):
        seat = LocalSeat(path)
        seat._placed = _placed_here(seat)  # type: ignore[method-assign]
        seat.op_note_preview({"text": "x"})
    assert got[0]["action"] == "note_preview" and got[0]["send"] is True


def test_the_script_speaks_no_other_verb() -> None:
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False, dir="/tmp") as f:
        json.dump({"action": "note_record"}, f)
    try:
        done = _here([TASKS_PYTHON, "-I", "-c", seat_notes.BROKER_SCRIPT, "/nonexistent.sock", f.name, "1"])
    finally:
        os.unlink(f.name)
    assert b'"not_a_note_verb"' in done.stdout


def _placed_here(seat: LocalSeat):
    """``_placed`` that writes the request where the script on this machine reads it."""

    @contextmanager
    def placed(path: str, data: bytes):
        local = Path(tempfile.mkdtemp(dir="/tmp")) / "req.json"
        local.write_bytes(data)
        real_root = seat._root

        def root(argv: list[str], stdin: bytes = b""):
            return real_root([str(local) if a == path else a for a in argv], stdin)

        seat._root = root  # type: ignore[method-assign]
        try:
            yield True
        finally:
            seat._root = real_root  # type: ignore[method-assign]
            shutil.rmtree(local.parent, ignore_errors=True)

    return placed


def test_the_send_op_runs_on_the_tasks_python_at_the_runners_socket() -> None:
    """The seat command is the task runner's python (its broker client) at the socket the runner names."""
    from tasks import seat_layout  # pyright: ignore[reportMissingImports] - the task runner, from this checkout

    seen: list[list[str]] = []
    seat = LocalSeat("unused")
    seat._broker_socket = lambda: seat_notes.NoteOps._broker_socket()  # type: ignore[method-assign]
    seat._placed = _placed_here(seat)  # type: ignore[method-assign]
    seat._root = lambda argv, stdin=b"": seen.append(argv) or subprocess.CompletedProcess(argv, 0, b"", b"")  # type: ignore[method-assign]
    seat.op_note_send({"text": "x"})
    [argv] = seen
    assert argv[:4] == [TASKS_PYTHON, "-I", "-c", seat_notes.BROKER_SCRIPT] and argv[4] == seat_layout.BROKER_SOCKET


def test_a_send_is_asked_once_and_the_reads_again_on_a_dropped_connection() -> None:
    from document_deliverables.seat.calls.seat_calls import READS, RealSeat

    assert "note_send" not in READS and {"note_preview", "note_scan", "note_recent", "note_matters"} <= READS
    assert all(hasattr(RealSeat, f"op_{op}") for op in ("note_preview", "note_send", "note_recent", "note_matters"))


def test_the_dry_run_says_the_live_run_would_be_refused(tmp_path: Path, capsys) -> None:
    held = {**PREVIEW, "filed": ["a" * 64], "filed_wait": "1 document(s) the note cites are not recorded as filed"}
    assert _run(tmp_path, FakeSeat(note_preview=[{"ok": True, "reply": held}]), GRAPH, "--dry-run") == 0
    assert "THE LIVE RUN WOULD BE REFUSED NOW: 1 document(s)" in capsys.readouterr().out


ROW_ID = "01JHANDOVER000000000000000"


def _correct(seat: FakeSeat, *files: str) -> int:
    named = [x for f in files for x in ("--file", f)]
    return note_by_hand.main(["--seat-app", "hermes-firm", "--corrected", ROW_ID, *named], call=seat)


def test_corrected_files_are_recorded_by_their_ids_and_the_copies_own_bytes(tmp_path: Path, capsys) -> None:
    copies = []
    for n in (1, 2):
        (tmp_path / f"{n} = final.docx").write_bytes(b"x" * n)
        copies.append({"file_id": f"F-{n}", "bytes": n, "sha256": hashlib.sha256(b"x" * n).hexdigest()})
    seat = FakeSeat(handover_correct=[{"ok": True, "recorded": 1}])
    assert _correct(seat, *(f"F-{n}={tmp_path}/{n} = final.docx" for n in (1, 2))) == 0
    assert seat.calls == [("handover_correct", {"owed_id": ROW_ID, "files": copies})]
    assert "1 corrected, 1 already recorded" in capsys.readouterr().out


def test_a_correction_refused_or_misnamed_says_why(tmp_path: Path, capsys) -> None:
    copy = tmp_path / "a.docx"
    copy.write_bytes(b"a")
    assert _correct(FakeSeat(handover_correct=[{"ok": False, "error": "unproven_on_matter"}]), f"F-1={copy}") == 2
    said = capsys.readouterr().err
    assert "not on the matter as this copy is, or could not be read there just now" in said and "run it again" in said
    for bad in ([], [str(copy)], [f"F-1={tmp_path}/none.docx"]):
        seat = FakeSeat()
        assert _correct(seat, *bad) == 2 and seat.calls == []
