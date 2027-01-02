"""Every document class on the seat: the folder each is filed in, that none is run here, and a revision in place."""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support
from document_deliverables.coordinator import seat_task
from document_deliverables.support import document_delivery, row_home
from document_deliverables.seat.calls.seat_doorway import SeatDoorway
from document_deliverables.seat.calls import seat_calls, seat_notes, seat_scripts
from document_deliverables.support.tests.test_seat_task import TASK, REF, FakeSeat


def test_every_class_switched_on_has_the_drafting_work_kinds_folder_title() -> None:
    from tasks.drafting import folder  # the one home of the folder name, which the drafting kind also uses

    assert set(row_home.KIND_OF) == set(folder.TITLES)
    day = time.strptime("2026-12-06", "%Y-%m-%d")
    assert document_delivery.folder_name("depo_outline", TASK, day) == "Deposition Outline 12-06-26 (Operator ZZZZZZ)"


def test_a_switched_on_document_class_is_named_as_unbuilt() -> None:
    assert seat_task.unbuilt(
        ["memo", "revise_memo", "discovery_response", "medical_chronology", "negotiation_offers"]
    ) == [
        "memo",
        "revise_memo",
        "discovery_response",
    ]


#: The delivered document a revision's new version replaces.
DELIVERED = "Responses SI 1.docx"
REVISE = {
    "prior_task_id": "01HPPPPPPPPPPPPPPPPPPPPPPP",
    "folder_id": "fo-prior",
    "units": [{"file_id": "fi-si", "name": DELIVERED, "size": 9, "sha256": "as delivered", "set_type": ""}],
}


class _Revise(FakeSeat):
    """A revise task: its envelope carries the delivered set; the seat answers a pull by id and a new version."""

    def __init__(self, revise: dict[str, Any] | None = None) -> None:
        super().__init__()
        self.revise = revise or REVISE
        self.versioned: list[dict[str, Any]] = []
        self.filed_new: list[dict[str, Any]] = []
        #: A delivered file's bytes now, where the firm changed it since the revision read it (by file id).
        self.now: dict[str, str] = {}

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "pull_files":
            self.ops.append(op)
            for name in args["files"].values():
                (Path(args["dest"]) / name).write_bytes(revise_support.responses())  # a Word file as the firm has it
            return {"ok": True, "sha256": {fid: "sha-now" for fid in args["files"]}}
        if op == "read_sha":
            self.ops.append(op)
            return {"ok": True, "sha256": self.now.get(args["file_id"], "sha-now"), "folder_id": "fo-prior"}
        if op == "file_version":
            self.ops.append(op)
            data = Path(args["path"]).read_bytes()
            self.versioned.append({**args, "data": data})  # the bytes as filed: the spooled file is removed after
            got = {"ok": True, "folder_id": "fo-moved", "file_id": args["file_id"], "name": "SI renamed by staff.docx"}
            return {**got, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest()}
        got = super().__call__(op, args)
        if op == "envelope":
            got["task"]["revise"] = self.revise
            got["task"]["request_text"] = "Please shorten the objections to 2."
        if op == "file":
            self.filed_new.append(args)
        return got


