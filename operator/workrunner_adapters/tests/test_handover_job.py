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

from packs.law_ca import wordxml
from packs.law_ca.tests import revise_support as docs
from workrunner.ports.worker import WorkerReply, WorkTask
from workrunner.standins.worker import StandinWorker
from workrunner_adapters import handover_job

OWED = "01JHANDOVER000000000000000"
NOTICE = "cover page\fThe deposition of the witness is set for March 4, 2025 at 10:00 a.m."
EMAIL = "When is the deposition? Also please change the answer to number 5 to say Yes."


class FakeSeat:
    """The seat as root's ``jobs.handover_seat`` answers: a matter whose files are held by id (``files``), filed
    to new (``file``) or versioned in place (``file_version``, refused unless the file still holds its base)."""

    def __init__(
        self,
        *,
        row_error: str = "",
        delivered: bool = False,
        matter: str = "m-1",
        mail: bool = True,
        words: str = "",
        limits: dict[str, Any] | None = None,
        original: dict[str, Any] | None = None,
        files: dict[str, tuple[str, bytes]] | None = None,
        before: list[dict[str, Any]] | None = None,
        document_class: str = "",
        email: str = EMAIL,
        reply: str = "sent",
        earlier: str = "The first ask in the thread.",
        own: str | None = None,
    ) -> None:
        self.ops: list[str] = []
        self.limits = limits
        self.original = original
        self.mail, self.words, self.email, self.reply, self.earlier = mail, words, email, reply, earlier
        #: The request's own words (Graph ``uniqueBody``): the whole email unless a test quotes an earlier one.
        self.own = email if own is None else own
        self.row_error, self.matter, self.document_class = row_error, matter, document_class
        self.files = dict(files) if files is not None else {"fi-0": ("Responses.docx", docs.responses())}
        self.before = (
            before
            if before is not None
            else (
                [{"file_id": "fi-0", "name": "Responses.docx", "role": "draft", "sha256": _sha(docs.responses())}]
                if delivered
                else []
            )
        )
        self.record: dict[str, Any] | None = None
        self.ended: str = ""
        self.end_args: dict[str, Any] = {}
        self.filed: list[str] = []
        self.folders_made: list[str] = []

    def _receipt(self, fid: str) -> dict[str, Any]:
        name, data = self.files[fid]
        return {"ok": True, "folder_id": "fo-1", "file_id": fid, "name": name, "bytes": len(data),
                "sha256": _sha(data)}  # fmt: skip

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        if op == "handover_row":
            if self.row_error:
                return {"ok": False, "error": self.row_error}
            row = {
                "id": OWED,
                "kind": "drafting_refused",
                "reason": "change_to_filed",
                "refusal_code": "prior_filed_by_smd",
                "request_ref": "<CA1@mail.firm.example>",
                "document_class": self.document_class,
                "matter_number": "M-1",
                "matter_id": self.matter,
                "envelope": {"request_text": self.words} if self.words else {},
                "delivered": self.before,
                **({"limits": self.limits} if self.limits is not None else {}),
                **({"original": self.original} if self.original is not None else {}),
            }
            return {"ok": True, "row": row}
        if op == "handover_mail":
            if not self.mail:
                return {"ok": False, "error": "request_not_found"}
            request = {"graph_message_id": "AAMkR", "sender": "a@firm.example", "received_at": "2031-03-04T10:00:00Z",
                       "subject": "Re: notice", "text": self.email, "own_text": self.own}  # fmt: skip
            earlier = {**request, "graph_message_id": "AAMkE", "text": self.earlier, "own_text": self.earlier}
            return {"ok": True, "request": request, "thread": [earlier, request]}
        if op == "pull_matter":
            (Path(args["dest"]) / "fi-9 Notice.txt").write_text(NOTICE)
            return {"ok": True, "files": 1}
        if op == "pull_files":
            shas = {}
            for fid, name in args["files"].items():
                if fid not in self.files:
                    return {"ok": False, "error": "delivered_file_missing"}
                (Path(args["dest"]) / name).write_bytes(self.files[fid][1])
                shas[fid] = _sha(self.files[fid][1])
            return {"ok": True, "sha256": shas}
        if op == "rules":
            Path(args["dest"]).write_text("1. Use the firm's caption.\n")
            return {"ok": True}
        if op == "library":
            for key in ("base_dir", "examples_dir"):
                (Path(args[key]) / "Example.docx").write_bytes(docs.brief())
            return {"ok": True, "base": 1, "examples": 1}
        if op == "file_version":
            name, data = self.files[args["file_id"]]
            if _sha(data) != args["base_sha256"]:
                return {"ok": False, "error": "base_changed"}
            self.files[args["file_id"]] = (name, Path(args["path"]).read_bytes())
            self.filed.append(args["file_id"])
            return self._receipt(args["file_id"])
        if op == "file":
            fid = f"fn-{len(self.files)}"
            self.files[fid] = (args["name"], Path(args["path"]).read_bytes())
            self.filed.append(fid)
            if not args["folder_id"]:
                self.folders_made.append(f"fo-made-{len(self.folders_made)}")  # the seat makes a new folder
            return {**self._receipt(fid), "folder_id": args["folder_id"] or self.folders_made[-1]}
        if op == "handover_deliver":
            self.record = args["record"]
            return {"ok": True, "delivered": True, "already": False, "reply": self.reply}
        if op == "handover_end":
            self.ended, self.end_args = args["code"], dict(args)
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
        "cents": 0,  # its spend, recorded on the seat against the lane of the job it took over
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


