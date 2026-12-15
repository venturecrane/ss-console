"""A records request taken by the firm's workspace through the real kind and the real runner, on a made-up
matter: the seat stood in (its plan, its take, its pull of the matter's files and its writer), the agent runs
stood in (each answers its run from what the test sets). Every name, number and sentence is invented.

What is held here: a request naming TWO files, one of them by a page range (a variation the kind's own tests
were not built from: theirs is a police report and a clinic's records), is split, found twice, settled by
code and sent by the seat's writer (dry run, then both digests confirmed) with a record of ids, hashes and
outcome tokens only, the hashes those of the bytes the seat's pull fetched, and no page range (the seat reads
the pages from the words); the cap is the firm's own; a request whose words name no open matter is answered
whole with no run; a spent month takes nothing; a file that changed before the send is held for SMD, nothing
sent; and a dry sitting drives a saved request end to end and writes nothing to the seat."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from workrunner.core import store
from workrunner.ports.worker import WorkerReply, WorkTask
from workrunner_adapters import dry_sitting, records_sitting, seat_job, sitting_lanes

JOB = "01HZZZZZZZZZZZZZZZZZZZRECS"
MATTER_ID = "1a2b3c4d-0000-4000-8000-00000000abcd"
NUMBER = "31-0042"
SUBJECT = f"Records, {NUMBER}"
BODY = "Hi, could you send me the Example Imaging intake form and pages 2-3 of the Example Clinic chart? Thanks"
ITEMS = ["the Example Imaging intake form", "pages 2-3 of the Example Clinic chart"]
INTAKE, CHART, OTHER = "f-intake-0001", "f-chart-0002", "f-other-0003"
ENVELOPE = {
    "job_id": JOB, "requester": "pat@firm.example", "trigger": "email", "message_ref": "<req-0042@mail.firm.example>",
    "request_text": BODY, "subject": SUBJECT, "ack": "turn",
}  # fmt: skip
FIRM_CAP_USD = 4.0  # the firm's own per-job cap, as the seat's plan gives it: never a figure in the driver


def _pdf(pages: int) -> bytes:
    """A small valid PDF of ``pages`` blank pages, written by hand so no library is needed."""
    kids = " ".join(f"{3 + i} 0 R" for i in range(pages))
    objs = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Kids [{kids}] /Count {pages} >>"]
    objs += ["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>"] * pages
    out, offsets = b"%PDF-1.4\n", []
    for n, body in enumerate(objs, start=1):
        offsets.append(len(out))
        out += f"{n} 0 obj\n{body}\nendobj\n".encode()
    xref = len(out)
    out += f"xref\n0 {len(objs) + 1}\n0000000000 65535 f \n".encode()
    out += b"".join(f"{o:010d} 00000 n \n".encode() for o in offsets)
    return out + f"trailer\n<< /Size {len(objs) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n".encode()


FILES = {
    INTAKE: ("Intake", "Example Imaging intake form.pdf", _pdf(2)),
    CHART: ("Medical", "Example Clinic chart.pdf", _pdf(5)),
    OTHER: ("Correspondence", "Letter to carrier.pdf", _pdf(1)),
}


def _plan(**over: Any) -> dict[str, Any]:
    index = [{"id": f, "name": n, "folder": d, "type": "pdf", "size": len(b)} for f, (d, n, b) in FILES.items()]
    plan = {
        "ok": True, "job_id": JOB, "request": f"{SUBJECT}\n{BODY}",
        "matter": {"id": MATTER_ID, "number": NUMBER, "client": "Alpha Example"}, "index": index,
        "internal_words": [], "internal_folders": [], "per_job_cap_usd": FIRM_CAP_USD,
        "monthly_budget_usd": 100.0, "month_cents_used": 0,
    }  # fmt: skip
    return {**plan, **over}


class Seat:
    """The firm's seat, stood in: the lane's ops answered and kept in order; its pull serves the made-up files;
    its writer checks the record with the seat's own parser where the jobs runner is installed."""

    def __init__(self, plan: dict[str, Any] | None = None, changed: bool = False) -> None:
        self.plan, self.changed = plan or _plan(), changed
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.sent: dict[str, Any] | None = None

    def ops(self) -> list[str]:
        return [op for op, _ in self.calls]

    def __call__(self, op: str, args: dict[str, Any]) -> dict[str, Any]:
        self.calls.append((op, args))
        handler = getattr(self, f"op_{op}", None)
        if handler is None and op.endswith("envelope"):
            return {"ok": False, "error": "not_queued"}  # another lane's queue: not this job
        return handler(**args) if handler else {"ok": True}

    def op_records_plan(self, job: str, dry: bool = False) -> dict[str, Any]:
        return dict(self.plan)

    def op_pull_files(self, matter_id: str, files: dict[str, str], dest: str) -> dict[str, Any]:
        assert matter_id == MATTER_ID
        got = {}
        for file_id, name in files.items():
            data = FILES[file_id][2]
            (Path(dest) / name).write_bytes(data)
            got[file_id] = hashlib.sha256(data).hexdigest()
        return {"ok": True, "sha256": got}

    def op_records_send(
        self, job: str, record: dict[str, Any], confirm: str | None, plan: str | None = None
    ) -> dict[str, Any]:
        _parse_as_the_seat(record, job)
        if self.changed:
            return {"ok": False, "error": "changed"}
        if confirm is None:
            return {"ok": True, "digest": "d" * 16, "plan": "p" * 16}
        assert (confirm, plan) == ("d" * 16, "p" * 16)
        self.sent = record
        return {"ok": True}


