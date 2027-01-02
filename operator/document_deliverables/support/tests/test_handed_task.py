"""The handed request claim's driver (handed_task ``run_task``) against a fake seat: every row goes to the workspace's
lead with its request laid out, and nothing is filed from the claim.

No seat, workspace or model is reached: every seat call goes to ``FakeSeat``, which answers as root's
``tasks.handed_seat`` would. Every value is invented; the delivered document is
``packs/law_ca/tests/revise_support.py``'s.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from document_deliverables.coordinator import limit
from document_deliverables.support import handed_task, handed_staged

OWED = "01JHANDOVER000000000000000"
NOTICE = "cover page\fThe deposition of the witness is set for March 4, 2025 at 10:00 a.m."
EMAIL = "When is the deposition? Also please change the answer to number 5 to say Yes."


class FakeSeat:
    def __init__(
        self, *, row_error: str = "", delivered: bool = False, matter: str = "m-1", mail: bool = True, words: str = ""
    ) -> None:
        self.ops: list[str] = []
        self.mail, self.words = mail, words
        self.row_error, self.with_delivered, self.matter = row_error, delivered, matter
        self.record: dict[str, Any] | None = None
        self.ended: str = ""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "handover_row":
            if self.row_error:
                return {"ok": False, "error": self.row_error}
            files = [{"file_id": "fi-0", "name": "Responses.docx", "role": "draft"}] if self.with_delivered else []
            row = {
                "id": OWED,
                "kind": "drafting_refused",
                "reason": "change_to_filed",
                "refusal_code": "prior_filed_by_smd",
                "request_ref": "<CA1@mail.firm.example>",
                "document_class": "",
                "matter_number": "M-1",
                "matter_id": self.matter,
                "envelope": {"request_text": self.words} if self.words else {},
                "delivered": files,
            }
            return {"ok": True, "row": row, "supports": ["message", "handover_matter", "already_answered"]}
        if op == "handover_mail":
            if not self.mail:
                return {"ok": False, "error": "request_not_found"}
            request = {"graph_message_id": "AAMkR", "sender": "a@firm.example", "received_at": "2031-03-04T10:00:00Z",
                       "subject": "Re: notice", "text": EMAIL}  # fmt: skip
            earlier = {**request, "graph_message_id": "AAMkE", "text": "The first ask in the thread."}
            return {"ok": True, "request": request, "thread": [earlier, request]}
        if op == "pull_matter":
            (Path(args["dest"]) / "fi-9 Notice.txt").write_text(NOTICE)
            return {"ok": True, "files": 1}
        if op == "pull_files":
            (Path(args["dest"]) / "Responses.docx").write_bytes(docs.responses())
            return {"ok": True, "sha256": {"fi-0": hashlib.sha256(docs.responses()).hexdigest()}}
        if op == "matter_attorney":
            return {"ok": True, "whose": {"key": "pat asker", "name": "Pat Asker", "source": "matter"}}
        if op == "rules":
            Path(args["dest"]).write_text("1. Use the firm's caption.\n")
            return {"ok": True}
        if op == "library":
            return {"ok": True, "base": 0, "examples": 0}
        if op == "file_version":
            data = Path(args["path"]).read_bytes()
            sha = hashlib.sha256(data).hexdigest()
            return {"ok": True, "folder_id": "fo-1", "file_id": args["file_id"], "name": "Responses.docx",
                    "bytes": len(data), "sha256": sha}  # fmt: skip
        if op == "handover_deliver":
            self.record = args["record"]
            return {"ok": True, "delivered": True, "already": False, "reply": "sent"}
        if op == "handover_end":
            self.ended = args["code"]
            return {"ok": True, "ended": True}
        return {"ok": False, "error": "no_such_op"}


def _run(tmp: Path, seat: FakeSeat) -> str:
    return handed_task.run_task(OWED, home_root=tmp / "workrunner", seat=seat)


ANSWER = {
    "outcome": "done",
    "form": "answer",
    "answer": [
        {
            "sentence": "The deposition is set for March 4, 2025 at 10:00 a.m.",
            "quote": "set for March 4, 2025 at 10:00 a.m.",
            "file": "Notice.txt",
            "page": 2,
        }
    ],
}
REVISION = {
    "outcome": "done",
    "form": "revision",
    "changes": [
        {"quote": "change the answer to number 5", "file": "Responses.docx", "target": "item:5", "part": "answer",
         "kind": "replace", "text": "Yes."}
    ],
}  # fmt: skip


WRITES = {"file", "file_version", "handover_deliver", "handover_end", "pull_matter"}


def test_a_row_goes_to_the_lead_with_its_request_laid_out_and_nothing_filed(tmp_path) -> None:
    """FALSIFIER: route a row to the walled runner and it pulls the matter and files from the claim."""
    seat = FakeSeat(delivered=True)
    assert _run(tmp_path, seat) == "to_monitor"
    assert not WRITES & set(seat.ops)
    home = tmp_path / "workrunner" / OWED
    assert (home / "matter").read_text() == "M-1"
    assert (home / "cap_usd").read_text().strip() == f"{limit.REQUEST_LIMIT_USD:.2f}"
    assert (home / "inputs" / "delivered" / "Responses.docx").read_bytes() == docs.responses()


@pytest.mark.parametrize(
    ("error", "end"), [("already_delivered", "already_delivered"), ("not_the_workspaces", "handover_not_ours")]
)
def test_a_row_closed_or_back_with_smd_is_left_alone(tmp_path, error, end) -> None:
    seat = FakeSeat(row_error=error)
    assert _run(tmp_path, seat) == end
    assert seat.ops == ["handover_row"]


def test_a_row_whose_result_is_staged_or_delivered_is_not_laid_out_again(tmp_path) -> None:
    home = tmp_path / "workrunner" / OWED
    (home / handed_staged.OUT).mkdir(parents=True)
    (home / handed_staged.OUT / handed_staged.STAGED_JSON).write_text("{}")
    seat = FakeSeat()
    assert _run(tmp_path, seat) == handed_staged.ENDING and seat.ops == []
    (home / "delivered.json").write_text(json.dumps({"owed_id": OWED}))
    assert _run(tmp_path, seat) == "already_delivered" and seat.ops == []


def test_the_request_and_its_thread_are_read_by_id_into_the_tasks_home(tmp_path) -> None:
    """Rows c and d carry no request words: the workspace reads the email and its thread from the mailbox."""
    seat = FakeSeat()
    assert _run(tmp_path, seat) == "to_monitor"
    request = tmp_path / "workrunner" / OWED / "inputs" / "request"
    assert EMAIL in (request / "request.txt").read_text()
    thread = (request / "thread.txt").read_text()
    assert thread.index("The first ask in the thread.") < thread.index(EMAIL)


def test_without_the_mailbox_the_seats_recorded_words_are_used_and_without_either_it_is_unreadable(tmp_path) -> None:
    """FALSIFIER: drop the mailbox read and every reply row's request is empty."""
    row = FakeSeat()("handover_row", {"owed_id": OWED})["row"]
    words = handed_task.lay_out(FakeSeat(mail=False, words=EMAIL), {**row, "envelope": {"request_text": EMAIL}},
                                 tmp_path / "a")  # fmt: skip
    assert words["ok"] and EMAIL in (tmp_path / "a" / "request" / "request.txt").read_text()
    bare = handed_task.lay_out(FakeSeat(mail=False), row, tmp_path / "b")
    assert not bare["ok"] and bare["error"] == "inputs_unreadable"