def test_the_hand_overs_spend_reaches_the_seat_on_its_could_not_too(tmp_path) -> None:
    seat = FakeSeat(limits={"month_left_usd": 0})
    assert _run(tmp_path, seat, ANSWER) == "could_not:cost_limit"
    assert seat.end_args.get("cents") == 0


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


STOPPED = "01HSSSSSSSSSSSSSSSSSSSSSSS"
ASK = "Please draft the notice of motion, and send it with the brief and exhibit 1 you filed."


def _variant(words: str) -> bytes:
    """The invented brief with one phrase changed: another document of the same firm format."""
    data = docs.brief()
    return wordxml.with_xml(data, wordxml.read_xml(data).replace("Main Street", words))


def _own_filings(tmp: Path, receipts: dict[str, Any]) -> None:
    """The job taken over's own filing record on this workspace, as SeatDoorway writes it (invented values)."""
    home = tmp / "workrunner" / STOPPED
    home.mkdir(parents=True, exist_ok=True)
    (home / "filed.json").write_text(json.dumps(receipts))


PRIOR = "01HPRIORDELIVERY0000000000"


def _earlier(tmp: Path, fid: str, name: str, data: bytes) -> dict[str, Any]:
    """A document the thread delivered before the request, as thread_deliveries states it (invented values)."""
    return {"file_id": fid, "name": name, "role": "draft", "sha256": _sha(data), "delivery": PRIOR,
            "at": "2031-03-04T10:00:00.000Z"}  # fmt: skip


def _receipt(fid: str, name: str, data: bytes, role: str = "draft") -> dict[str, Any]:
    return {"file_id": fid, "name": name, "document": name, "folder_id": "fo-7", "bytes": len(data),
            "sha256": _sha(data), "role": role}  # fmt: skip


def _stopped(replied: bool = False) -> dict[str, Any]:
    return {"job_id": STOPPED, "lane": "drafting", "state": "held", "code": "work_failed", "files": [],
            "replied": replied}  # fmt: skip


def _manifest(*entries: dict[str, Any], files: dict[str, bytes] | None = None) -> dict[str, Any]:
    """A new-document result whose manifest is ``entries``; ``files`` are the Word files the agent left."""
    return {"outcome": "done", "form": "new_document", "documents": list(entries), "_files": files or {}}


#: Every second reader's brief the scripted agent was given (the newest last).
READ_BRIEFS: list[str] = []


def _agent_files(results: dict[str, Any], check: dict[str, Any] | None = None):
    """The scripted agent, leaving the result's own Word files beside result.json."""

    def job(task: WorkTask) -> WorkerReply:
        out = Path(task["out_dir"])
        if "second reader" in task["brief"]:
            READ_BRIEFS.append(task["brief"])
            files = {"check.json": json.dumps(check or {"findings": []}).encode()}
        else:
            made = dict(results.get("_files") or {})
            files = {"result.json": json.dumps({k: v for k, v in results.items() if k != "_files"}).encode(), **made}
        refs = []
        for name, data in files.items():
            (out / name).write_bytes(data)
            refs.append({"name": name, "sha256": _sha(data), "size": len(data)})
        return WorkerReply(ok=True, files=refs)

    return job


