"""Rehearse one ``demand_letter`` job at $0 on the real runner, over a saved matter folder.

    python -m workrunner_adapters.rehearse_job --kind demand_letter --src <matter files dir>
        --firm <demand inputs dir, holding demand-firm.yaml> --facts <matter record .json> --ask "<words>"
        --matter <number> [--base <firm base .docx>] [--examples <dir>] [--rules <file>] [--roster <dir>]
        [--wants gap_audit,demand] --out <dir> --state <dir> [--worker-cmd "<command>"]

The lay-out runs first, in code, exactly as the job's lay-out on the firm's system will
(jobs/demand/workspace_layout.py over ``<out>/layout``): the folder is the pull (``corpus_from_folder``), the
matter record is --facts (the fields jobs/demand/facts.py reads from the case system), the firm's premise
phrase lists, domains and attorneys are --firm, the roster is --roster or none. Then the runner, the law
pack's kind and the agent program (worker_cli.py, the default agent) run as on the firm's
workspace; the firm's system is a folder (rehearse_job.FolderDoorway) whose filing copies each document into
``<out>/filed/``. Nothing is sent anywhere.

ITS AGENT RUN IS A MODEL RUN: on a client workspace the default agent runs on the firm's own metered key
(the claude shim), and a command given may bill anything, so there the rehearsal is refused before its agent
runs (paid_guard.py); it is $0 only on a Machine with no client key.

Prints ONE JSON line of codes and counts, never a document's text: the ending, the lay-out's decision, each
document filed with its role, the bills' counts, the gap audit's lines, the fields left blank, the check's
findings by code, usage and wall time. Needs the jobs runner importable (the jobs venv).
"""

from __future__ import annotations

import argparse
import json
import shutil
import time
from pathlib import Path
from typing import Any

from workrunner.core import intake, spend, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.worker import Worker
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner_adapters.accounts import MachineAccounts
from workrunner_adapters.rehearse_job import FolderDoorway, _drive, _results, base_from_examples
from workrunner_adapters.worker_cli import CliWorker
from workrunner_adapters.paid_guard import refuse_on_client_key

KIND = "demand_letter"
LAYOUT = "demand_layout"


class DemandDoorway(FolderDoorway):
    """The rehearsal's doorway with the lay-out's folder: the whole of it for code, its scan/ part for the run
    that transcribes (an agent run never reads the rest: it holds the walled documents' text)."""

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == LAYOUT and query.get("matter") == self.matter and query.get("part") == "scan":
            return {"path": str(self.folders[LAYOUT] / "scan")}
        return super().read(target, query)


def lay_out(args: argparse.Namespace, data: Path) -> dict[str, Any]:
    """The lay-out over --src, in the jobs runner's own code (imported here: it needs the jobs venv)."""
    from jobs.demand import firm as firm_mod  # pyright: ignore[reportMissingImports] - the jobs runner
    from jobs.demand import workspace_layout  # pyright: ignore[reportMissingImports] - the jobs runner
    from operator_connector_sdk.library import roster as roster_mod  # pyright: ignore[reportMissingImports] - the sdk

    firm = firm_mod.load(args.firm)
    facts = json.loads(Path(args.facts).read_text(encoding="utf-8"))
    roster = roster_mod.load(args.roster) if args.roster else roster_mod.Roster(roster_mod.ABSENT)
    workspace_layout.corpus_from_folder(Path(args.src), data, firm, set(facts.get("client_emails") or []))
    now = time.localtime()
    job = {
        "matter_number": str(args.matter),
        "job_id": f"rehearsal-{args.matter}",
        "pulled_on": time.strftime("%Y-%m-%d", now),
        "today": f"{time.strftime('%B', now)} {now.tm_mday}, {now.tm_year}",
        "stamp": time.strftime("%m-%d-%y", now),
    }
    return workspace_layout.lay_out(
        data, firm=firm, facts=facts, request=args.ask, roster=roster, job=job, wants=wants(args), log=lambda _m: None
    )