class _RulesSeat(FakeSeat):
    """FakeSeat, keeping each rules lookup it is asked for."""

    def __init__(self, **kw: Any) -> None:
        super().__init__(**kw)
        self.rules: list[dict[str, Any]] = []

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "rules":
            self.rules.append(dict(args))
        return super().__call__(op, args)


@pytest.mark.parametrize(
    ("envelope", "klass", "want"),
    [
        ({"work_kind": "drafting"}, "", {"kind": "", "every": True}),  # a drafting ask naming no listed document
        ({"work_kind": "drafting"}, "mediation_brief", {"kind": "mediation_brief"}),  # its class's, as before
        ({}, "", {"kind": "memo"}),  # a row of no kind of work and no class: as before
    ],
)
def test_a_class_less_drafting_row_is_given_no_kinds_rules(tmp_path, envelope, klass, want) -> None:
    """A drafting request naming none of the listed documents is laid out with the firm's rules, each under the kinds
    it is recorded for, never the memo's as if it were one; the lead names its kind (row_tools library). FALSIFIER:
    the old fallback, "memo", gives it the firm's memo rules."""
    seat = _RulesSeat()
    row = {**seat("handover_row", {"owed_id": OWED})["row"], "document_class": klass, "envelope": envelope}
    assert handed_task.lay_out(seat, row, tmp_path / "inputs")["ok"]
    (asked,) = seat.rules
    assert {k: asked[k] for k in want} == want and ("every" in asked) == ("every" in want)
    assert handed_task.library_slots(row) == ([(klass, "")] if klass else [])