def _sitting(tmp: Path, seat: FakeSeat, results: dict[str, Any], check: dict[str, Any] | None = None) -> str:
    return handover_job.run_job(OWED, home_root=tmp / "workrunner", seat=seat,
                                make_worker=lambda: StandinWorker(_agent_files(results, check)), pack="law_ca",
                                cap_usd=20.0)  # fmt: skip


def _filed_two(tmp: Path) -> tuple[FakeSeat, dict[str, Any]]:
    """The stopped job filed a brief and an exhibit for this request on this workspace, and never replied."""
    brief, exhibit = _variant("Elm Avenue"), b"%PDF-1.4 exhibit one"
    _own_filings(tmp, {"k1": _receipt("fi-1", "Brief.docx", brief),
                       "k2": _receipt("fi-2", "Exhibit 1.pdf", exhibit, role="exhibit")})  # fmt: skip
    seat = FakeSeat(original=_stopped(), files={"fi-1": ("Brief.docx", brief), "fi-2": ("Exhibit 1.pdf", exhibit)},
                    document_class="legal_memo", email=ASK)  # fmt: skip
    notice = _variant("Oak Lane")
    result = _manifest(
        {"need": "draft the notice of motion", "is": "new", "path": "Notice of Motion.docx",
         "library_class": "legal_memo"},
        {"need": "the brief", "is": "already_filed", "id": "fi-1"},
        {"need": "exhibit 1", "is": "already_filed", "id": "fi-2"},
        files={"Notice of Motion.docx": notice},
    )  # fmt: skip
    return seat, result


def test_a_stopped_job_that_filed_two_kinds_gets_one_filing_and_one_reply_naming_all_three(tmp_path) -> None:
    """Re-plan test 1 (findings 1 and 2, as a class): the job taken over filed two documents of different roles
    and never replied; the request needs three. The one new document is filed as a NEW file (never a version of
    a filing by role), nothing already there is filed again, and the one reply names all three. FALSIFIER:
    pair the new document to a filing by role and it versions fi-1; reply for the filings alone and the notice is
    never made."""
    seat, result = _filed_two(tmp_path)
    assert _sitting(tmp_path, seat, result) == "delivered"
    assert seat.ops.count("file") == 1 and "file_version" not in seat.ops
    assert seat.record is not None and seat.record["form"] == "new_document"
    named = {f["name"]: f["file_id"] for f in seat.record["files"]}
    assert named == {"Notice of Motion.docx": seat.filed[0], "Brief.docx": "fi-1", "Exhibit 1.pdf": "fi-2"}
    facts = json.loads((tmp_path / "workrunner" / OWED / "inputs" / "request" / "on_matter.json").read_text())
    assert {r["id"]: r["from"] for r in facts} == {"fi-1": "this_request", "fi-2": "this_request"}


@pytest.mark.parametrize(
    ("entry", "code"),
    [
        ({"need": "the brief", "is": "already_filed", "id": "fi-77"}, "id_not_on_matter"),
        ({"need": "a letter nobody asked for", "is": "already_filed", "id": "fi-1"}, "need_not_in_request"),
    ],
)
def test_a_manifest_naming_what_is_not_on_the_matter_or_not_asked_is_refused_and_nothing_is_filed(
    tmp_path, entry, code
) -> None:
    """Re-plan test 2. Asked once more with the refusal, then the row ends could-not: nothing filed or sent."""
    seat, result = _filed_two(tmp_path)
    result["documents"][1] = entry
    assert _sitting(tmp_path, seat, result) == "could_not:manifest_refused"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)
    import sqlite3

    conn = sqlite3.connect(tmp_path / "workrunner" / OWED / "state" / "state.db")
    try:
        (tried,) = conn.execute("SELECT tried FROM help_requests WHERE stop_code = 'manifest_refused'").fetchone()
    finally:
        conn.close()
    assert code in tried  # why, kept in the workspace beside the job


def test_whole_new_bytes_over_a_document_delivered_before_the_request_are_refused(tmp_path) -> None:
    """Re-plan test 3: a document delivered before this request changes only through proven changes."""
    earlier = _variant("Pine Road")
    seat = FakeSeat(files={"fi-0": ("Brief.docx", earlier)}, before=[{"file_id": "fi-0", "name": "Brief.docx",
                    "role": "draft", "sha256": _sha(earlier)}], document_class="legal_memo",
                    email="Please redo the brief.")  # fmt: skip
    result = _manifest({"need": "redo the brief", "is": "new_version", "id": "fi-0", "path": "Brief.docx",
                        "library_class": "legal_memo"}, files={"Brief.docx": _variant("Cedar Court")})  # fmt: skip
    assert _sitting(tmp_path, seat, result) == "could_not:manifest_refused"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)