def test_two_filed_copies_under_one_name_are_each_revised_in_place_by_their_own_id(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Like the drafting kind (revise/set_run.py, by unit): one thread, two deliveries of one set, both named
    the same (2026-12-06). Each is laid out under a name of its own and versioned by its own id; only names
    that still collide stop the run, before anything is fetched."""
    from document_deliverables.seat.calls import seat_revise

    twice = {
        **REVISE,
        "units": [
            {"file_id": "fi-first", "name": DELIVERED, "size": 9, "sha256": "a", "folder_id": "fo-1"},
            {"file_id": "fi-second", "name": DELIVERED, "size": 9, "sha256": "b", "folder_id": "fo-2"},
        ],
    }
    seat = _Revise(twice)
    delivered = seat_revise.lay_out_delivered(seat, {"task_id": TASK, "matter_id": "m-1", "revise": twice}, tmp_path)
    names = {fid: e["name"] for fid, e in delivered["files"].items()}
    assert names == {
        "fi-first": "Responses SI 1 (filed copy 1 of 2).docx",
        "fi-second": "Responses SI 1 (filed copy 2 of 2).docx",
    }
    assert sorted(p.name for p in (tmp_path / "delivered").iterdir()) == sorted(names.values())
    monkeypatch.setattr("document_deliverables.seat.calls.seat_doorway.read_kept", lambda *_a: b"revised")
    door = SeatDoorway(
        seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp_path, folder="unused", delivered=delivered
    )
    for i, name in enumerate(names.values()):
        door.perform(
            f"1:1:file:{i}:file_document:{i}", "file_document", "M-1", {"matter": "M-1", "name": name, "revises": name}
        )
    assert [v["file_id"] for v in seat.versioned] == ["fi-first", "fi-second"]
    clash = {"fi-1": DELIVERED, "fi-2": DELIVERED, "fi-3": "Responses SI 1 (filed copy 1 of 2).docx"}
    assert seat_revise.laid_names(clash) is None


def test_a_new_version_is_read_back_until_it_lands(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """Review fault A (2026-12-06): the new version materializes after the upload; one read at once saw the
    old bytes. It is read back with the filing's own tries and pause, and uploaded once."""
    import subprocess
    import sys
    import types

    import tasks.proof

    from document_deliverables.seat.calls import seat_calls

    # The read-back's tries and pause (tasks/proof/readback.py) without its seat client, which needs the tasks
    # venv: eight tries, as there, and no pause, so the test does not wait.
    readback = types.ModuleType("tasks.proof.readback")
    readback.READBACK_TRIES, readback.READBACK_PAUSE_SECONDS = 8, 0  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "tasks.proof.readback", readback)
    monkeypatch.setattr(tasks.proof, "readback", readback, raising=False)

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[4], log=lambda _line: None)
    doc = tmp_path / "Responses SI 1.docx"
    doc.write_bytes(b"revised")
    ours = hashlib.sha256(b"revised").hexdigest()
    reads = iter(["base", "base", "base", ours])  # before the upload, then twice still the old bytes, then ours
    sent: list[str] = []

    def connector(script: str, *args: str) -> dict[str, Any]:
        if script == seat_scripts.VERSION_SCRIPT:
            sent.append(args[1])
            return {"ok": True}
        return {"ok": True, "version": "v1", "folder_id": "fo-1", "name": doc.name, "deleted": False}

    monkeypatch.setattr(seat, "_connector", connector)
    monkeypatch.setattr(seat, "_remote_sha", lambda _m, _f: next(reads))
    monkeypatch.setattr(seat, "_root", lambda argv, stdin=b"": subprocess.CompletedProcess(argv, 0, b"", b""))
    got = seat("file_version", {"matter_id": "m-1", "file_id": "fi-si", "base_sha256": "base", "path": str(doc)})
    assert got["ok"] and got["sha256"] == ours and sent == ["fi-si"]


def test_the_root_files_a_delivery_or_a_question_puts_in_the_seats_tmp_are_removed_however_it_ends(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    from document_deliverables.seat.calls import seat_calls

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[4], log=lambda _line: None)
    ran: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        ran.append(argv)
        if "tasks.drafting.deliver_by_smd" in argv:
            return subprocess.CompletedProcess(argv, 1, b"", b"refused")  # the delivery fails
        if seat_notes.BROKER_SCRIPT in argv:  # the question succeeds
            return subprocess.CompletedProcess(argv, 0, b'@@SEAT@@{"ok": true, "reply": {"outcome": "sent"}}\n', b"")
        return subprocess.CompletedProcess(argv, 0, b'@@SEAT@@{"ok": true, "graph_id": "g-1"}\n', b"")

    monkeypatch.setattr(seat, "_root", root)
    assert not seat("deliver", {"task": TASK, "record": {"files": []}, "confirm": None})["ok"]
    assert seat("ask", {"task": TASK, "request_ref": REF, "text": "t", "approved_by": "w", "confirm": "d1"})["ok"]
    removed = [argv[-1] for argv in ran if argv[:2] == ["rm", "-f"]]
    assert removed[0] == f"/tmp/workrunner-record-{TASK}.json" and len(removed) == 2
    assert removed[1].startswith("/tmp/workrunner-note-")


