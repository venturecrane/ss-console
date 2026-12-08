"""The seat as a records job's driver calls it, and the pieces its tests share (invented matter 24-118)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import pytest

from workrunner_adapters import seat_job

STAND_IN = Path(__file__).resolve().parent / "records_kind"
JOB = "01HRJJJJJJJJJJJJJJJJJJJJJJ"
MATTER_ID = "6a1c2d3e-0000-4000-8000-00000000a118"
POLICE = "11111111-1111-4111-8111-111111111111"
ER = "22222222-2222-4222-8222-222222222222"
MRI_A = "33333333-3333-4333-8333-333333333333"
MRI_B = "44444444-4444-4444-8444-444444444444"
VIDEO = "55555555-5555-4555-8555-555555555555"
MEMO = "66666666-6666-4666-8666-666666666666"
HUGE = "77777777-7777-4777-8777-777777777777"

LISTING = [
    {"file_id": POLICE, "name": "Police Report.pdf", "folder": "Investigation", "size": 4000, "ext": "pdf"},
    {"file_id": ER, "name": "ER Records - Mercy.pdf", "folder": "Medical/Mercy", "size": 9000, "ext": "pdf"},
    {"file_id": MRI_A, "name": "MRI Report - Lumbar.pdf", "folder": "Medical/Imaging", "size": 700, "ext": "pdf"},
    {"file_id": MRI_B, "name": "MRI Report - Cervical.pdf", "folder": "Medical/Imaging", "size": 800, "ext": "pdf"},
    {"file_id": VIDEO, "name": "Scene.docx", "folder": "Investigation", "size": 300, "ext": "docx"},
    {"file_id": MEMO, "name": "Case memo.pdf", "folder": "Internal", "size": 200, "ext": "pdf"},
    {"file_id": HUGE, "name": "Discovery Set.pdf", "folder": "Discovery", "size": 700 * 1024 * 1024, "ext": "pdf"},
]


def body(file_id: str, version: int = 1) -> bytes:
    return b"%PDF-1.4 " + file_id.encode() + b" v" + str(version).encode()


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def item(n: int, asked: str, outcome: str, files: list[Any] = (), **more: Any) -> dict[str, Any]:
    """One item of the kind's payload: files as ids, or (id, pages)."""
    rows = []
    for f in files:
        fid, pages = (f, "") if isinstance(f, str) else f
        row = next(r for r in LISTING if r["file_id"] == fid)
        rows.append({"file_id": fid, "name": row["name"], "folder": row["folder"], "pages": pages,
                     "page_count": 6, "size": row["size"]})  # fmt: skip
    out = {"n": n, "asked": asked, "outcome": outcome, "files": rows, "refused": [], "candidates": [],
           "count": len(rows), "to_requester_only": False, "for_another_person": False}  # fmt: skip
    return out | more


#: What the stand-in kind selects, carried to it as the request's words (its steps see only their inputs).
PLAN: dict[str, Any] = {"items": []}


@pytest.fixture
def stand_in(monkeypatch: pytest.MonkeyPatch) -> Any:
    """The stand-in kind in place of the pack's, and a way to give it what it selects."""
    monkeypatch.setattr(seat_job, "PACK_KINDS", STAND_IN)

    def plan(items: list[dict[str, Any]] | None = None, stop: str = "") -> None:
        PLAN.clear()
        PLAN.update({"stop": stop} if stop else {"items": items or []})

    return plan


class FakeTools:
    """Page counts as pdfinfo would give them: six pages each."""

    def page_count(self, pdf: Path) -> int:
        return 6


class RecordsSeat:
    """The seat as a records job's driver calls it; records every op, answers as the seat would."""

    def __init__(self, *, matter: str = "24-118") -> None:
        self.ops: list[str] = []
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.matter = matter
        self.queued = True
        #: Each file's version on the matter now (a change after the pull is a changed file).
        self.version: dict[str, int] = {}
        #: Test knobs: the listing's refusal, the send's refusal, the files that change after their first pull.
        self.listing_error = ""
        self.refuses = False
        self.change_after_pull: set[str] = set()
        self.pulls: list[list[str]] = []
        self.sent: list[dict[str, Any]] = []
        self.dry_runs = 0
        #: What is left of the firm's records budget this month, without this job.
        self.month_left = 50_000_000

    def envelope(self) -> dict[str, Any]:
        return {"trigger": "request", "requester": "staff@firm.test", "message_ref": "AAMk-1", "request_ref": "<m@x>",
                "internet_message_id": "<m@x>", "ack": "turn", "matter_id": self.matter,
                "request_text": json.dumps(PLAN)}  # fmt: skip

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.ops.append(op)
        self.calls.append((op, json.loads(json.dumps(args))))
        if op in ("envelope", "chron_envelope"):
            return {"ok": False, "error": "not_queued"}
        if op == "records_envelope":
            return {"ok": True, "job": self.envelope()} if self.queued else {"ok": False, "error": "not_queued"}
        if op in ("records_take", "records_progress", "records_release", "records_end"):
            return {"ok": True}
        if op == "records_limits":
            return {"ok": True, "cap_micros": 10_000_000, "month_left_micros": self.month_left}
        if op == "records_listing":
            if self.listing_error:
                return {"ok": False, "error": self.listing_error}
            return {"ok": True, "matter_id": MATTER_ID, "whole": True, "files": [dict(f) for f in LISTING],
                    "marks": {"words": ["memo"], "folders": ["Internal"]}}  # fmt: skip
        if op == "records_pull":
            return self.pull(args)
        if op == "records_send_dry":
            return self.send(args["record"], dry=True)
        if op == "records_send":
            if args.get("plan") != "p" * 16:
                return {"ok": False, "error": "send_refused", "why": "a confirm without the dry run's plan"}
            return self.send(args["record"], dry=False)
        raise AssertionError(f"unexpected op {op}")

    def pull(self, args: dict[str, Any]) -> dict[str, Any]:
        dest = Path(args["dest"])
        dest.mkdir(parents=True, exist_ok=True)
        self.pulls.append(list(args["ids"]))
        files = {}
        for fid in args["ids"]:
            data = body(fid, self.version.get(fid, 1))
            ext = next(r["ext"] for r in LISTING if r["file_id"] == fid)
            (dest / f"{fid}.{ext}").write_bytes(data)
            files[fid] = {"sha256": sha(data), "size": len(data), "path": f"{fid}.{ext}"}
            if fid in self.change_after_pull:
                self.change_after_pull.discard(fid)
                self.version[fid] = self.version.get(fid, 1) + 1  # the firm saves a new copy after the read
        return {"ok": True, "files": files, "not_read": []}

    def send(self, record: dict[str, Any], *, dry: bool) -> dict[str, Any]:
        if self.refuses:
            return {"ok": False, "error": "send_refused", "why": "no"}
        for i in record["items"]:
            for f in i.get("files") or []:
                if "sha256" in f and f["sha256"] != sha(body(f["file_id"], self.version.get(f["file_id"], 1))):
                    return {"ok": False, "error": "changed", "why": "changed"}
        if dry:
            self.dry_runs += 1
            items = [
                {"n": i["n"], "outcome": i["reason"], "attached": len(i.get("files") or [])} for i in record["items"]
            ]
            return {"ok": True, "dry_run": True, "job_id": JOB, "digest": "d" * 64, "plan": "p" * 16, "verdict": "delivered",
                    "smd_reviews_first": True, "items": items, "replies": 1, "reply_text": "Attached: Police Report.pdf"}  # fmt: skip
        self.sent.append(record)
        return {"ok": True, "digest": "d" * 64, "verdict": "delivered", "smd_reviews_first": True}