def test_a_manifest_that_leaves_out_a_document_this_request_filed_is_refused(tmp_path) -> None:
    """Re-plan test 4: nothing this request filed is left unaccounted for."""
    seat, result = _filed_two(tmp_path)
    del result["documents"][2]  # exhibit 1, filed for this request, is not named
    assert _sitting(tmp_path, seat, result) == "could_not:manifest_refused"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)


def test_a_new_document_with_the_bytes_of_one_on_the_matter_is_not_filed_and_is_named_as_that_one(tmp_path) -> None:
    """Re-plan test 5: identity is (id, sha). The work made what is already filed; it is listed under that id."""
    earlier = _variant("Birch Way")
    seat = FakeSeat(files={"fi-0": ("Memo.docx", earlier)}, before=[{"file_id": "fi-0", "name": "Memo.docx",
                    "role": "draft", "sha256": _sha(earlier)}], document_class="legal_memo",
                    email="Please send me the memo on the lease.")  # fmt: skip
    result = _manifest({"need": "the memo on the lease", "is": "new", "path": "Lease Memo.docx",
                        "library_class": "legal_memo"}, files={"Lease Memo.docx": earlier})  # fmt: skip
    assert _sitting(tmp_path, seat, result) == "delivered"
    assert seat.filed == []
    assert seat.record is not None and [f["file_id"] for f in seat.record["files"]] == ["fi-0"]


def test_a_revisions_own_version_is_seen_by_its_id_and_sha(tmp_path) -> None:
    """Finding 3 (the variation the reproduction was not built from): the stopped revision filed a new version
    of a document delivered before the request. The hand-over sees that document at its new bytes, shown as
    changed since its delivery (never judged), so a manifest naming it already filed files nothing and the one
    reply names it."""
    before, revised = _variant("Spruce Hill"), _variant("Willow Bend")
    _own_filings(tmp_path, {"k1": _receipt("fi-0", "Brief.docx", revised)})
    seat = FakeSeat(original=_stopped(), files={"fi-0": ("Brief.docx", revised)},
                    before=[_earlier(tmp_path, "fi-0", "Brief.docx", before)],
                    document_class="legal_memo", email="Please tighten the brief.")  # fmt: skip
    result = _manifest({"need": "tighten the brief", "is": "already_filed", "id": "fi-0"})
    assert _sitting(tmp_path, seat, result) == "delivered"
    facts = json.loads((tmp_path / "workrunner" / OWED / "inputs" / "request" / "on_matter.json").read_text())
    assert facts == [{"id": "fi-0", "name": "Brief.docx", "role": "draft", "bytes": len(revised),
                      "sha256_now": _sha(revised), "from": "before_request", "delivered_before": True,
                      "changed_since_delivered": True, "sha256_delivered": _sha(before)}]  # fmt: skip
    assert seat.filed == [] and [f["file_id"] for f in seat.record["files"]] == ["fi-0"]
    # The same job, had it replied, answered the request: nothing is redone or sent.
    _own_filings(tmp_path / "b", {"k1": _receipt("fi-0", "Brief.docx", revised)})
    again = FakeSeat(original=_stopped(replied=True), files={"fi-0": ("Brief.docx", revised)},
                     before=seat.before, document_class="legal_memo")  # fmt: skip
    assert _sitting(tmp_path / "b", again, result) == "could_not:already_answered"
    assert "pull_matter" not in again.ops


@pytest.mark.parametrize(
    "ending", ["workrunner_help_effect_unknown", "deliver_unproven_filing", "workrunner_wall_clock", "finisher_partial"]
)
def test_a_job_that_filed_and_replied_is_never_filed_or_sent_again(tmp_path, ending) -> None:
    """Whatever ending the job taken over gave, when it already filed for this request and replied, the hand-over
    files nothing, sends nothing, and goes back to SMD to record it."""
    data = _variant("Ash Street")
    _own_filings(tmp_path, {"k1": _receipt("fi-7", "Brief.docx", data)})
    seat = FakeSeat(original={**_stopped(replied=True), "code": ending}, files={"fi-7": ("Brief.docx", data)})
    assert _run(tmp_path, seat, REVISION) == "could_not:already_answered"
    assert not {"file", "file_version", "handover_deliver", "pull_matter"} & set(seat.ops)
    assert seat.ended == "already_answered"