def _note_seat(monkeypatch: pytest.MonkeyPatch, answers: list[dict[str, Any]]):
    """A RealSeat whose root shell answers the request index's Graph id and, for each broker call in turn,
    the next of ``answers`` (None: the seat brought nothing back); returns it and the broker requests."""
    import subprocess

    from document_deliverables.seat.calls import seat_calls

    seat = seat_calls.RealSeat("hermes-example", Path(__file__).resolve().parents[4], log=lambda _line: None)
    monkeypatch.setattr(seat, "_broker_socket", lambda: "/run/broker.sock")
    asked: list[dict[str, Any]] = []
    pending: list[bytes] = []
    left = list(answers)

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        if argv[:2] == ["sh", "-c"]:
            pending.append(stdin)  # the request placed in the seat's /tmp
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        if seat_notes.BROKER_SCRIPT in argv:
            asked.append(json.loads(pending.pop()))
            answer = left.pop(0)
            out = b"" if answer is None else b"@@SEAT@@" + json.dumps(answer).encode() + b"\n"
            return subprocess.CompletedProcess(argv, 0 if answer is not None else 255, out, b"")
        if argv[:2] == ["rm", "-f"]:
            return subprocess.CompletedProcess(argv, 0, b"", b"")
        return subprocess.CompletedProcess(argv, 0, b'@@SEAT@@{"ok": true, "graph_id": "g-7"}\n', b"")

    monkeypatch.setattr(seat, "_root", root)
    return seat, asked


ASK = {"task": TASK, "request_ref": REF, "text": "Which set?", "approved_by": "work runner, fixed question"}


