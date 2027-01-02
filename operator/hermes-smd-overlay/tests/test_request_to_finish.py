"""A firm's task request, end to end, at $0: the kind's REAL tool builds the envelope, the broker's intake opens the
workspace's row, the workspace leaves it for its conversation's lead with no model run, a saved document is laid
out as the staged result (document_deliverables/support/handed_from_worker.py), and the one finish (finish_from.py) files it
once and has the Operator reply once, against a seat whose handed request verbs are the broker's own
(workspace_broker/handed_return.py) over a real audit database. Drafting (a new draft and a revision), demand and
chronology. Every value is invented."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import sys
import time
from pathlib import Path

import pytest
from records_contract import first_copy

from tests.test_task_intake_envelopes import GATEWAY, IMID, _envelope

OPERATOR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(OPERATOR))

from core.recorder import ledger as audit_ledger  # noqa: E402
from document_deliverables.support import (  # noqa: E402
    finish_from,
    handed_finish,
    handed_from_worker,
    handed_staged,
    handed_task,
    result_check,
    row_tools,
)
from packs.law_ca.tests import revise_support as docs  # noqa: E402
from workspace_broker import (  # noqa: E402
    answered_since,
    handed,
    handed_return,
    handed_settle,
    task_intake,
)

#: The Operator's mailbox, as the finish's read sees it: nothing sent in the thread after the claim.
MAILBOX = object()

MATTER_ID = "0b0b0b0b-1111-4222-8333-444444444444"
LIVE_ID = "file-live-0001"
LIVE = b"the firm's own saved copy, invented"
RECORDS = "Clinic records.pdf"
PAGE = "Seen at the clinic on March 3, 2025."
#: The worker's finished document: a real Word file in the firm's example's format, its one date claimed.
DRAFT = docs.docx(docs.para(docs.run("DRAFT")) + docs.para(docs.run("Seen on March 3, 2025.")))
EXAMPLE = docs.docx(docs.para(docs.run("EXAMPLE")) + docs.para(docs.run("The firm's own example.")))
CLAIMS = [{"text": "March 3, 2025", "file": RECORDS, "page": 1, "quote": PAGE}]
#: What a seat released with the lead's own reply reports on every row read (#4722); an older seat reports none.
SUPPORTS = ["message", "handed_matter", "already_answered"]
FIRM = "attorney@firm.example"


class Seat:
    """The seat as the workspace calls it: the handed request verbs run the broker's own code on the audit database;
    the matter is a dict of file id -> bytes; every filing and every reply is counted."""

    def __init__(self, db: str) -> None:
        audit_ledger.LedgerWriter(
            db
        ).ensure_schema()  # the broker's ledger, as it stands on every seat
        self.db, self.files = db, {LIVE_ID: LIVE}
        self.filed: list[str] = []
        self.replies = 0
        self.records: list[dict] = []
        self.supports = SUPPORTS
        #: The row's conversation: the firm's messages, each with the time it arrived (answer_thread).
        self.mail: list[dict] = []
        #: A firm email that arrives the moment the first file is filed, between the filing and the reply.
        self.arrives_on_filing: dict | None = None

    def __call__(self, op: str, args: dict) -> dict:
        try:
            return self._op(op, args)
        except handed_return.Refused as exc:
            return {"ok": False, "error": exc.code}

    def _op(self, op: str, args: dict) -> dict:
        if op == "handover_row":
            row = handed_return.read_row(self.db, args["owed_id"])
            return {
                "ok": True,
                "row": row,
                **({"supports": self.supports} if self.supports else {}),
            }
        if op == "answer_thread":
            new = [m for m in self.mail if m["received_at"] > args["since"]]
            return {"ok": True, "requester": FIRM, "messages": new}
        if op == "handover_stage":
            return handed_settle.stage(self.db, args["owed_id"], args.get("tasks"))
        if (
            op == "handover_answered"
        ):  # the finish's read for a reply after the claim, before it files
            return handed_return.answered(
                self.db, args["owed_id"], args.get("reclaim") is True, ops=MAILBOX
            )
        if op == "handover_deliver":
            r = args["record"]
            self.records.append(r)
            got = handed_return.deliver(
                self.db, None, r["owed_id"], r["form"], r["files"], r["answer"], r.get("chronology")
            )
            self.replies += 1 if got.get("delivered") else 0
            return {"ok": True, "reply": "sent" if got.get("delivered") else "already_sent"}
        if op == "read_sha":
            data = self.files.get(args["file_id"])
            return {"ok": data is not None, "sha256": hashlib.sha256(data or b"").hexdigest()}
        if op in ("file", "file_version"):
            data = Path(args["path"]).read_bytes()
            file_id = args.get("file_id") or f"file-new-{len(self.filed) + 1}"
            self.files[file_id] = data
            self.filed.append(file_id)
            if self.arrives_on_filing is not None:
                self.mail.append(self.arrives_on_filing)
                self.arrives_on_filing = None
            sha = hashlib.sha256(data).hexdigest()
            name = args.get("name") or "Draft.docx"  # a new version keeps the live file's own name
            return {"ok": True, "folder_id": "folder-1", "file_id": file_id, "name": name, "bytes": len(data),
                    "sha256": sha}  # fmt: skip
        if op == "handover_mail":
            return {"ok": False, "error": "not_resolved"}
        if op == "matter_folders":  # the matter's folders, read before a new file is filed
            return {"ok": True, "folders": [], "files": []}
        if op == "make_folder":
            return {"ok": True, "folder_id": "folder-1"}
        return {"ok": True}  # pull_matter, library, rules: the inputs laid out


@pytest.fixture
def seat(tmp_path, monkeypatch):
    proofs = tmp_path / "proofs"
    proofs.mkdir()
    (proofs / "kind-proofs.yaml").write_text(
        f"schema: 1\nlanes: {{}}\nrevoked: []\nhandover_reasons:\n  - {handed.REQUEST}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SMD_KIND_PROOFS_DIR", str(proofs))
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
    # The Operator's mailbox sent nothing in the thread after the claim (answered_since.in_mailbox).
    monkeypatch.setattr(answered_since, "in_mailbox", lambda _conn, _row, ops: ops is not MAILBOX)
    return Seat(str(tmp_path / "audit.db"))


def _intake(work_kind: str, seat: Seat, monkeypatch, extra: dict) -> str:
    """The kind's real tool's envelope through the broker's intake: the row's id."""
    from tests import test_task_intake_envelopes as t

    real = t._work_kinds

    def with_matter(work_kinds):
        out = real(work_kinds)
        module, tool, args = out[work_kind]
        out[work_kind] = (module, tool, {**args, "matter_id": MATTER_ID, **extra})
        return out

    monkeypatch.setattr(t, "_work_kinds", with_matter)
    envelope = _envelope(work_kind, monkeypatch)

    def work_kind_handler(_b, _a, _r, _p, _u):
        task_intake.at_create()  # every kind check passed: where its ledger would write the task
        raise AssertionError("the lane wrote its job")

    broker = type("B", (), {"audit_db_path": seat.db, "gateway_pid": GATEWAY})()
    got = task_intake.straight_to_workspace(work_kind_handler)(
        broker, f"{work_kind}_task_submit", {"envelope": envelope}, GATEWAY, 1
    )
    assert got["handed_to_workspace"] is True
    conn = sqlite3.connect(seat.db)
    try:
        ((owed_id, ref),) = conn.execute(
            "SELECT id, request_ref FROM smd_owed WHERE reason = 'request'"
        ).fetchall()
    finally:
        conn.close()
    assert ref == IMID
    return owed_id


def _run(work_kind, seat, monkeypatch, tmp_path, extra, result_of, cap, live=LIVE):
    # This test is the request's path to its finish; the pack's format check (its own tests, under operator/) needs
    # libraries the overlay's environment does not install, so here it is one that passes.
    real = result_check.flow.checks_for
    monkeypatch.setattr(
        result_check.flow,
        "checks_for",
        lambda *a: dataclasses.replace(real(*a), format=lambda _n, _d, _e: []),
    )
    owed_id = _intake(work_kind, seat, monkeypatch, extra)
    homes = tmp_path / "workrunner"
    end = handed_task.run_task(owed_id, home_root=homes, seat=seat)
    assert end == "to_monitor"
    home = homes / owed_id
    assert (home / "cap_usd").read_text().strip() == cap
    _prepared(home, live)
    saved = tmp_path / "worker" / "result.docx"
    saved.parent.mkdir(exist_ok=True)
    saved.write_bytes(DRAFT)
    if work_kind == "medchron":
        _measured(home)
    assert (
        handed_from_worker.stage_result(seat, home, owed_id, result_of(saved)) == "staged_for_check"
    ), (home / "check.json").read_text()
    assert json.loads((home / "check.json").read_text())["ok"] is True  # checked before staged
    assert not list((tmp_path / "inbox").glob("pending-*"))  # nothing left for SMD's session
    claims = tmp_path / "claims"
    end = finish_from.finish(
        owed_id, out=home / "staged", home_root=homes, seat=seat, claims=claims
    )
    return owed_id, homes, claims, end


def _measured(home: Path) -> None:
    """A chronology is staged only from a finished recipe run that met the bar (result_bar): the run as row_recipe
    leaves it, its filed Word file the one the lead stages."""
    run = home / "recipe" / "recipe-1"
    (run / "filed").mkdir(parents=True)
    (run / "filed" / "Draft.docx").write_bytes(DRAFT)
    (run / "ending").write_text(f"done {run / 'filed' / 'Draft.docx'}")
    (run / "record.json").write_text(json.dumps({"bar": [{"met": True, "checked_by_smd": False}]}))


def _prepared(home: Path, live: bytes) -> None:
    """What PREPARE leaves for the worker (result_check reads it): one page of the matter, read, and the firm's live
    Word file as the lead fetched it (``row_tools fetch``: code takes a revision's base from those bytes), and the
    firm's example as to_monitor lays it out, when this test's seat laid out nothing."""
    p = home / "prepared"
    (p / "text").mkdir(parents=True, exist_ok=True)
    (p / "text" / "records.txt").write_text(f"=== {RECORDS} | page 1 ===\n{PAGE}\n")
    files = [
        {"name": RECORDS, "file_id": "file-records-1", "pages": 1, "read": [1], "no_text": [],
         "text": "text/records.txt"},
        {"name": "Draft.docx", "file_id": LIVE_ID, "sha256": hashlib.sha256(live).hexdigest(), "kind": "docx"},
    ]  # fmt: skip
    (home / row_tools.CASE_FILES / "files").mkdir(parents=True, exist_ok=True)
    (home / row_tools.CASE_FILES / "files" / f"{LIVE_ID} Draft.docx").write_bytes(live)
    first_copy.keep(home, LIVE_ID, hashlib.sha256(live).hexdigest())
    (p / "index.json").write_text(json.dumps({"matter": MATTER_ID, "files": files}))
    (p / "READY").touch()
    (home / "inputs" / "examples").mkdir(parents=True, exist_ok=True)
    (home / "inputs" / "examples" / "Example.docx").write_bytes(EXAMPLE)
    (home / "inputs" / "request").mkdir(parents=True, exist_ok=True)
    (home / "inputs" / "request" / "request.txt").write_text(
        "Please revise Draft.docx."
    )  # names the live file


def NEW(p: Path) -> dict:
    return {
        "form": "new_document",
        "files": [{"path": str(p), "name": "Draft.docx", "folder_name": "Requested"}],
        "claims": CLAIMS,
    }


@pytest.mark.parametrize(
    ("work_kind", "extra", "cap"),
    [
        ("drafting", {}, "200.00"),
        ("demand", {}, "200.00"),
        # The chronology's page debit is made from the pages really read (handover_job.chronology_record).
        ("medchron", {}, "450.00"),
    ],
)
def test_a_request_is_filed_once_and_answered_once(
    work_kind, extra, cap, seat, monkeypatch, tmp_path
) -> None:
    """FALSIFIER: let run_job take a request row down the walled run and ``never`` fails; drop the staged seat
    from handed_from_worker and the document is filed before any finish."""
    owed_id, homes, claims, end = _run(work_kind, seat, monkeypatch, tmp_path, extra, NEW, cap)
    assert end == "delivered" and seat.filed == ["file-new-1"] and seat.replies == 1
    again = finish_from.finish(
        owed_id, out=homes / owed_id / "staged", home_root=homes, seat=seat, claims=claims
    )
    assert again == "already_delivered" and seat.filed == ["file-new-1"] and seat.replies == 1


def test_the_leads_own_reply_goes_to_the_seat_with_the_filing(seat, monkeypatch, tmp_path) -> None:
    """FALSIFIER: drop ``message`` from the staged record and the seat sends its own sentence, not the lead's."""
    with_reply = lambda p: {**NEW(p), "message": "Invented reply: the draft is filed."}  # noqa: E731
    _id, _homes, _claims, end = _run(
        "drafting", seat, monkeypatch, tmp_path, {}, with_reply, "200.00"
    )
    assert end == "delivered" and [r.get("message") for r in seat.records] == [
        "Invented reply: the draft is filed."
    ]


def REVISION(p: Path) -> dict:
    return {
        "form": "revision",
        "files": [{"path": str(p), "revises": "Draft.docx"}],
        "claims": CLAIMS,
    }


def test_a_revision_is_filed_as_a_new_version_of_the_live_file(seat, monkeypatch, tmp_path) -> None:
    _id, _homes, _claims, end = _run(
        "drafting", seat, monkeypatch, tmp_path, {}, REVISION, "200.00"
    )
    assert end == "delivered" and seat.filed == [LIVE_ID] and seat.replies == 1
    assert seat.files[LIVE_ID] == DRAFT  # the checked bytes: nothing of ours to scrub in it


def test_a_revision_of_a_file_the_firm_changed_since_is_refused(
    seat, monkeypatch, tmp_path
) -> None:
    _id, _homes, _claims, end = _run(
        "drafting", seat, monkeypatch, tmp_path, {}, REVISION, "200.00", live=b"older"
    )
    assert end == "revise_delivered_changed" and seat.filed == [] and seat.replies == 0


def test_a_chronology_delivery_carries_the_pages_read(seat, monkeypatch, tmp_path) -> None:
    """FALSIFIER (the core branch): the record came from prepare's manifest alone, so this staging refused."""
    _id, _homes, _claims, end = _run("medchron", seat, monkeypatch, tmp_path, {}, NEW, "450.00")
    assert end == "delivered"
    (record,) = seat.records
    assert record["chronology"]["read"] == [{"file_id": "file-records-1", "pages": [1]}]


def test_an_older_seat_files_nothing_and_the_row_waits(seat, monkeypatch, tmp_path) -> None:
    """A seat not yet released with the lead's own reply: nothing is filed, nothing sent, the row waits for the next
    tick. FALSIFIER: drop the supports check and the files go to a seat that would send its own sentence."""
    seat.supports = []
    _id, _homes, _claims, end = _run("drafting", seat, monkeypatch, tmp_path, {}, NEW, "200.00")
    assert end == handed_finish.SEAT_OLDER and seat.filed == [] and seat.replies == 0


def _iso(at: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at))