def test_a_job_whose_ledger_names_its_filing_and_reply_is_answered_too(tmp_path) -> None:
    data = _variant("Maple Drive")
    seat = FakeSeat(original={**_stopped(replied=True), "lane": "demand",
                              "files": [{"file_id": "fi-8", "name": "Demand.docx", "sha256": _sha(data)}]},
                    files={"fi-8": ("Demand.docx", data)})  # fmt: skip
    assert _run(tmp_path, seat, REVISION) == "could_not:already_answered"
    assert "handover_deliver" not in seat.ops


@pytest.mark.parametrize(
    "receipts",
    [
        {"k2": {"in_flight": True, "document": "Notes.docx", "sha256": "c" * 64}},  # a new file cut short
        {"k3": {"name": "Notes.docx", "sha256": "unproven", "bytes": 4}},  # filed, unproven, no id
        "{not json",
    ],
)
def test_a_filing_for_this_request_with_no_file_id_ends_the_hand_over_before_any_spend(tmp_path, receipts) -> None:
    """Nothing can say whether it is on the matter: no work is run, and nothing is filed beside it."""
    home = tmp_path / "workrunner" / STOPPED
    home.mkdir(parents=True)
    (home / "filed.json").write_text(receipts if isinstance(receipts, str) else json.dumps(receipts))
    seat = FakeSeat(original=_stopped())
    assert _run(tmp_path, seat, ANSWER) == "could_not:inputs_unreadable"
    assert seat.ops == ["handover_row", "handover_end"]


def test_a_new_version_cut_short_is_read_back_by_its_file_id(tmp_path) -> None:
    """A version whose intent has no receipt: its id is known, so it is read back like any other."""
    revised = _variant("Hazel Path")
    _own_filings(tmp_path, {"k1": {"in_flight": True, "document": "Brief.docx", "version_of": "fi-0",
                                   "sha256": _sha(revised), "bytes": len(revised)}})  # fmt: skip
    seat = FakeSeat(original=_stopped(), files={"fi-0": ("Brief.docx", revised)},
                    before=[_earlier(tmp_path, "fi-0", "Brief.docx", _variant("Hazel Root"))])  # fmt: skip
    handover_job.run_job(OWED, home_root=tmp_path / "workrunner", seat=seat, make_worker=lambda: StandinWorker(
        _agent(ANSWER)), pack="law_ca", cap_usd=20.0)  # fmt: skip
    facts = json.loads((tmp_path / "workrunner" / OWED / "inputs" / "request" / "on_matter.json").read_text())
    assert [(r["id"], r["from"], r.get("changed_since_delivered")) for r in facts] == [("fi-0", "before_request", True)]


def _two_new(tmp: Path) -> FakeSeat:
    """A request for two new documents (a sitting the kill test runs twice: once killed, once to the end)."""
    seat = FakeSeat(files={}, document_class="legal_memo", email="Please draft the demand and the cover letter.")
    result = _manifest(
        {"need": "draft the demand", "is": "new", "path": "Demand.docx", "library_class": "legal_memo"},
        {"need": "the cover letter", "is": "new", "path": "Cover Letter.docx", "library_class": "legal_memo"},
        files={"Demand.docx": _variant("Fir Street"), "Cover Letter.docx": _variant("Yew Street")},
    )
    _sitting(tmp, seat, result)
    return seat


def test_a_hand_over_killed_after_one_of_two_filings_files_only_the_second_and_replies_once(tmp_path) -> None:
    """Re-plan test 6: the hand-over's own sitting is killed (the process ends, as a Machine restart ends it)
    right after its first filing; the next sitting files only the second and sends the one reply naming both."""
    import os
    import subprocess
    import sys

    here = Path(__file__).resolve()
    operator = here.parents[2]
    env = {**os.environ, "WORKRUNNER_FAULT": "effect_confirmed:1:1",
           "PYTHONPATH": os.pathsep.join([str(operator), str(operator / "runners" / "jobs")])}  # fmt: skip
    code = (
        "import sys; from pathlib import Path; from workrunner_adapters.tests import test_handover_job as t; "
        "t._two_new(Path(sys.argv[1]))"
    )
    killed = subprocess.run(  # noqa: S603 - argv is the interpreter and a literal script; no shell
        [sys.executable, "-c", code, str(tmp_path)], env=env, cwd=operator, check=False
    )
    assert killed.returncode == 137
    receipts = json.loads((tmp_path / "workrunner" / OWED / "filed.json").read_text())
    assert len(receipts) == 1 and not (tmp_path / "workrunner" / OWED / "delivered.json").exists()
    seat = _two_new(tmp_path)
    assert seat.ops.count("file") == 1 and seat.ops.count("handover_deliver") == 1
    assert seat.record is not None
    assert sorted(f["name"] for f in seat.record["files"]) == ["Cover Letter.docx", "Demand.docx"]