def test_the_question_is_previewed_then_sent_by_the_broker_itself_with_no_wake(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The fixed question goes through ``note_preview`` (its digest) and ``note_send`` (the broker records
    the note and sends its words itself, once), never the old root command that left a wake for a model turn."""
    seat, asked = _note_seat(
        monkeypatch,
        [
            {"ok": True, "reply": {"ok": True, "accepted": True, "digest": "dg-1"}},
            {"ok": True, "reply": {"ok": True, "outcome": "sent", "task_id": "01NOTE", "located": True}},
        ],
    )
    assert seat("ask", {**ASK, "confirm": None}) == {"ok": True, "digest": "dg-1"}
    assert seat("ask", {**ASK, "confirm": "dg-1"}) == {"ok": True, "asked": "sent"}
    preview, send = asked
    assert preview == {
        "graph_message_id": "g-7",
        "text": "Which set?",
        "approved_by": ASK["approved_by"],
        "send": True,
        "action": "note_preview",
    }
    assert send["action"] == "note_send" and send["confirm"] == "dg-1" and send["recorded_by"] == "workrunner"
    assert send["graph_message_id"] == "g-7" and send["text"] == "Which set?"


@pytest.mark.parametrize(
    ("answer", "want"),
    [
        (
            {"ok": True, "reply": {"ok": True, "outcome": "already_sent", "task_id": "01N"}},
            {"ok": True, "asked": "already_sent"},
        ),
        (
            {"ok": True, "reply": {"ok": True, "outcome": "unknown", "task_id": "01N"}},
            {"ok": True, "asked": "unknown"},
        ),
        (
            {"ok": True, "reply": {"ok": True, "outcome": "refused", "code": "stale"}},
            {"ok": False, "error": "note_refused"},
        ),
        ({"ok": True, "reply": {"ok": True, "outcome": "failed"}}, {"ok": False, "error": "note_failed"}),
        (None, {"ok": False, "error": "no_answer"}),
    ],
)
def test_a_note_that_may_have_gone_counts_as_asked_and_one_that_did_not_never_does(
    monkeypatch: pytest.MonkeyPatch, answer: dict[str, Any] | None, want: dict[str, Any]
) -> None:
    """A note that went, went earlier, or may have gone (``unknown``: a post was attempted, never resent) is
    asked, so nobody asks the firm again in other words (review, 2026-12-12). One refused, failed before the
    post, or whose answer was lost is not: the task waits on SMD rather than on a firm never asked."""
    seat, _asked = _note_seat(monkeypatch, [answer])
    assert seat("ask", {**ASK, "confirm": "dg-1"}) == want


def test_a_preview_the_broker_did_not_accept_gives_no_digest(monkeypatch: pytest.MonkeyPatch) -> None:
    seat, _asked = _note_seat(monkeypatch, [{"ok": True, "reply": {"ok": True, "accepted": False, "reason": "x"}}])
    assert seat("ask", {**ASK, "confirm": None}) == {"ok": False, "error": "note_refused"}


def _exhibit_receipt() -> dict[str, Any]:
    """A filing's receipt as SeatDoorway.perform keeps it: a new version of the firm's delivered Exhibit 1."""
    return {
        "folder_id": "fo-prior",
        "file_id": "fi-exhibit-1",
        "name": "Exhibit 1 - Records.pdf",
        "bytes": 52000,
        "sha256": "e" * 64,
        "document": "Exhibit 1 - Records.pdf",
        "role": "exhibit",
        "echo": {"revises": "Exhibit 1 - Records.pdf", "role": "exhibit"},
    }


def test_a_revision_that_changed_only_an_exhibit_is_delivered_and_answered() -> None:
    """Review of #4446 (2026-12-08): "Add pages 1 to 2 of 101 Scene Photos to Exhibit 1" files only a new
    version of the exhibit. The record named no draft, so the task was never delivered and the firm never
    answered. A revision's record may name only new versions of delivered files; the delivery record step (deliver_by_smd
    ``parse_record``) accepts it for a revision alone (runners/tasks/tests/test_drafting_deliver_exhibit_revision.py)."""
    seat = FakeSeat()
    seen: list[dict[str, Any]] = []

    def recording(op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "deliver":
            seen.append(args["record"])
        return seat(op, args)

    assert document_delivery.deliver(recording, TASK, {"0": _exhibit_receipt()}, "fo-prior") == "delivered"
    assert seat.ops == ["stop", "deliver:dry", "deliver:confirm"]  # stopped once, recorded, one reply
    assert seen[0]["files"] == [
        {"file_id": "fi-exhibit-1", "name": "Exhibit 1 - Records.pdf", "bytes": 52000, "sha256": "e" * 64,
         "role": "exhibit", "revises": "Exhibit 1 - Records.pdf"}
    ]  # fmt: skip


def test_a_first_draft_with_no_draft_filed_is_still_refused_before_anything_is_stopped() -> None:
    seat = FakeSeat()
    assert document_delivery.deliver(seat, TASK, {"0": _exhibit_receipt()}) == "deliver_no_draft"
    assert seat.ops == []
    new_file = {**_exhibit_receipt(), "echo": {"role": "exhibit"}}  # a revision's new file, no version of one
    assert document_delivery.deliver(seat, TASK, {"0": new_file}, "fo-prior") == "deliver_no_draft" and seat.ops == []


#: Two deliveries in one thread: the set (folder fo-set) and a later one that filed an exhibit (fo-later).
THREAD = {
    "prior_task_id": "01HLATERLATERLATERLATERLAT",
    "folder_id": "fo-later",
    "units": [{"file_id": "fi-si", "name": DELIVERED, "size": 9, "sha256": "s", "set_type": "",
               "prior_task_id": "01HSETSETSETSETSETSETSETSE", "folder_id": "fo-set"}],
    "files": [{"file_id": "fi-ex", "name": "Exhibit A - RECORDS.pdf", "size": 9, "sha256": "e", "role": "exhibit",
               "prior_task_id": "01HLATERLATERLATERLATERLAT", "folder_id": "fo-later"}],
}  # fmt: skip


def _door(tmp: Path, seat: _Revise, monkeypatch: pytest.MonkeyPatch) -> Any:
    from document_deliverables.seat.calls import seat_revise

    delivered = seat_revise.lay_out_delivered(seat, {"task_id": TASK, "matter_id": "m-1", "revise": seat.revise}, tmp)
    monkeypatch.setattr("document_deliverables.seat.calls.seat_doorway.read_kept", lambda *_a: b"%PDF new exhibit")
    return SeatDoorway(
        seat=seat, matter="M-1", matter_id="m-1", folders={}, home=tmp, folder="unused", delivered=delivered
    )


def test_each_delivered_file_says_its_delivery_and_a_new_exhibit_goes_in_its_sets_folder(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #4446 (2026-12-08): a new exhibit went into the newest delivery's folder, not its set's. The
    kind is told each delivered file's delivery (the ``deliveries`` read: its labels are its own delivery's)
    and names the set a new exhibit belongs to (``beside``); it is filed in that set's folder."""
    seat = _Revise(THREAD)
    door = _door(tmp_path, seat, monkeypatch)
    assert door.read("deliveries", {"matter": "M-1"}) == {
        DELIVERED: {"delivery": "01HSETSETSETSETSETSETSETSE", "role": "draft"},
        "Exhibit A - RECORDS.pdf": {"delivery": "01HLATERLATERLATERLATERLAT", "role": "exhibit"},
    }
    payload = {"matter": "M-1", "name": "Exhibit B - Scene Photos.pdf", "role": "exhibit", "beside": DELIVERED}
    got = door.perform("1:1:file:0:file_document:0", "file_document", "M-1", payload)
    assert seat.filed_new[0]["folder_id"] == "fo-set"
    assert door.read_back("1:1:file:0:file_document:0", got) == {
        "name": "Exhibit B - Scene Photos.pdf", "sha256": got["sha256"], "size": got["bytes"], "matter": "M-1",
        "role": "exhibit", "beside": DELIVERED,
    }  # fmt: skip
    other = {**payload, "name": "Notes.pdf", "beside": "not delivered.docx"}
    door.perform("1:1:file:1:file_document:1", "file_document", "M-1", other)
    assert seat.filed_new[1]["folder_id"] == "fo-later"  # a set it cannot name: the revision's own folder