def _parse_as_the_seat(record: dict[str, Any], job: str) -> None:
    """The seat writer's own check of the record (jobs/records/send_record.py), where the jobs runner is here."""
    try:
        from jobs.records import send_record  # pyright: ignore[reportMissingImports] - the jobs runner
    except ImportError:
        return
    send_record.parse(record, job, dict(ENVELOPE))


class Agents:
    """The kind's agent runs behind the worker port: the split writes the items, each find names the files."""

    def __init__(self, items: list[str] | None = None, picks: list[list[str]] | None = None) -> None:
        self.items, self.picks = items or ITEMS, picks or [[INTAKE], [CHART]]
        self.keys: list[str] = []

    def run(self, idem_key: str, task: WorkTask) -> WorkerReply:
        key = ":".join(idem_key.split(":")[3:-1])
        self.keys.append(key)
        out = Path(task["out_dir"])
        out.mkdir(parents=True, exist_ok=True)
        if key.startswith("split"):
            (out / "items.json").write_text(json.dumps({"items": [{"asked": a} for a in self.items]}))
        else:
            rows = [{"n": n, "files": f} for n, f in enumerate(self.picks, start=1)]
            (out / "picks.json").write_text(json.dumps({"items": rows}))
        return WorkerReply(ok=True, usage_micros=1_000)


def _lane() -> Any:
    return next(lane for lane in sitting_lanes.LANE_JOBS if lane.lane == "records")


def _run(tmp: Path, seat: Seat, agents: Agents) -> str:
    return _lane().run(
        JOB, home=tmp / JOB, seat=seat, make_worker=lambda: agents, cap_usd=999.0, envelope=dict(ENVELOPE)
    )


def _cap_micros(tmp: Path) -> int:
    st = store.Store(tmp / JOB / "state" / "records" / "state.db")
    try:
        return int(st.conn.execute("SELECT cost_cap FROM runs ORDER BY rowid LIMIT 1").fetchone()[0])
    finally:
        st.conn.close()