def test_two_new_documents_beside_one_already_on_the_matter_go_in_one_folder(tmp_path) -> None:
    """The seat makes a folder for a new document whose folder is not known; the hand-over's second new document
    goes into the folder its first one made. FALSIFIER: drop ``one_folder`` and the seat makes two folders of the
    same name for one request."""
    earlier = _variant("Laurel Row")
    seat = FakeSeat(files={"fi-0": ("Memo.docx", earlier)}, before=[{"file_id": "fi-0", "name": "Memo.docx",
                    "role": "draft", "sha256": _sha(earlier)}], document_class="legal_memo",
                    email="Please draft the demand and the cover letter, and send the memo.")  # fmt: skip
    result = _manifest(
        {"need": "draft the demand", "is": "new", "path": "Demand.docx", "library_class": "legal_memo"},
        {"need": "the cover letter", "is": "new", "path": "Cover Letter.docx", "library_class": "legal_memo"},
        {"need": "send the memo", "is": "already_filed", "id": "fi-0"},
        files={"Demand.docx": _variant("Elder Way"), "Cover Letter.docx": _variant("Rowan Way")},
    )
    assert _sitting(tmp_path, seat, result) == "delivered"
    assert seat.ops.count("file") == 2 and seat.folders_made == ["fo-made-0"]
    assert seat.record is not None and len(seat.record["files"]) == 3


def test_one_document_listed_for_two_needs_is_filed_once(tmp_path) -> None:
    """#4658 review F1: one file covers two needs, listed once per need. It is one document, filed once, named once.
    FALSIFIER: keep one document per entry and the same bytes are filed twice."""
    seat = FakeSeat(files={}, document_class="legal_memo", email="Please draft the demand and the cover letter.")
    result = _manifest(
        {"need": "draft the demand", "is": "new", "path": "Demand.docx", "library_class": "legal_memo"},
        {"need": "the cover letter", "is": "new", "path": "Demand.docx", "library_class": "legal_memo"},
        files={"Demand.docx": _variant("Juniper Lane")},
    )
    assert _sitting(tmp_path, seat, result) == "delivered"
    assert seat.ops.count("file") == 1 and [f["name"] for f in seat.record["files"]] == ["Demand.docx"]


def test_whole_new_bytes_over_a_delivered_document_versioned_for_this_request_are_refused(tmp_path) -> None:
    """#4658 review F2: the stopped job versioned a document delivered before the request; it is still an earlier
    document and changes only through proven changes."""
    before, revised = _variant("Aspen Hill"), _variant("Poplar Bend")
    _own_filings(tmp_path, {"k1": _receipt("fi-0", "Brief.docx", revised)})
    seat = FakeSeat(original=_stopped(), files={"fi-0": ("Brief.docx", revised)},
                    before=[_earlier(tmp_path, "fi-0", "Brief.docx", before)],
                    document_class="legal_memo", email="Please tighten the brief.")  # fmt: skip
    result = _manifest({"need": "tighten the brief", "is": "new_version", "id": "fi-0", "path": "Brief.docx",
                        "library_class": "legal_memo"}, files={"Brief.docx": _variant("Quite Rewritten")})  # fmt: skip
    assert _sitting(tmp_path, seat, result) == "could_not:manifest_refused"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)


