"""The result's form, base, folder, copies and reply, on invented work."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import replace
from pathlib import Path
from typing import Any

import pytest

from control import checklist as cl
from control import checklist_run as cr
from control import code_items
from control.ports import FileRow, Folder, Message, PortFailed, Ports, ReadBack
from control.tests.parts import prop
from control.tests.test_supervisor import docx

Call = Callable[[cr.Ctx, cl.Property], list[cr.Found]]
#: A row's name says nothing to a callable: any one will do.
ROW = replace(prop("any_row", "x"), not_verified_when=("empty_shelf", "code_cannot_settle", "no_readable_units"))


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


class Office:
    """The matter's live files and folders, and the mailbox."""

    def __init__(self) -> None:
        self.held: dict[str, tuple[FileRow, bytes]] = {}
        self.tree = [Folder("d1", "Letters", "", "Letters"), Folder("d2", "Sent", "d1", "Letters/Sent")]
        self.inbox: list[Message] = []

    def put(self, file_id: str, name: str, data: bytes, folder: str = "d1") -> None:
        self.held[file_id] = (FileRow(file_id, folder, name, len(data), "v1", "", ""), data)

    def files(self, _matter: str) -> list[FileRow]:
        return [row for row, _ in self.held.values()]

    def folders(self, _matter: str) -> list[Folder]:
        return self.tree

    def read_back(self, file_id: str) -> ReadBack:
        row, data = self.held[file_id]
        return ReadBack(sha(data), len(data), row.folder_id)

    def incoming(self, conversation: str | None = None) -> list[Message]:
        """One conversation at a time, as the seat's own mailbox gives them (control/live/workspace.py)."""
        if not conversation:
            raise PortFailed("one_conversation_at_a_time")
        return [m for m in self.inbox if m.conversation_id == conversation]


class Desk:
    """One request's row home and the lead's result on it."""

    def __init__(self, home: Path) -> None:
        self.home, self.office = home, Office()
        self.row: dict[str, Any] = {
            "matter_id": "m1", "conversation_ids": ["c1"], "claimed_at": "2030-01-02T10:00:00Z", "request_id": "r1",
            "pack": "law_ca",
        }  # fmt: skip
        self.result: dict[str, Any] = {"form": "new_document", "message": "Boat letter is filed.", "files": []}
        self.built: dict[str, Any] = {"files": []}
        self.over: dict[str, Any] = {}
        self.lay("inputs/request/request.txt", "Please write to the yard about the boat.")

    def lay(self, rel: str, said: Any) -> Path:
        path = self.home / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        data = said if isinstance(said, bytes) else (said if isinstance(said, str) else json.dumps(said)).encode()
        path.write_bytes(data)
        return path

    def file(self, name: str, data: bytes, built: dict[str, Any] | None = None, **entry: Any) -> Path:
        path = self.lay(f"work/{name}", data)
        self.result["files"].append({"path": str(path), "name": name, "folder": {"id": "d1"}, **entry})
        self.built["files"].append({"name": name, "exhibit": False, **(built or {})})
        return path

    def exhibit(self, name: str, data: bytes, mark: str = "A") -> Path:
        return self.file(name, data, {"exhibit": True, "sha256": sha(data), "mark": mark})

    def ctx(self) -> cr.Ctx:
        self.lay("build.json", self.built)
        self.lay("result.json", self.result)
        office: Any = self.office
        none: Any = None
        return replace(cr.load_work(self.home, Ports(office, office, none, none), self.row), **self.over)

    def says(self, call: Call, row: cl.Property = ROW) -> list[cr.Found]:
        found = call(self.ctx(), row)
        assert found, "a row that says nothing is a fault"
        return found

    def ok(self, call: Call) -> bool:
        return {f.status for f in self.says(call)} == {"met"}

    def wrong(self, call: Call) -> list[str]:
        """The items that are broken."""
        return [f.item for f in self.says(call) if f.status == "broken"]


@pytest.fixture
def desk(tmp_path: Path) -> Desk:
    return Desk(tmp_path / "row")


def mail(at: str, ours: bool = False, n: str = "n1", **over: Any) -> Message:
    said = {f: "" for f in Message.__dataclass_fields__}
    said |= {"message_id": n, "conversation_id": "c1", "received_at": at, "ours": ours, "attachments": (), **over}
    return Message(**said)


# -- the thread ------------------------------------------------------------------------------------------------


def test_a_message_after_the_read_is_new(desk: Desk) -> None:
    desk.office.inbox = [mail("2030-01-02T09:00:00Z", n="old"), mail("2030-01-02T12:00:00+00:00")]
    assert desk.wrong(code_items.no_new_message) == ["n1"]
    desk.lay("thread/after-claim.json", {"messages": [{"received_at": "2030-01-02T12:00:00Z", "text": "And oars."}]})
    assert desk.ok(code_items.no_new_message)