class _OneGone(FakeSeat):
    """Two earlier drafts on the matter; the second is gone from it (moved or deleted)."""

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        if op == "handover_row":
            got = super().__call__(op, args)
            gone = {"file_id": "fi-1", "name": "Old Brief.docx", "role": "draft"}
            return {**got, "row": {**got["row"], "delivered": [*got["row"]["delivered"], gone]}}
        if op == "pull_files":
            if not args.get("partial"):
                return {"ok": False, "error": "delivered_file_missing", "failed": {"fi-1": "not_found"}}
            got = super().__call__(op, args)
            return {**got, "failed": {"fi-1": "not_found"}}
        return super().__call__(op, args)


@pytest.mark.parametrize(("envelope", "opens"), [({"work_kind": "drafting"}, True), ({}, False)])
def test_a_class_less_row_opens_with_an_earlier_draft_unreadable_and_names_it(tmp_path, envelope, opens) -> None:
    """Review 1 of #4846: a request naming no listed document is shown every earlier draft on its matter, so one old
    file moved or deleted must not end the row: it opens, and the lead is told which draft could not be read. The
    control: a stopped task's row (no kind of work) still needs every one of its own files."""
    seat = _OneGone(delivered=True)
    row = {**seat("handover_row", {"owed_id": OWED})["row"], "envelope": envelope}
    got = handed_task.lay_out(seat, row, tmp_path / "inputs")
    assert got["ok"] is opens, got
    if opens:
        note = (tmp_path / "inputs" / "delivered" / handed_task.UNREAD).read_text()
        assert "Old Brief.docx" in note and "Responses.docx" not in note
        assert list(got["delivered"]["files"]) == ["fi-0"]


@pytest.mark.parametrize(("off", "line"), [(["memo", "x"], "a memo"), ([], None)])
def test_the_lead_is_told_which_kinds_are_not_switched_on(tmp_path, off, line) -> None:
    """Re-review of #4846: a class-less row carrying the kinds its email was refused as switched off tells the lead,
    in one line, not to draft them; a row carrying none writes nothing."""
    seat = FakeSeat()
    row = {
        **seat("handover_row", {"owed_id": OWED})["row"],
        "envelope": {"work_kind": "drafting", "not_switched_on": off},
    }
    assert handed_task.lay_out(seat, row, tmp_path / "inputs")["ok"]
    note = tmp_path / "inputs" / "request" / handed_task.NOT_ON
    if line is None:
        assert not note.exists()
    else:
        text = note.read_text()
        assert line in text and "not to be drafted on this row" in text and "x" not in text.split(":")[1]