def test_a_need_the_list_leaves_out_is_caught_by_the_reader_shown_the_request_and_every_entry(tmp_path) -> None:
    """#4658 review F3: whether the list covers the whole request is the second reader's, never code's. The reader
    is shown the request word for word and every entry; its left_undone gets one re-ask, then nothing is filed or
    sent."""
    letter = _variant("Sumac Road")
    _own_filings(tmp_path, {"k1": _receipt("fi-1", "Demand Letter.docx", letter)})
    seat = FakeSeat(
        original={**_stopped(), "lane": "demand"},
        files={"fi-1": ("Demand Letter.docx", letter)},
        document_class="legal_memo",
        email="Please draft the demand letter and the records gap audit.",
    )
    result = _manifest({"need": "the demand letter", "is": "already_filed", "id": "fi-1"})
    undone = {"findings": [{"code": "left_undone", "file": "", "say": "the records gap audit"}]}
    READ_BRIEFS.clear()
    assert _sitting(tmp_path, seat, result, undone) == "could_not:check_blocked"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)
    assert len(READ_BRIEFS) == 2  # the read and the re-read after the one re-ask
    brief = READ_BRIEFS[0]
    assert "Please draft the demand letter and the records gap audit." in brief
    assert '"the demand letter"' in brief and "Demand Letter.docx" in brief


def test_a_request_that_revises_and_asks_a_question_is_delivered_whole_in_one_reply(tmp_path) -> None:
    """#4658 review, the mixed request: the email asks when the deposition is and changes answer 5. FALSIFIER:
    drop the answer beside a revision and the question is never answered."""
    seat = FakeSeat(delivered=True)
    mixed = {**REVISION, "answer": ANSWER["answer"]}
    assert _run(tmp_path, seat, mixed) == "delivered"
    assert seat.ops.count("file_version") == 1
    assert seat.record is not None and seat.record["form"] == "revision"
    assert seat.record["answer"] and seat.record["answer"][0]["page"] == 2


@pytest.mark.parametrize(
    ("reply", "code"),
    [
        ("refused", "reply_not_sent"),
        ("not_owed", "reply_not_sent"),
        ("failed", "reply_outcome_unknown"),  # a send that failed or timed out may yet have gone out
        ("unknown", "reply_outcome_unknown"),
    ],
)
def test_filed_work_whose_reply_did_not_go_is_never_delivered(tmp_path, reply, code) -> None:
    """#4658 review S1: the seat recorded the delivery but its one reply did not go, or may not have. It ends
    could-not, so the seat reopens that one row to SMD and pages; never "delivered". FALSIFIER: read any reply
    outcome as delivered and the firm is never told, with no alarm."""
    seat = FakeSeat(reply=reply)
    assert _run(tmp_path, seat, ANSWER) == f"could_not:{code}"
    assert seat.ended == code
    assert not (tmp_path / "workrunner" / OWED / "delivered.json").exists()


def test_a_need_may_quote_only_its_own_rows_email(tmp_path) -> None:
    """#4658 re-plan: one email, one row, one hand-over. A need quoting another email of the thread is refused;
    that email's own hand-over does its work and sends its own reply. FALSIFIER: let a need quote the thread and
    one delivery speaks for another email that no reader checked."""
    seat = FakeSeat(files={}, document_class="legal_memo", email="Please draft the demand.",
                    earlier="Separately, please send me the records index.")  # fmt: skip
    result = _manifest(
        {"need": "draft the demand", "is": "new", "path": "Demand.docx", "library_class": "legal_memo"},
        {"need": "the records index", "is": "new", "path": "Demand.docx", "library_class": "legal_memo"},
        files={"Demand.docx": _variant("Cherry Way")},
    )
    assert _sitting(tmp_path, seat, result) == "could_not:manifest_refused"
    assert not {"file", "handover_deliver"} & set(seat.ops)


def test_a_whole_rewrite_of_an_earlier_document_called_new_is_blocked_by_the_reader_shown_the_before(
    tmp_path,
) -> None:
    """#4658 re-plan, N2: code cannot tell from a label whether new bytes rewrite an earlier document; the second
    reader can, shown the BEFORE (the thread's earlier deliveries), the request and every entry. Its
    not_what_was_asked gets one re-ask, then nothing is filed and nothing sent. The firm's earlier document is
    never overwritten either way: a new file is filed beside it."""
    before = _variant("Spruce Hill")
    seat = FakeSeat(files={"fi-0": ("Brief.docx", before)},
                    before=[{"file_id": "fi-0", "name": "Brief.docx", "role": "draft", "sha256": _sha(before)}],
                    document_class="legal_memo", email="Please tighten the brief.")  # fmt: skip
    result = _manifest({"need": "tighten the brief", "is": "new", "path": "Brief Tightened.docx",
                        "library_class": "legal_memo"}, files={"Brief Tightened.docx": _variant("Rewritten")})  # fmt: skip
    rewrite = {"findings": [{"code": "not_what_was_asked", "file": "made/Brief Tightened.docx",
                             "say": "rewrites Brief.docx beyond tightening"}]}  # fmt: skip
    READ_BRIEFS.clear()
    assert _sitting(tmp_path, seat, result, rewrite) == "could_not:check_blocked"
    assert not {"file", "file_version", "handover_deliver"} & set(seat.ops)
    assert seat.files["fi-0"] == ("Brief.docx", before)
    brief = READ_BRIEFS[0]
    assert "Please tighten the brief." in brief and "delivered/ is the BEFORE" in brief
    assert '"document": "Brief.docx", "delivered_before_this_request": true' in brief


