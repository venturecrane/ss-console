"""An email attachment larger than one seat console answer still reaches the lead's folder, read in pieces by
byte offset and checked against the file's own sha256 (seat_answers ``_pieces``, workspace_broker/firm_answer.py
``file``). The seat is the broker's own verb over a fake mailbox, its argv mapped as tasks.handed_seat maps it;
no seat, workspace or mailbox is reached. Every name, id and byte is invented."""

from __future__ import annotations

import hashlib
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from document_deliverables.support import row_tools
from document_deliverables.seat.calls.seat_answers import AnswerOps
from document_deliverables.support.tests.test_row_tools import ROW, Seat, _home, _msg
from workspace_broker import firm_answer, msgraph_reply_files

MIB = 1024 * 1024
MESSAGE = "AAMkINVENTEDREPLY0001="


def _bytes(size: int, seed: int) -> bytes:
    return bytes((i * 7 + seed) % 251 for i in range(size))


class Mailbox:
    """One message's file attachments; ``changes``: the bytes the mailbox gives on each later read, if any."""

    def __init__(self, files: dict[str, tuple[str, bytes]]) -> None:
        self.files = files
        self.reads: list[str] = []
        self.changes: dict[str, bytes] = {}
        self.fail_after: int | None = None

    def listed(self, _ops: Any, gid: str) -> list[dict[str, Any]]:
        if gid != MESSAGE:
            return []
        return [{"attachment_id": a, "name": n, "content_type": "application/pdf", "size": len(b), "inline": False}
                for a, (n, b) in self.files.items()]  # fmt: skip

    def raw(self, _ops: Any, path: str) -> bytes:
        aid = path.split("/attachments/", 1)[1].split("/", 1)[0]
        if self.fail_after is not None and len(self.reads) >= self.fail_after:
            raise OSError("the mailbox did not answer")
        self.reads.append(aid)
        if len(self.reads) > 1 and aid in self.changes:
            return self.changes[aid]
        return self.files[aid][1]


class Answers(AnswerOps):
    """The workspace's answer reads against the broker verb: argv as handed_seat maps it, a broker refusal or a
    raised read as the code the seat prints."""

    layout: dict[str, str] = {}

    def __init__(self, box: Mailbox) -> None:
        self.box, self.calls = box, []
        ops = SimpleNamespace(_mail_path=lambda *parts: "/me/" + "/".join(parts))
        self.broker = SimpleNamespace(msgraph=ops)

    def _answers(self, *args: str) -> dict[str, Any]:
        self.calls.append(args)
        verb, gid, aid, *rest = args
        assert verb == "answer-file"
        ask: dict[str, Any] = {"graph_message_id": gid, "attachment_id": aid}
        if rest:
            ask["offset"] = int(rest[0])
        try:
            return firm_answer.verb(self.broker, "firm_answer_file", ask, 1, 0)  # type: ignore[arg-type]
        except OSError:
            return {"ok": False, "error": "broker_unreachable"}


@pytest.fixture
def mailbox(monkeypatch: pytest.MonkeyPatch):
    def make(files: dict[str, tuple[str, bytes]]) -> Mailbox:
        box = Mailbox(files)
        monkeypatch.setattr(firm_answer, "attachments", box.listed)
        monkeypatch.setattr(msgraph_reply_files, "_raw_get", box.raw)
        return box

    return make


def test_a_9_mib_attachment_reaches_the_folder_in_pieces_with_its_sha256_checked(tmp_path: Path, mailbox) -> None:
    """FALSIFIER: refuse a file over one answer (the 8 MiB bound alone) and the lead's folder never gets it."""
    data = _bytes(9 * MIB, 1)
    seat = Answers(mailbox({"A1": ("Invented scan.pdf", data)}))
    dest = tmp_path / "scan.pdf"
    got = seat.op_answer_file(MESSAGE, "A1", str(dest))
    assert got == {"ok": True, "name": "Invented scan.pdf", "sha256": hashlib.sha256(data).hexdigest(),
                   "bytes": len(data)}  # fmt: skip
    assert dest.read_bytes() == data
    assert seat.calls == [("answer-file", MESSAGE, "A1"), ("answer-file", MESSAGE, "A1", "0"),
                          ("answer-file", MESSAGE, "A1", str(8 * MIB))]  # fmt: skip