def test_a_request_naming_two_files_one_by_page_range_is_found_settled_and_sent_by_the_seats_writer(
    tmp_path: Path,
) -> None:
    seat, agents = Seat(), Agents()
    assert _run(tmp_path, seat, agents) == "delivered"
    ops = seat.ops()
    # The plan before the take, nothing taken until it is read; the files fetched only after the take.
    assert ops.index("records_plan") < ops.index("records_take") < ops.index("pull_files")
    assert agents.keys[:3] == ["split", "find:1", "find:2"]  # the two reads agreed: no third
    # Dry run, then both its digests confirmed; the record is ids, hashes and outcome tokens only.
    assert [a["confirm"] for op, a in seat.calls if op == "records_send"] == [None, "d" * 16]
    sent = seat.sent or {}
    assert sent["job"] == JOB and sent["matter"] == NUMBER
    assert [(i["n"], i["outcome"], [f["id"] for f in i["files"]]) for i in sent["items"]] == [
        (1, "attached", [INTAKE]),
        (2, "attached", [CHART]),
    ]
    shas = {f["id"]: f["sha256"] for f in sent["attach"]}
    assert shas == {f: hashlib.sha256(FILES[f][2]).hexdigest() for f in (INTAKE, CHART)}
    assert not {"pages", "name", "text", "to"} & ({k for i in sent["items"] for k in i} | set(sent))
    # The letter to the carrier was never fetched: only the files an item could be.
    fetched = {f for op, a in seat.calls if op == "pull_files" for f in a["files"]}
    assert OTHER not in fetched
    assert _cap_micros(tmp_path) == int(FIRM_CAP_USD * 1_000_000)  # the firm's own cap, below the kind's
    assert not (tmp_path / JOB / "inputs").exists()  # the matter's files left the workspace
    assert "records_end" not in ops and "records_release" not in ops


def test_a_request_whose_words_name_no_open_matter_is_answered_whole_with_no_run(tmp_path: Path) -> None:
    plan = {"ok": True, "job_id": JOB, "request": BODY, "whole": "no_matter", "matter": None}
    seat, agents = Seat(plan=plan), Agents()
    assert _run(tmp_path, seat, agents) == "delivered"
    assert agents.keys == [] and "pull_files" not in seat.ops()
    assert seat.ops().index("records_take") < seat.ops().index("records_send")
    assert seat.sent == {"job": JOB, "matter": None, "whole": "no_matter", "items": [], "attach": [], "cents": 0}


def test_a_spent_month_takes_nothing(tmp_path: Path) -> None:
    seat, agents = Seat(plan=_plan(monthly_budget_usd=1.0, month_cents_used=100)), Agents()
    assert _run(tmp_path, seat, agents) == "cost_limit:monthly_budget"
    assert "records_take" not in seat.ops() and agents.keys == []


def test_a_file_that_changed_before_the_send_is_held_for_smd_and_nothing_is_sent(tmp_path: Path) -> None:
    seat, agents = Seat(changed=True), Agents()
    assert _run(tmp_path, seat, agents) == records_sitting.CHANGED
    assert [a["confirm"] for op, a in seat.calls if op == "records_send"] == [None]
    assert seat.sent is None and "records_end" not in seat.ops()


def test_a_dry_sitting_drives_a_saved_request_end_to_end_and_writes_nothing_to_the_seat(tmp_path: Path) -> None:
    """The real driver against the stood-in seat for its reads; every write logged and answered as done."""
    inner = Seat()
    inner.op_records_envelope = lambda job: {"ok": True, "job": dict(ENVELOPE)}  # type: ignore[attr-defined]
    inner.op_envelope = lambda job: {"ok": False, "error": "not_queued"}  # type: ignore[attr-defined]
    dry = dry_sitting.DrySeat(inner, tmp_path / "out", layout={"JOBS_PYTHON": "py"})
    end = seat_job.run_job(JOB, home_root=tmp_path / "home", seat=dry, make_worker=lambda: Agents(), cap_usd=30.0)
    assert end == "delivered"
    writes = (tmp_path / "out" / "seat-writes.log").read_text()
    assert "jobs.records.workspace_job take" in writes and "jobs.records.send_by_workspace" in writes
    assert "--confirm" in writes and inner.sent is None  # the dry run reached the seat; the confirm never did
    record = json.loads((tmp_path / "out" / "record.json").read_text())
    assert [i["outcome"] for i in record["items"]] == ["attached", "attached"]


def test_the_records_kind_counts_as_built_and_has_no_revision() -> None:
    assert seat_job.unbuilt(["matter_documents", "revise_matter_documents"]) == ["revise_matter_documents"]