def test_our_own_message_is_not_new_and_another_clock_is_the_same_time(desk: Desk) -> None:
    desk.office.inbox = [mail("2030-01-02T12:00:00Z", ours=True), mail("2030-01-02T04:30:00-05:00", n="n2")]
    assert desk.ok(code_items.no_new_message)
    desk.row["claimed_at"] = ""
    with pytest.raises(cr.Fault):
        code_items.no_new_message(desk.ctx(), ROW)


# -- form ------------------------------------------------------------------------------------------------------


def test_the_form_of_a_result(desk: Desk) -> None:
    desk.file("Boat letter.docx", docx("The boat is grey."))
    assert desk.ok(code_items.result_form)
    desk.result |= {"form": "poem", "message": " "}
    assert desk.wrong(code_items.result_form) == ["form", "message"]


def test_files_that_cannot_be_filed(desk: Desk) -> None:
    desk.file("Boat letter.docx", docx("The boat is grey.")).unlink()
    desk.file("Empty.docx", b"")
    desk.file("Else.docx", b"x")
    desk.result["files"][-1]["name"] = "empty.DOCX"
    outside = desk.home.parent / "Else.pdf"
    outside.write_bytes(b"x")
    desk.result["files"].append({"path": str(outside), "name": "Else.pdf"})
    assert desk.wrong(code_items.result_form) == ["Boat letter.docx", "Empty.docx", "empty.DOCX", "Else.pdf"]


def test_an_answer_names_no_files_and_papers_name_some(desk: Desk) -> None:
    assert desk.wrong(code_items.result_form) == ["files"]
    desk.result["form"] = "answer"
    assert desk.ok(code_items.result_form)
    desk.result["form"] = "acts"
    assert desk.wrong(code_items.result_form) == ["acts"]


def test_only_a_correction_has_no_reply(desk: Desk) -> None:
    desk.file("Boat letter.docx", docx("The boat is grey."))
    desk.row["origin"] = "correction"
    assert desk.wrong(code_items.result_form) == ["message"]
    desk.result["message"] = ""
    assert desk.ok(code_items.result_form) and desk.ok(code_items.reply_names_files)
    desk.row["origin"] = "request"
    assert desk.wrong(code_items.result_form) == ["message"]


def test_a_question_to_the_firm_goes_alone(desk: Desk) -> None:
    desk.result |= {"form": "answer", "message": "Which boat is it?", "asks_firm": True}
    assert desk.ok(code_items.result_form)
    desk.file("Boat letter.docx", docx("The boat is grey."))
    assert "asks_firm" in desk.wrong(code_items.result_form)


# -- a revision ------------------------------------------------------------------------------------------------


def test_a_revision_stands_on_the_live_copy(desk: Desk) -> None:
    was = docx("The boat is grey.")
    desk.office.put("f1", "Boat letter.docx", was)
    desk.file("Boat letter.docx", docx("The boat is blue."), revises="f1", base_sha256=sha(was))
    desk.result["form"] = "revision"
    assert desk.ok(code_items.revision_base)
    desk.office.put("f1", "Boat letter.docx", docx("The firm changed this."))
    assert desk.wrong(code_items.revision_base) == ["Boat letter.docx"]


def test_a_live_files_name_is_not_taken_by_a_new_file(desk: Desk) -> None:
    desk.office.put("f1", "BOAT letter.docx", docx("The boat is grey."))
    desk.file("Boat letter.docx", docx("The boat is blue."))
    assert desk.wrong(code_items.revision_base) == ["Boat letter.docx"]
    desk.lay("inputs/request/request.txt", "Please also give me a second copy of the letter.")
    desk.result["files"][0]["copy_asked"] = "give me a second copy"
    assert desk.ok(code_items.revision_base)


def test_a_revision_of_nothing_there_or_with_nothing_changed(desk: Desk) -> None:
    was = docx("The boat is grey.")
    desk.file("Gone.docx", was, revises="f9", base_sha256=sha(was))
    desk.office.put("f1", "Same.docx", was)
    desk.file("Same.docx", was, revises="f1", base_sha256=sha(was))
    assert desk.wrong(code_items.revision_base) == ["Gone.docx", "Same.docx"]


# -- what else changed -----------------------------------------------------------------------------------------

LETTER = ("The boat is grey.", "Two oars came with it.", "We ask for three oars.", "Thank you for your time.")


def sent_back(desk: Desk, *findings: dict[str, Any], was: tuple[str, ...] = LETTER) -> None:
    folder = desk.lay("sent/Boat letter.docx", docx(*was)).parent
    desk.over = {"sent": folder, "sent_back": tuple({"file": "Boat letter.docx", **f} for f in findings)}


def test_only_the_faulted_place_may_change(desk: Desk) -> None:
    sent_back(desk, {"place": "P1", "quote": "grey"})
    desk.file("Boat letter.docx", docx("The boat is blue.", *LETTER[1:]))
    assert desk.ok(code_items.changed_elsewhere)
    desk.lay("work/Boat letter.docx", docx("The boat is blue.", *LETTER[1:3], "Kind regards."))
    found = desk.says(code_items.changed_elsewhere)
    assert [(f.status, f.place) for f in found] == [("broken", "P4")]


