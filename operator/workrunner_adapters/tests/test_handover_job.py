"""The hand-over's driver against a fake seat and a scripted agent, through the REAL runner on ``as_asked``.

No seat, workspace or model is reached: every seat call goes to ``FakeSeat``, which answers as root's
``jobs.handover_seat`` would, and the agent is a function that writes the run's out folder. Every value is
invented; the delivered document is ``packs/law_ca/tests/revise_support.py``'s.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from packs.law_ca.tests import revise_support as docs
from workrunner.ports.worker import WorkerReply, WorkTask
from workrunner.standins.worker import StandinWorker
from workrunner_adapters import handover_job

OWED = "01JHANDOVER000000000000000"
NOTICE = "cover page\fThe deposition of the witness is set for March 4, 2025 at 10:00 a.m."
EMAIL = "When is the deposition? Also please change the answer to number 5 to say Yes."


class FakeSeat:
    def __init__(
        self,
        *,
        row_error: str = "",
        delivered: bool = False,
        matter: str = "m-1",
        mail: bool = True,
        words: str = "",
        limits: dict[str, Any] | None = None,
    ) -> None:
        self.ops: list[str] = []
        self.limits = limits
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
                **({"limits": self.limits} if self.limits is not None else {}),
            }
            return {"ok": True, "row": row}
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


def _agent(results: dict[str, Any], check: dict[str, Any] | None = None):
    """The scripted agent: a work run writes result.json (and any files), a second read writes check.json."""

    def job(task: WorkTask) -> WorkerReply:
        out = Path(task["out_dir"])
        if "second reader" in task["brief"]:
            files = {"check.json": json.dumps(check or {"findings": []}).encode()}
        else:
            files = {"result.json": json.dumps(results).encode()}
        refs = []
        for name, data in files.items():
            (out / name).write_bytes(data)
            refs.append({"name": name, "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)})
        return WorkerReply(ok=True, files=refs)

    return job


def _run(tmp: Path, seat: FakeSeat, results: dict[str, Any], check: dict[str, Any] | None = None) -> str:
    return handover_job.run_job(
        OWED,
        home_root=tmp / "workrunner",
        seat=seat,
        make_worker=lambda: StandinWorker(_agent(results, check)),
        pack="law_ca",
        cap_usd=20.0,
    )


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


def test_a_checked_answer_is_recorded_on_the_seat_and_nothing_is_filed(tmp_path) -> None:
    seat = FakeSeat()
    assert _run(tmp_path, seat, ANSWER) == "delivered"
    assert "file" not in seat.ops and "file_version" not in seat.ops
    assert seat.record == {
        "owed_id": OWED,
        "form": "answer",
        "files": [],
        "answer": [
            {"sentence": "The deposition is set for March 4, 2025 at 10:00 a.m.", "page": 2, "file_name": "Notice.txt"}
        ],
    }
    assert _run(tmp_path, seat, ANSWER) == "already_delivered"  # the home's mark: never twice


def test_an_answer_quoting_words_not_on_the_page_ends_could_not_and_sends_nothing(tmp_path) -> None:
    wrong = json.loads(json.dumps(ANSWER))
    wrong["answer"][0]["quote"] = "set for March 9, 2025"
    seat = FakeSeat()
    assert _run(tmp_path, seat, wrong) == "could_not:answer_not_found"
    assert seat.ended == "answer_not_found" and seat.record is None
    seen = json.loads((tmp_path / "workrunner" / OWED / "could_not.seen").read_text())
    assert seen["code"] == "answer_not_found"  # what was seen stays in the workspace


def test_a_proven_revision_passes_the_shared_check_and_is_filed_once_as_a_new_version(tmp_path) -> None:
    """The shared check's every part is filing's own (packs/general/handover/checks.py): a revision proven by
    code, clean of our marks and in the firm's format, reaches the matter as one new version of the handed
    file and is delivered. A revision the check blocks is in packs/general/tests/test_as_asked.py."""
    seat = FakeSeat(delivered=True)
    assert _run(tmp_path, seat, REVISION) == "delivered"
    assert seat.ops.count("file_version") == 1 and "file" not in seat.ops
    assert seat.record is not None and seat.ended == ""


def test_the_agents_could_not_reaches_the_seat_as_its_code_only(tmp_path) -> None:
    seat = FakeSeat()
    out = _run(tmp_path, seat, {"outcome": "could_not", "could_not": {"code": "legal_judgment_needed"}})
    assert out == "could_not:legal_judgment_needed" and seat.ended == "legal_judgment_needed"
    # The matter the hand-work task names (bin/ops-workrunner-run).
    assert (tmp_path / "workrunner" / OWED / "matter").read_text() == "M-1"


@pytest.mark.parametrize(
    ("error", "end"), [("already_delivered", "already_delivered"), ("not_the_workspaces", "handover_not_ours")]
)
def test_a_row_closed_or_back_with_smd_is_left_alone(tmp_path, error, end) -> None:
    seat = FakeSeat(row_error=error)
    assert _run(tmp_path, seat, ANSWER) == end
    assert seat.ops == ["handover_row"]


def test_a_row_with_no_settled_matter_ends_could_not_before_any_work(tmp_path) -> None:
    seat = FakeSeat(matter="")
    assert _run(tmp_path, seat, ANSWER) == "could_not:matter_not_settled"
    assert seat.ops == ["handover_row", "handover_end"]


def test_a_failed_run_ends_the_row_work_not_finished_and_pages_at_once(tmp_path) -> None:
    """Row g on the workspace: a non-delivered ending reaches the seat as a code, never waits on the deadline."""
    seat = FakeSeat()
    out = _run(tmp_path, seat, {"outcome": "done", "form": "letter"})
    assert out == "could_not:work_not_finished" and seat.ended == "work_not_finished" and seat.record is None


def test_the_request_and_its_thread_are_read_by_id_into_the_jobs_home(tmp_path) -> None:
    """Rows c and d carry no request words: the workspace reads the email and its thread from the mailbox."""
    seat = FakeSeat()
    assert _run(tmp_path, seat, ANSWER) == "delivered"
    request = tmp_path / "workrunner" / OWED / "inputs" / "request"
    assert EMAIL in (request / "request.txt").read_text()
    thread = (request / "thread.txt").read_text()
    assert thread.index("The first ask in the thread.") < thread.index(EMAIL)


def test_without_the_mailbox_the_seats_recorded_words_are_used_and_without_either_it_is_unreadable(tmp_path) -> None:
    """FALSIFIER: drop the mailbox read and every reply row ends inputs_unreadable, as before."""
    seat = FakeSeat(mail=False, words=EMAIL)
    assert _run(tmp_path / "a", seat, ANSWER) == "delivered"
    bare = FakeSeat(mail=False)
    assert _run(tmp_path / "b", bare, ANSWER) == "could_not:inputs_unreadable"


@pytest.mark.parametrize(
    ("limits", "cap"),
    [
        (None, 20.0),  # the seat states no caps: the run's own
        ({"per_job_cap_usd": 10}, 10.0),  # the firm's per-job cap
        ({"per_job_cap_usd": 10, "month_left_usd": 3.5}, 3.5),  # what the firm's month has left
        ({"month_left_usd": None}, 20.0),
        ({"per_job_cap_usd": "not a number"}, 0.0),  # unreadable: nothing is spent on a guess
    ],
)
def test_the_hand_overs_spend_stays_inside_the_firms_caps(limits, cap) -> None:
    """The Captain (12-14): the hand-over runs inside the firm's per-job and monthly caps, never past them."""
    assert handover_job.within_caps(20.0, limits) == cap


def test_a_month_already_spent_ends_the_hand_over_before_any_work_and_escalates(tmp_path) -> None:
    """Nothing is run or spent: the row goes back to SMD, paged, as a could-not on its cost limit."""
    seat = FakeSeat(limits={"per_job_cap_usd": 10, "month_left_usd": 0})
    assert _run(tmp_path, seat, ANSWER) == "could_not:cost_limit"
    assert seat.ops == ["handover_row", "handover_end"]
