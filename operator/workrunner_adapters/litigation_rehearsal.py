"""Rehearse one ``litigation_status`` job at $0 on the real runner, over saved matter folders, and decide it.

    python -m workrunner_adapters.rehearse_job --kind litigation_status --src <folder of matter folders>
        [--prior <last list.json>] [--today YYYY-MM-DD] --out <dir> --state <dir> [--worker-cmd "<command>"]

Each folder under --src is one matter, named by its number; every file under it is on the matter. The firm's
system is these folders: the ``plan`` read lays out each matter's readable files (a PDF's pages read with pypdf
where this python has it; a .txt file's pages split at form feeds), each page marked, a page with no text
layer listed as a scan with the original beside it. A file that cannot be read stays in the matter's
inventory and is handed to no read, so the every-file proof fails for it, as on the seat. Every matter is a
full read (the first run on the new rule). Nothing is sent: the staged record is written to
``<out>/staged.json``, and the seat's own deciding code (jobs/litigation/decide.py) decides it here.

--prior is the last list, ``{number: {"read_on": "YYYY-MM-DD", "cells": {cell: {date, file_id, page?}}}}``.

Prints ONE JSON line of codes and counts, never a file's text: the ending, how many matters were read, not
read again and read a third time, each cell outcome's count, how many matters would print Unclear somewhere,
how many cells carry the scan mark, usage and wall time.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import shutil
import time
from pathlib import Path
from typing import Any

from workrunner.core import intake, spend, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.errors import NotSupported
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner_adapters.worker_cli import CliWorker

KIND = "litigation_status"
STAGE = "stage_record"
JOB = "rehearsal"


def pdf_pages(path: Path) -> list[str] | None:
    """A PDF's text, page by page, with pypdf where this python has it (the jobs venv); None when it cannot."""
    try:
        from pypdf import PdfReader  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not
    except ImportError:
        return None
    try:
        return [page.extract_text() or "" for page in PdfReader(str(path)).pages]
    except Exception:  # noqa: BLE001 - an unreadable PDF is handed to no read; the every-file proof then fails
        return None


def file_pages(path: Path) -> list[str] | None:
    """A file's pages as text ("" for a page with no text layer), or None for a file this rehearsal cannot read."""
    suffix = path.suffix.lower()
    if suffix == ".txt":
        return path.read_text(encoding="utf-8", errors="replace").split("\f")
    if suffix == ".pdf":
        return pdf_pages(path)
    return None


def lay_out(src: Path, plan_dir: Path) -> tuple[dict[str, Any], dict[str, dict[str, dict[int, str | None]]]]:
    """The plan the seat would serve, written under ``plan_dir``; and every read page's text, as the seat holds
    it for the deciding code (file id -> page -> text, None for a scan)."""
    matters, pages_by = [], {}
    for folder in sorted(p for p in src.iterdir() if p.is_dir()):
        number, inventory, files = folder.name, [], []
        pages_by[number] = {}
        for path in sorted(p for p in folder.rglob("*") if p.is_file()):
            fid, sha = str(path.relative_to(src)), hashlib.sha256(path.read_bytes()).hexdigest()
            inventory.append({"file_id": fid, "sha256": sha})
            got = file_pages(path)
            if got is None:
                continue
            text_rel = f"texts/{sha}.txt"
            marked = "".join(f"=== PAGE {n} ===\n{t}\n" for n, t in enumerate(got, start=1))
            (plan_dir / text_rel).parent.mkdir(parents=True, exist_ok=True)
            (plan_dir / text_rel).write_text(marked, encoding="utf-8")
            scans = [n for n, t in enumerate(got, start=1) if not t.strip()]
            original = None
            if scans:
                original = f"originals/{sha}{path.suffix.lower()}"
                (plan_dir / original).parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(path, plan_dir / original)
            files.append({"file_id": fid, "name": path.name, "sha256": sha, "text": text_rel, "pages": len(got),
                          "scan_pages": scans, "original": original})  # fmt: skip
            pages_by[number][fid] = {n: (t if t.strip() else None) for n, t in enumerate(got, start=1)}
        matters.append({"matter_id": number, "number": number, "full": True, "inventory": inventory, "files": files})
    plan = {"matters": matters}
    plan_dir.mkdir(parents=True, exist_ok=True)
    (plan_dir / "plan.json").write_text(json.dumps(plan, indent=1), encoding="utf-8")
    return plan, pages_by