def test_a_firm_email_between_the_filing_and_the_reply_is_answered_in_one_reply(
    seat, monkeypatch, tmp_path
) -> None:
    """The files stay filed once; the lead is resumed with the new email; its next reply covers both and is the
    one reply sent. FALSIFIER: drop the re-read and the first reply goes out blind to the new email; restage the
    files and they are filed twice."""
    with_reply = lambda p: {**NEW(p), "message": "Draft is filed."}  # noqa: E731
    arrives = _iso(time.time() + 30)  # after the claim and after the lead's last read of the thread
    seat.arrives_on_filing = {"sender": FIRM, "received_at": arrives, "graph_message_id": "AAMkNEW"}
    real_stage = handed_staged.stage

    def stage_two_minutes_ago(
        *a, **k
    ):  # the lead read the thread before it staged: nothing new in it then
        end = real_stage(*a, **k)
        read = a[1] / "thread" / "after-claim.json"
        read.parent.mkdir(parents=True, exist_ok=True)
        read.write_text(json.dumps({"messages": []}))
        return end

    monkeypatch.setattr(handed_staged, "stage", stage_two_minutes_ago)
    owed_id, homes, claims, end = _run(
        "drafting", seat, monkeypatch, tmp_path, {}, with_reply, "200.00"
    )
    assert end == handed_finish.NEW_EMAIL and seat.filed == ["file-new-1"] and seat.replies == 0
    home = homes / owed_id
    again = {
        "form": "new_document",
        "files": [],
        "message": "Draft is filed, and yes to your new question.",
    }
    read = {
        "messages": [{"received_at": arrives}]
    }  # the lead read the thread again, the new email in it
    (home / "thread" / "after-claim.json").write_text(json.dumps(read))
    assert handed_from_worker.stage_result(seat, home, owed_id, again) == handed_staged.ENDING
    end = finish_from.finish(
        owed_id, out=home / "staged", home_root=homes, seat=seat, claims=claims
    )
    assert end == "delivered" and seat.filed == ["file-new-1"] and seat.replies == 1
    assert [r.get("message") for r in seat.records] == [
        "Draft is filed, and yes to your new question."
    ]