def test_a_line_put_in_beside_the_fault_is_the_fix_and_one_elsewhere_is_not(desk: Desk) -> None:
    sent_back(desk, {"place": "P2"})
    desk.file("Boat letter.docx", docx(*LETTER[:2], "One is broken.", *LETTER[2:]))
    assert desk.ok(code_items.changed_elsewhere)
    desk.lay("work/Boat letter.docx", docx(*LETTER, "By the way, the sail is torn."))
    assert desk.wrong(code_items.changed_elsewhere) == ["Boat letter.docx"]


def test_a_finding_on_the_reply_opens_no_document_and_one_on_the_whole_work_opens_all(desk: Desk) -> None:
    sent_back(desk, {"file": "", "place": "reply"})
    desk.file("Boat letter.docx", docx("The boat is blue.", *LETTER[1:]))
    assert desk.wrong(code_items.changed_elsewhere) == ["Boat letter.docx"]
    sent_back(desk, {"file": "", "place": ""})
    assert desk.ok(code_items.changed_elsewhere)


def test_a_file_that_came_or_went_unasked(desk: Desk) -> None:
    sent_back(desk, {"place": "P1"})
    desk.file("Sail.pdf", b"%PDF-1.4 a sail")
    assert sorted(desk.wrong(code_items.changed_elsewhere)) == ["Boat letter.docx", "Sail.pdf"]


# -- where it goes ---------------------------------------------------------------------------------------------


def test_a_copy_of_a_live_file(desk: Desk) -> None:
    held = docx("The boat is grey.", "Two oars came with it.")
    desk.office.put("f1", "Letter to the yard.docx", held)
    desk.file("Boat letter.docx", held)
    desk.exhibit("Exhibit A.docx", held)
    assert desk.wrong(code_items.not_already_held) == ["Boat letter.docx"]


def test_a_copy_saved_again_is_told_by_its_words(desk: Desk) -> None:
    held = docx("The boat is grey.", "Two oars came with it.")
    desk.office.put("f1", "Letter to the yard.docx", held)
    desk.lay("case-files/files/f1 Letter to the yard.docx", held)
    desk.file("Boat letter.docx", docx("The boat is  grey.", "Two oars came with it.", settings="<x/>"))
    assert desk.wrong(code_items.not_already_held) == ["Boat letter.docx"]
    desk.lay("work/Boat letter.docx", docx("The boat is grey.", "Three oars came with it."))
    assert desk.ok(code_items.not_already_held)


def test_a_new_one_goes_where_the_earlier_one_is(desk: Desk) -> None:
    desk.office.put("f1", "Boat letter v1.docx", b"x", "d2")
    desk.file("Boat letter v2.docx", docx("The boat is grey."))
    assert desk.wrong(code_items.folder) == ["Boat letter v2.docx"]
    desk.result["files"][0]["folder"] = {"same_as": "f1"}
    assert desk.ok(code_items.folder)


def test_the_folder_the_thread_names_wins(desk: Desk) -> None:
    desk.office.put("f1", "Boat letter.docx", b"x", "d2")
    desk.file(
        "Boat letter 2.docx", docx("The boat is grey."), folder={"id": "d1", "asked": "put it under Letters please"}
    )
    assert desk.wrong(code_items.folder) == ["Boat letter 2.docx"]  # nobody said so
    desk.lay("inputs/request/request.txt", "Write to the yard, and put it under Letters, please.")
    assert desk.ok(code_items.folder)


@pytest.mark.parametrize(
    "said",
    [None, {"id": "d9"}, {"path": "Old/letters"}, {"path": " / "}, {"id": "d1", "path": "Letters"}, {"same_as": "f9"}],
)
def test_a_folder_that_is_not_one(desk: Desk, said: Any) -> None:
    desk.file("Boat letter.docx", docx("The boat is grey."), folder=said)
    assert desk.wrong(code_items.folder) == ["Boat letter.docx"]


def test_a_folder_not_there_yet_may_be_made(desk: Desk) -> None:
    desk.file("Boat letter.docx", docx("The boat is grey."), folder={"path": "Letters/Yard"})
    assert desk.ok(code_items.folder)


# -- the reply -------------------------------------------------------------------------------------------------


def test_the_reply_names_the_documents_and_counts_the_exhibits(desk: Desk) -> None:
    desk.file("Boat letter 3.docx", docx("The boat is grey."))
    for mark in "ABC":
        desk.exhibit(f"Exhibit {mark}.pdf", mark.encode(), mark)
    desk.result["message"] = "I filed Boat Letter 3 with its exhibits."
    assert desk.wrong(code_items.reply_names_files) == ["exhibits"]
    desk.result["message"] = "I filed Boat Letter 3 with three exhibits."
    assert desk.ok(code_items.reply_names_files)
    desk.result["message"] = "Boat Letter 3 is there, with Exhibit A, Exhibit B and Exhibit C."
    assert desk.ok(code_items.reply_names_files)
    desk.result["message"] = "The letter and its 3 exhibits are filed."
    assert desk.wrong(code_items.reply_names_files) == ["Boat letter 3.docx"]