class LitigationDoorway:
    """The firm's system as folders: the plan, and the staging."""

    def __init__(self, *, plan_dir: Path, out: Path) -> None:
        self.plan_dir, self.staged = plan_dir, out / "staged.json"

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "plan" and query.get("job") == JOB:
            return {"path": str(self.plan_dir)}
        raise KeyError(f"no read {target!r}")

    def perform(self, idem_key: str, verb: str, target: str, payload: dict[str, Any]) -> dict[str, Any]:
        if verb != STAGE:
            raise NotSupported(f"this rehearsal stages records only, not {verb}")
        self.staged.write_text(json.dumps({"key": idem_key, "record": payload}, indent=1), encoding="utf-8")
        return {"staged": idem_key}

    def lookup(self, idem_key: str) -> dict[str, Any] | None:
        if not self.staged.exists():
            return None
        held = json.loads(self.staged.read_text(encoding="utf-8"))
        return {"staged": idem_key} if held.get("key") == idem_key else None

    def read_back(self, idem_key: str, receipt: dict[str, Any]) -> dict[str, Any]:
        return json.loads(self.staged.read_text(encoding="utf-8"))["record"]


def decided(record: dict[str, Any], pages_by: dict[str, Any], prior: dict[str, Any], today: dt.date) -> dict[str, Any]:
    """The staged record decided by the seat's own code, as counts: each cell outcome, the matters that would
    print Unclear somewhere, the cells marked as read from a scan, and the matters not read again."""
    from jobs.litigation import decide as d  # pyright: ignore[reportMissingImports] - the jobs runner's own code

    outcomes: dict[str, int] = {}
    unclear_matters = scan_cells = 0
    for m in record["matters"]:
        last = prior.get(m["number"]) or {}
        if not m["read"]:
            cells = d.not_reread(last.get("cells"), last.get("read_on"))
        else:
            cells = d.decide(
                d.Matter(
                    reads=[d.namings_from(r) for r in m["reads"]], pages=pages_by.get(m["number"], {}),
                    inventory=m["inventory"], handed=m["handed"], full=bool(m["full"]), today=today,
                    prior=last.get("cells"),
                )
            )  # fmt: skip
        for cell in cells.values():
            outcomes[cell.outcome] = outcomes.get(cell.outcome, 0) + 1
        unclear_matters += any(c.outcome == d.UNCLEAR for c in cells.values())
        scan_cells += sum(1 for c in cells.values() if c.scan)
    return {"cells": outcomes, "matters_unclear": unclear_matters, "scan_cells": scan_cells}


def report(conn: Any, job_id: int, started: float, staged: Path, decide_it: Any) -> dict[str, Any]:
    """The run as codes and counts only."""
    row = store.job(conn, job_id)
    helped = conn.execute("SELECT stop_code FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,))
    found = helped.fetchone()
    record = json.loads(staged.read_text(encoding="utf-8"))["record"] if staged.exists() else {"matters": []}
    matters = record["matters"]
    return {
        "ending": {"state": row["state"], "help": found[0] if found else None},
        "matters": len(matters),
        "read": sum(1 for m in matters if m["read"]),
        "not_reread": sum(1 for m in matters if not m["read"]),
        "third_read": sum(1 for m in matters if len(m["reads"]) > 2),
        "decided": decide_it(record) if matters else None,
        "usage_micros": spend.spend_of(conn, job_id),
        "wall_s": round(time.monotonic() - started, 1),
    }


def _drive(runner: Runner, st: store.Store, job_id: int, deadline: float) -> None:
    while time.monotonic() < deadline:
        runner.tick()
        if str(store.job(st.conn, job_id)["state"]) not in ("queued", "running"):
            return
        if runner.sessions:
            runner.wait_io(0.5)
    raise TimeoutError("the job did not end in time")


def run(args: argparse.Namespace, pack_kinds: Path) -> dict[str, Any]:
    started = time.monotonic()
    out, state = Path(args.out), Path(args.state)
    out.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    _plan, pages_by = lay_out(Path(args.src), out / "plan")
    prior = json.loads(Path(args.prior).read_text(encoding="utf-8")) if args.prior else {}
    today = dt.date.fromisoformat(args.today) if args.today else dt.date.today()
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway = LitigationDoorway(plan_dir=out / "plan", out=out)
    ports.worker = CliWorker(args.worker_cmd)
    st = store.Store(state / "state.db")
    registry = Registry([pack_kinds])
    if registry.get(KIND) is None:
        raise SystemExit(f"the pack's kind did not load: {[(r.code, r.detail) for r in registry.refused]}")
    job_id = intake.submit(
        st, registry, kind=KIND, inputs={"job": JOB}, routine_id="rehearsal", reply_to="requester",
        now=SystemClock().now(), cost_cap_micros=int(args.cap_usd * 1_000_000),
    )  # fmt: skip
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, time.monotonic() + args.timeout_s)
    finally:
        runner.close()
    return report(st.conn, job_id, started, out / "staged.json", lambda rec: decided(rec, pages_by, prior, today))


__all__ = ["LitigationDoorway", "decided", "file_pages", "lay_out", "report", "run"]