def test_a_version_this_task_filed_whose_receipt_was_cut_short_is_never_the_firms_change(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Review of #4446 (2026-12-08): a sitting killed after a new version landed and before its receipt left
    only the intent. The file then held our bytes, and the check before filing called it the firm's change."""
    seat = _Revise(THREAD)
    door = _door(tmp_path, seat, monkeypatch)
    intent = {"in_flight": True, "document": DELIVERED, "sha256": "ours", "bytes": 9, "version_of": "fi-si"}
    (tmp_path / "filed.json").write_text(json.dumps({"1:1:file:0:file_document:0": intent}))
    seat.now["fi-si"] = "ours"
    assert door.delivered_unchanged([DELIVERED]) == {"changed": [], "unknown": []}
    seat.now["fi-si"] = "the firm's"
    assert door.delivered_unchanged([DELIVERED]) == {"changed": [DELIVERED], "unknown": []}


def test_the_delivery_record_asks_for_the_email_unless_told_not_to(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """op_deliver's ``notify`` defaults on: every caller before this one is unchanged."""
    seat = seat_calls.RealSeat(
        "hermes-example", Path(__file__).resolve().parents[4], log=lambda _line: None, scratch=tmp_path / "rb"
    )
    argvs: list[list[str]] = []

    def root(argv: list[str], stdin: bytes = b"") -> subprocess.CompletedProcess[bytes]:
        argvs.append(argv)
        return subprocess.CompletedProcess(argv, 0, b'{"digest": "d1"}', b"")

    monkeypatch.setattr(seat, "_root", root)
    seat("deliver", {"task": TASK, "record": {"folder_id": "f"}, "confirm": None})
    seat("deliver", {"task": TASK, "record": {"folder_id": "f"}, "confirm": None, "notify": False})
    runs = [a for a in argvs if "tasks.drafting.deliver_by_smd" in a]
    assert "--notify" in runs[0] and "--notify" not in runs[1]