def test_a_7_mib_attachment_comes_whole_in_one_answer_as_before(tmp_path: Path, mailbox) -> None:
    data = _bytes(7 * MIB, 2)
    seat = Answers(mailbox({"A1": ("Invented letter.pdf", data)}))
    dest = tmp_path / "letter.pdf"
    assert seat.op_answer_file(MESSAGE, "A1", str(dest))["ok"]
    assert dest.read_bytes() == data and seat.calls == [("answer-file", MESSAGE, "A1")]


def test_one_exactly_at_the_bound_is_whole_and_one_byte_over_is_two_pieces(tmp_path: Path, mailbox) -> None:
    """A variation the fix was not built from: the edge either side of one answer's bound."""
    at, over = _bytes(firm_answer.MAX_FILE_BYTES, 3), _bytes(firm_answer.MAX_FILE_BYTES + 1, 4)
    seat = Answers(mailbox({"AT": ("at.pdf", at), "OVER": ("over.pdf", over)}))
    assert seat.op_answer_file(MESSAGE, "AT", str(tmp_path / "at.pdf"))["ok"]
    assert seat.op_answer_file(MESSAGE, "OVER", str(tmp_path / "over.pdf"))["ok"]
    assert (tmp_path / "at.pdf").read_bytes() == at and (tmp_path / "over.pdf").read_bytes() == over
    assert [c[2:] for c in seat.calls] == [("AT",), ("OVER",), ("OVER", "0"), ("OVER", str(8 * MIB))]