def wants(args: argparse.Namespace) -> tuple[str, ...]:
    named = [w.strip() for w in str(args.wants or "").split(",") if w.strip()]
    return tuple(d for d in ("gap_audit", "demand") if d in named) or ("gap_audit", "demand")


def _folders(args: argparse.Namespace, out: Path, data: Path) -> dict[str, Path]:
    base, examples = out / "base", Path(args.examples) if args.examples else out / "no-examples"
    base.mkdir(parents=True, exist_ok=True)
    examples.mkdir(parents=True, exist_ok=True)
    if args.base:
        shutil.copy2(args.base, base / Path(args.base).name)
    base_from_examples(base, examples)
    rules = Path(args.rules) if args.rules else out / "rules.txt"
    if not args.rules:
        rules.write_text("", encoding="utf-8")
    return {"firm_base": base, "examples": examples, "rules": rules, LAYOUT: data}


def report(conn: Any, job_id: int, started: float, laid: dict[str, Any], filed: Path) -> dict[str, Any]:
    """The run as codes and counts only."""
    row = store.job(conn, job_id)
    wait = conn.execute("SELECT code FROM waits WHERE job_id = ? AND state = 'open'", (job_id,)).fetchone()
    helped = conn.execute(
        "SELECT stop_code FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,)
    ).fetchone()
    results = _results(conn, job_id)
    charges = (results.get("bills") or {}).get("charges") or []
    check = results.get("check") or {}
    receipts = json.loads((filed / "receipts.json").read_text()) if (filed / "receipts.json").is_file() else {}
    return {
        "ending": {"state": row["state"], "question": wait[0] if wait else None, "help": helped[0] if helped else None},
        "layout": {"stop": (laid.get("stop") or {}).get("code"), "coverage": bool(laid.get("coverage_md")),
                   "variant": laid.get("variant"), "documents": len(laid.get("documents") or []),
                   "walled": len(laid.get("walled") or [])},
        "path": (results.get("layout") or {}).get("path"),
        "filed": sorted([r.get("role"), r.get("name")] for r in receipts.values()),
        "bills": {"charges": len(charges), "admitted": sum(1 for c in charges if c.get("agreed")),
                  "total_cents": (results.get("bills") or {}).get("total")},
        "gap_lines": len((results.get("gap") or {}).get("rows") or []),
        "blank_fields": ((results.get("draft") or {}).get("fill") or {}).get("blank"),
        "findings_first_check": sorted({f["code"] for f in check.get("findings") or []}),
        "noted": sorted({f["code"] for f in check.get("noted") or []}),
        "usage_micros": spend.spend_of(conn, job_id),
        "wall_s": round(time.monotonic() - started, 1),
    }  # fmt: skip


def run(args: argparse.Namespace, pack_kinds: Path, worker: Worker | None = None) -> dict[str, Any]:
    started = time.monotonic()
    out, state = Path(args.out), Path(args.state)
    data = out / "layout"
    laid = lay_out(args, data)
    state.mkdir(parents=True, exist_ok=True)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    folders = _folders(args, out, data)
    ports.doorway = DemandDoorway(matter=str(args.matter), folders=folders, filed=out / "filed", state_dir=state)
    accounts = MachineAccounts.detect() if args.move_accounts and not args.worker_cmd else None
    if worker is None:  # the real agent: a model run, refused where it bills the firm's key
        refuse_on_client_key("rehearse_job --kind demand_letter")
        worker = CliWorker(args.worker_cmd, accounts=accounts)
    ports.worker = worker
    st = store.Store(state / "state.db")
    registry = Registry([pack_kinds])
    if registry.get(KIND) is None:
        raise SystemExit(f"the pack's kind did not load: {[(r.code, r.detail) for r in registry.refused]}")
    job_id = intake.submit(
        st, registry, kind=KIND, inputs={"matter": str(args.matter), "ask": args.ask, "wants": list(wants(args))},
        routine_id="rehearsal", reply_to="requester", now=SystemClock().now(),
        cost_cap_micros=int(args.cap_usd * 1_000_000),
    )  # fmt: skip
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, time.monotonic() + args.timeout_s)
    finally:
        runner.close()
    return report(st.conn, job_id, started, laid, out / "filed")