def test_the_request_is_its_own_words_never_the_earlier_ask_it_quotes(tmp_path) -> None:
    """pG of the round 3 review: email 2 quotes email 1 under it, as mail does. Its request is its own words (Graph
    uniqueBody); a need quoting email 1 is not email 2's, so it is refused. FALSIFIER: read the whole body as the
    request and email 1's brief is drafted and filed again by email 2's hand-over."""
    body = "Also please draft the notice of motion.\n\nOn Mon, an attorney wrote:\n> Please draft the brief."
    seat = FakeSeat(files={}, document_class="legal_memo", email=body, own="Also please draft the notice of motion.")
    result = _manifest(
        {"need": "draft the notice of motion", "is": "new", "path": "Notice.docx", "library_class": "legal_memo"},
        {"need": "Please draft the brief", "is": "new", "path": "Brief.docx", "library_class": "legal_memo"},
        files={"Notice.docx": _variant("Oak Lane"), "Brief.docx": _variant("Willow Bend")},
    )
    assert _sitting(tmp_path, seat, result) == "could_not:manifest_refused"
    request = tmp_path / "workrunner" / OWED / "inputs" / "request"
    assert "Please draft the brief" not in (request / "request.txt").read_text()
    assert "Please draft the brief" in (request / "thread.txt").read_text()  # the reader's context only


def test_a_request_with_no_words_of_its_own_is_unreadable_never_its_quoted_history(tmp_path) -> None:
    seat = FakeSeat(email="> Please draft the brief.", own="")
    assert _run(tmp_path, seat, ANSWER) == "could_not:inputs_unreadable"
    assert "handover_deliver" not in seat.ops


@pytest.mark.parametrize("record", ["unproven receipt", "lane record with no sha"])
def test_a_delivered_document_changed_since_is_shown_to_the_reader_never_a_stop(tmp_path, record) -> None:
    """pF and S5 of the review: a document delivered earlier whose bytes changed since (a stopped job's rewrite or
    the firm's own edit), whatever any record says, stays a document delivered before this request and is SHOWN as
    changed since delivered, to the reader and on the list: never this request's, never a stop or a refusal.
    FALSIFIER: judge it this request's and an honest list that leaves it out is refused."""
    before, rewritten = _variant("Spruce Hill"), _variant("Wholly Rewritten")
    if record == "unproven receipt":
        _own_filings(tmp_path, {"k1": {**_receipt("fi-0", "Brief.docx", rewritten), "sha256": "unproven"}})
        original = _stopped()
    else:
        original = {**_stopped(), "files": [{"file_id": "fi-0", "name": "Brief.docx", "role": "draft"}]}
    seat = FakeSeat(original=original, files={"fi-0": ("Brief.docx", rewritten)},
                    before=[_earlier(tmp_path, "fi-0", "Brief.docx", before)], document_class="legal_memo",
                    email="Also please draft the notice of motion.")  # fmt: skip
    result = _manifest({"need": "draft the notice of motion", "is": "new", "path": "Notice.docx",
                        "library_class": "legal_memo"}, files={"Notice.docx": _variant("Oak Lane")})  # fmt: skip
    READ_BRIEFS.clear()
    assert _sitting(tmp_path, seat, result) == "delivered"
    facts = json.loads((tmp_path / "workrunner" / OWED / "inputs" / "request" / "on_matter.json").read_text())
    assert [(r["from"], r.get("changed_since_delivered")) for r in facts] == [("before_request", True)]
    assert (
        '"document": "Brief.docx", "delivered_before_this_request": true, "changed_since_delivered": true'
        in (READ_BRIEFS[0])
    )
