"""A firm's job request, end to end, at $0: the lane's REAL tool builds the envelope, the broker's intake opens the
workspace's row, the work runner leaves it for the monitor agent with no model run, a saved document is laid out
as the staged result (workrunner_adapters/handover_from_worker.py), and the one finish (finish_from.py, lane
handover) files it once and has the Operator reply once, against a seat whose hand-over verbs are the broker's
own (workspace_broker/handover_return.py) over a real audit database. Drafting (a new draft and a revision),
demand and chronology. Every value is invented."""

from __future__ import annotations

import dataclasses
import hashlib
import json
import sqlite3
import sys
from pathlib import Path

import pytest

from tests.test_job_intake_envelopes import GATEWAY, IMID, _envelope

OPERATOR = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(OPERATOR))

from packs.law_ca.tests import revise_support as docs  # noqa: E402
from workrunner_adapters import (  # noqa: E402
    finish_from,
    handover_from_worker,
    handover_job,
    result_check,
)
from workspace_broker import (  # noqa: E402
    answered_since,
    audit_ledger,
    handover,
    handover_return,
    job_intake,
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


class Seat:
    """The seat as the workspace calls it: the hand-over verbs run the broker's own code on the audit database;
    the matter is a dict of file id -> bytes; every filing and every reply is counted."""

    def __init__(self, db: str) -> None:
        audit_ledger.LedgerWriter(
            db
        ).ensure_schema()  # the broker's ledger, as it stands on every seat
        self.db, self.files = db, {LIVE_ID: LIVE}
        self.filed: list[str] = []
        self.replies = 0

    def __call__(self, op: str, args: dict) -> dict:
        try:
            return self._op(op, args)
        except handover_return.Refused as exc:
            return {"ok": False, "error": exc.code}

    def _op(self, op: str, args: dict) -> dict:
        if op == "handover_row":
            return {"ok": True, "row": handover_return.read_row(self.db, args["owed_id"])}
        if op == "handover_stage":
            return handover_return.stage(self.db, args["owed_id"])
        if (
            op == "handover_answered"
        ):  # the finish's read for a reply after the claim, before it files
            return handover_return.answered(
                self.db, args["owed_id"], args.get("reclaim") is True, ops=MAILBOX
            )
        if op == "handover_deliver":
            r = args["record"]
            got = handover_return.deliver(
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
            sha = hashlib.sha256(data).hexdigest()
            return {"ok": True, "folder_id": "folder-1", "file_id": file_id, "name": "x", "bytes": len(data),
                    "sha256": sha}  # fmt: skip
        if op == "handover_mail":
            return {"ok": False, "error": "not_resolved"}
        return {"ok": True}  # pull_matter, library, rules: the inputs laid out


@pytest.fixture(autouse=True)
def prepared(monkeypatch):
    """A stand-in prepare (workrunner_adapters/prepare_matter.py, its fixed interface): the matter prepared at
    once, one invented file with its one page read, READY written last. The real one is test_four_steps.py's."""
    import json
    import types

    def prepare(row_home, _matter_dir, _seat, _row, _cap_usd):
        out = row_home / "prepared"
        out.mkdir(parents=True, exist_ok=True)
        records = handover_job.matter_records(row_home)
        records.mkdir(parents=True, exist_ok=True)
        files = [{"name": "f-1 Report.pdf", "file_id": "f-1", "sha256": "d" * 64, "pages": 1, "read": [1],
                  "no_text": [], "not_read": None}]  # fmt: skip
        (out / "index.json").write_text(
            json.dumps({"matter": MATTER_ID, "files": files, "pages_read": {}})
        )
        manifest = {"files": [{"file": "f-1 Report.pdf", "file_id": "f-1", "page_count": 1}]}
        (records / "manifest.json").write_text(json.dumps(manifest))
        (out / "READY").write_text("")
        return {"state": "ready", "marker": "", "spent_usd": 0.0, "code": None}

    module = types.ModuleType("workrunner_adapters.prepare_matter")
    module.prepare = prepare
    monkeypatch.setitem(sys.modules, "workrunner_adapters.prepare_matter", module)


@pytest.fixture
def seat(tmp_path, monkeypatch):
    proofs = tmp_path / "proofs"
    proofs.mkdir()
    (proofs / "lane-proofs.yaml").write_text(
        f"schema: 1\nlanes: {{}}\nrevoked: []\nhandover_reasons:\n  - {handover.REQUEST}\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("SMD_LANE_PROOFS_DIR", str(proofs))
    monkeypatch.setenv("OPS_INBOX", str(tmp_path / "inbox"))
    # The Operator's mailbox sent nothing in the thread after the claim (answered_since.in_mailbox).
    monkeypatch.setattr(answered_since, "in_mailbox", lambda _conn, _row, ops: ops is not MAILBOX)
    return Seat(str(tmp_path / "audit.db"))


def _intake(lane: str, seat: Seat, monkeypatch, extra: dict) -> str:
    """The lane's real tool's envelope through the broker's intake: the row's id."""
    from tests import test_job_intake_envelopes as t

    real = t._lanes

    def with_matter(lanes):
        out = real(lanes)
        module, tool, args = out[lane]
        out[lane] = (module, tool, {**args, "matter_id": MATTER_ID, **extra})
        return out

    monkeypatch.setattr(t, "_lanes", with_matter)
    envelope = _envelope(lane, monkeypatch)

    def lane_handler(_b, _a, _r, _p, _u):
        job_intake.at_create()  # every lane check passed: where its ledger would write the job
        raise AssertionError("the lane wrote its job")

    broker = type("B", (), {"audit_db_path": seat.db, "gateway_pid": GATEWAY})()
    got = job_intake.straight_to_workspace(lane_handler)(
        broker, f"{lane}_job_submit", {"envelope": envelope}, GATEWAY, 1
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


def _run(lane, seat, monkeypatch, tmp_path, extra, result_of, cap, live=LIVE):
    # This test is the request's path to its finish; the pack's format check (its own tests, under operator/) needs
    # libraries the overlay's environment does not install, so here it is one that passes.
    real = result_check.flow.checks_for
    monkeypatch.setattr(
        result_check.flow,
        "checks_for",
        lambda *a: dataclasses.replace(real(*a), format=lambda _n, _d, _e: []),
    )
    owed_id = _intake(lane, seat, monkeypatch, extra)
    homes = tmp_path / "workrunner"
    never = lambda: pytest.fail("a model was started")  # noqa: E731
    end = handover_job.run_job(
        owed_id, home_root=homes, seat=seat, make_worker=never, pack="law_ca", cap_usd=1.0
    )
    assert end == "to_monitor"
    home = homes / owed_id
    assert (home / "cap_usd").read_text().strip() == cap
    _prepared(home, hashlib.sha256(live).hexdigest())
    saved = tmp_path / "worker" / "result.docx"
    saved.parent.mkdir(exist_ok=True)
    saved.write_bytes(DRAFT)
    assert (
        handover_from_worker.stage_result(seat, home, owed_id, result_of(saved))
        == "staged_for_check"
    ), (home / "check.json").read_text()
    assert json.loads((home / "check.json").read_text())["ok"] is True  # checked before staged
    assert not list((tmp_path / "inbox").glob("pending-*"))  # nothing left for SMD's session
    claims = tmp_path / "claims"
    end = finish_from.finish(
        owed_id, out=home / "staged", home_root=homes, seat=seat, claims=claims
    )
    return owed_id, homes, claims, end


def _prepared(home: Path, live_sha: str) -> None:
    """What PREPARE leaves for the worker (result_check reads it): one page of the matter and the firm's live Word
    file at ``live_sha`` (code takes a revision's base from it), and the firm's example as to_monitor lays it out,
    when this test's seat laid out nothing."""
    p = home / "prepared"
    (p / "text").mkdir(parents=True, exist_ok=True)
    (p / "text" / "records.txt").write_text(f"=== {RECORDS} | page 1 ===\n{PAGE}\n")
    files = [
        {"name": RECORDS, "pages": 1, "read": [1], "text": "text/records.txt"},
        {"name": "Draft.docx", "file_id": LIVE_ID, "sha256": live_sha, "kind": "docx"},
    ]
    (p / "index.json").write_text(json.dumps({"matter": MATTER_ID, "files": files}))
    (p / "READY").touch()
    (home / "inputs" / "examples").mkdir(parents=True, exist_ok=True)
    (home / "inputs" / "examples" / "Example.docx").write_bytes(EXAMPLE)
    (home / "inputs" / "request").mkdir(parents=True, exist_ok=True)
    (home / "inputs" / "request" / "request.txt").write_text(
        "Please revise Draft.docx."
    )  # names the live file
    runs = (
        home / "worker-runs"
    )  # the worker's run and its transcript, as ops-monitor-worker keeps them
    runs.mkdir(exist_ok=True)
    (runs / "worker-1.json").write_text(json.dumps({"session_id": "sess-1"}))
    (runs / "transcript-1.jsonl").write_text(json.dumps({"type": "assistant"}) + "\n")


def NEW(p: Path) -> dict:
    return {
        "form": "new_document",
        "files": [{"path": str(p), "name": "Draft.docx", "folder_name": "Requested"}],
        "claims": CLAIMS,
    }


@pytest.mark.parametrize(
    ("lane", "extra", "cap"),
    [("drafting", {}, "20.00"), ("demand", {}, "60.00"), ("medchron", {}, "450.00")],
)
def test_a_request_is_filed_once_and_answered_once(
    lane, extra, cap, seat, monkeypatch, tmp_path
) -> None:
    """FALSIFIER: let run_job take a request row down the walled run and ``never`` fails; drop the staged seat
    from handover_from_worker and the document is filed before any finish."""
    owed_id, homes, claims, end = _run(lane, seat, monkeypatch, tmp_path, extra, NEW, cap)
    assert end == "delivered" and seat.filed == ["file-new-1"] and seat.replies == 1
    again = finish_from.finish(
        owed_id, out=homes / owed_id / "staged", home_root=homes, seat=seat, claims=claims
    )
    assert again == "already_delivered" and seat.filed == ["file-new-1"] and seat.replies == 1


def REVISION(p: Path) -> dict:
    return {
        "form": "revision",
        "files": [{"path": str(p), "revises": "Draft.docx"}],
        "claims": CLAIMS,
    }


def test_a_revision_is_filed_as_a_new_version_of_the_live_file(seat, monkeypatch, tmp_path) -> None:
    _id, _homes, _claims, end = _run("drafting", seat, monkeypatch, tmp_path, {}, REVISION, "20.00")
    assert end == "delivered" and seat.filed == [LIVE_ID] and seat.replies == 1
    assert seat.files[LIVE_ID] == DRAFT  # the checked bytes: nothing of ours to scrub in it


def test_a_revision_of_a_file_the_firm_changed_since_is_refused(
    seat, monkeypatch, tmp_path
) -> None:
    _id, _homes, _claims, end = _run(
        "drafting", seat, monkeypatch, tmp_path, {}, REVISION, "20.00", live=b"older"
    )
    assert end == "revise_delivered_changed" and seat.filed == [] and seat.replies == 0