def test_two_large_attachments_on_one_email_both_reach_the_leads_thread_folder(tmp_path: Path, mailbox, capsys) -> None:
    """A variation the fix was not built from: two large files on one reply, one of exactly two whole pieces, laid
    out by the lead's own ``thread`` read with nothing named as not fetched."""
    one, two = _bytes(9 * MIB + 5, 5), _bytes(2 * firm_answer.MAX_FILE_BYTES, 6)
    answers = Answers(mailbox({"A1": ("Invented one.pdf", one), "A2": ("Invented two.pdf", two)}))
    listed = answers.box.listed(None, MESSAGE)
    reply = {**_msg("two@firm-invented.law"), "graph_message_id": MESSAGE, "attachments": listed}

    class Through(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            return answers.op_answer_file(**args) if op == "answer_file" else super().__call__(op, args)

    home = _home(tmp_path)
    assert row_tools.run("thread", Through([reply], sent=[]), home, ROW, []) == "1"
    assert "FILE NOT FETCHED" not in capsys.readouterr().out
    files = home / "thread" / "files"
    assert (files / f"{MESSAGE[-12:]}-Invented one.pdf").read_bytes() == one
    assert (files / f"{MESSAGE[-12:]}-Invented two.pdf").read_bytes() == two


def test_a_large_fetch_that_fails_is_named_to_the_lead_by_name_size_and_code(tmp_path: Path, mailbox, capsys) -> None:
    """FALSIFIER: write what pieces arrived, or say nothing, and the lead works from a file it does not have."""
    big, huge = _bytes(9 * MIB, 7), _bytes(firm_answer.MAX_ATTACHMENT_BYTES + 1, 8)
    answers = Answers(mailbox({"A1": ("Invented big.pdf", big), "A2": ("Invented huge.pdf", huge)}))
    answers.box.fail_after = 1  # A1's first piece is read; then the mailbox stops answering
    reply = {**_msg("two@firm-invented.law"), "graph_message_id": MESSAGE,
             "attachments": answers.box.listed(None, MESSAGE)}  # fmt: skip

    class Through(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            return answers.op_answer_file(**args) if op == "answer_file" else super().__call__(op, args)

    home = _home(tmp_path)
    row_tools.run("thread", Through([reply], sent=[]), home, ROW, [])
    out = capsys.readouterr().out.splitlines()
    assert f"FILE NOT FETCHED Invented big.pdf {len(big)} bytes broker_unreachable" in out
    assert f"FILE NOT FETCHED Invented huge.pdf {len(huge)} bytes file_too_large" in out
    assert not list((home / "thread" / "files").iterdir())  # no half file in the lead's folder


def test_a_file_that_changes_between_pieces_is_never_joined(tmp_path: Path, mailbox) -> None:
    data = _bytes(9 * MIB, 9)
    box = mailbox({"A1": ("Invented scan.pdf", data)})
    box.changes["A1"] = _bytes(9 * MIB, 10)  # every read after the first gives other bytes of the same size
    dest = tmp_path / "scan.pdf"
    assert Answers(box).op_answer_file(MESSAGE, "A1", str(dest)) == {"ok": False, "error": "file_unreadable"}
    assert not dest.exists()


def test_the_broker_refuses_a_bad_offset_and_an_old_whole_ask_over_the_bound(mailbox) -> None:
    box = mailbox({"A1": ("Invented scan.pdf", _bytes(9 * MIB, 11))})
    broker = SimpleNamespace(msgraph=SimpleNamespace(_mail_path=lambda *p: "/me/" + "/".join(p)))
    ask = {"graph_message_id": MESSAGE, "attachment_id": "A1"}
    assert firm_answer.verb(broker, "firm_answer_file", ask, 1, 0) == {"ok": False, "error": "file_in_pieces"}  # type: ignore[arg-type]
    for bad in (-1, "0", 10 * MIB):
        got = firm_answer.verb(broker, "firm_answer_file", {**ask, "offset": bad}, 1, 0)  # type: ignore[arg-type]
        assert got == {"ok": False, "error": "bad_offset"}
    assert box.reads == ["A1"]  # only the offset past the end read the mailbox: a malformed one is refused first


def test_a_write_cut_short_leaves_no_file_under_the_fetched_name(tmp_path: Path, mailbox, monkeypatch) -> None:
    """FALSIFIER: write the bytes straight to the name and a killed write leaves a short file that the lead's next
    ``thread`` takes as fetched."""
    from document_deliverables.seat.calls import seat_answers

    data = _bytes(9 * MIB, 12)
    seat = Answers(mailbox({"A1": ("Invented scan.pdf", data)}))
    dest = tmp_path / "scan.pdf"

    def killed(_src: Any, _dst: Any) -> None:
        raise OSError("killed before the rename")

    monkeypatch.setattr(seat_answers.os, "replace", killed)
    with pytest.raises(OSError):
        seat.op_answer_file(MESSAGE, "A1", str(dest))
    assert not dest.exists() and (tmp_path / "scan.pdf.part").exists()
    monkeypatch.undo()
    monkeypatch.setattr(firm_answer, "attachments", seat.box.listed)
    monkeypatch.setattr(msgraph_reply_files, "_raw_get", seat.box.raw)
    assert seat.op_answer_file(MESSAGE, "A1", str(dest))["ok"]  # the next fetch writes it whole
    assert dest.read_bytes() == data and not (tmp_path / "scan.pdf.part").exists()


def test_a_part_file_left_in_the_leads_folder_is_fetched_again(tmp_path: Path, mailbox, capsys) -> None:
    data = _bytes(9 * MIB, 13)
    answers = Answers(mailbox({"A1": ("Invented scan.pdf", data)}))
    reply = {**_msg("two@firm-invented.law"), "graph_message_id": MESSAGE,
             "attachments": answers.box.listed(None, MESSAGE)}  # fmt: skip
    told: list[str] = []

    class Through(Seat):
        def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
            if op == "answer_file":
                told.append(capsys.readouterr().out)  # what the lead had been shown when the fetch began
                return answers.op_answer_file(**args)
            return super().__call__(op, args)

    home = _home(tmp_path)
    files = home / "thread" / "files"
    files.mkdir(parents=True)
    dest = files / f"{MESSAGE[-12:]}-Invented scan.pdf"
    (files / (dest.name + ".part")).write_bytes(data[:100])  # a fetch killed mid-write
    row_tools.run("thread", Through([reply], sent=[]), home, ROW, [])
    assert dest.read_bytes() == data
    # Every MESSAGE line was printed before the slow fetch began.
    assert told and all(f"MESSAGE {m}" in told[0] for m in ("g-req", "g-hand", MESSAGE))
