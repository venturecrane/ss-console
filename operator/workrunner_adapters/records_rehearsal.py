"""Rehearse one ``matter_documents`` job at $0 on the real runner, over a saved matter folder and listing.

    python -m workrunner_adapters.rehearse_job --kind matter_documents --src <matter files dir>
        [--index <listing.json>] --ask-file <the request email's text> [--subject "<subject>"] --matter <number>
        --out <dir> --state <dir> [--worker-cmd "<command>"]

The runner, the law pack's kind and the agent program (worker_cli.py) run as on the firm's workspace; the
firm's system is a folder: ``listing`` is --index (rows ``{id, name, folder, type?, size?, path?}``, ``path``
under --src, defaulting to ``<folder>/<name>``) or, without it, every file under --src by its path. Nothing is
sent: the staged record is written to ``<out>/staged.json``.

ITS AGENT RUN IS A MODEL RUN: on a client workspace the default agent runs on the firm's own metered key
(the claude shim), and a command given may bill anything, so there the rehearsal is refused before its agent
runs (paid_guard.py); it is $0 only on a Machine with no client key.

Prints ONE JSON line of codes and counts, never a file's text: the ending, each item's outcome, the file ids it
settled on, how its reads agreed, the attached file ids, usage and wall time.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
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
from workrunner_adapters.paid_guard import refuse_on_client_key

KIND = "matter_documents"
STAGE = "stage_record"
_PAGE_OBJECT = re.compile(rb"/Type\s*/Page(?![a-zA-Z])")


def listing(src: Path, index: Path | None) -> list[dict[str, Any]]:
    """The matter's listing as the rehearsal serves it, each row with the path of its file under ``src``."""
    rows: list[dict[str, Any]]
    if index is None:
        files = sorted(p for p in src.rglob("*") if p.is_file())
        rows = [{"id": str(p.relative_to(src)), "name": p.name, "folder": str(p.parent.relative_to(src)).strip(".")}
                for p in files]  # fmt: skip
    else:
        rows = [dict(r) for r in json.loads(index.read_text(encoding="utf-8"))]
    for r in rows:
        rel = str(r.get("path") or Path(str(r.get("folder") or "")) / str(r["name"]))
        path = src / rel
        r["path"] = str(path)
        r.setdefault("type", path.suffix.lower().lstrip("."))
        r.setdefault("size", path.stat().st_size if path.is_file() else 0)
    return rows


def page_count(path: Path) -> int | None:
    """A PDF's pages, read with pypdf where the python has it (the jobs venv), else by counting its page
    objects (a plain PDF, as a test writes one); None when it cannot be read."""
    from workrunner_adapters.chron_records import KNOWN, PDF, ending

    if not path.is_file() or ending(path, KNOWN) != PDF:  # a fetched file is named as the firm listed it
        return None
    return pdf_pages(path)


def pdf_pages(path: Path) -> int | None:
    """A PDF's pages, whatever the file is named."""
    try:
        from pypdf import PdfReader  # pyright: ignore[reportMissingImports] - the jobs venv has it; CI may not
    except ImportError:
        found = len(_PAGE_OBJECT.findall(path.read_bytes()))
        return found or None
    try:
        return len(PdfReader(str(path)).pages)
    except Exception:  # noqa: BLE001 - an unreadable PDF has no page count; the kind refuses a cut from it
        return None


class RecordsDoorway:
    """The firm's system as a folder: its listing, the files a run may open, their facts, and the staging."""

    def __init__(self, *, matter: str, rows: list[dict[str, Any]], out: Path) -> None:
        self.matter, self.out = matter, out
        self.rows = {str(r["id"]): r for r in rows}
        self.staged = out / "staged.json"

    def _files(self, query: dict[str, Any]) -> list[dict[str, Any]]:
        if query.get("matter") != self.matter:
            raise KeyError(f"no matter {query.get('matter')!r}")
        return [self.rows[str(f)] for f in query.get("files") or []]

    def read(self, target: str, query: dict[str, Any]) -> Any:
        if target == "listing" and query.get("matter") == self.matter:
            served = self.out / "listing.json"
            keys = ("id", "name", "folder", "type", "size")
            served.write_text(json.dumps([{k: r[k] for k in keys} for r in self.rows.values()]), encoding="utf-8")
            return {"path": str(served)}
        if target == "matter_files":
            rows = self._files(query)
            # One folder per set of files asked for, each file under its folder and name as the listing has them.
            folder = self.out / "opened" / hashlib.sha256(json.dumps([r["id"] for r in rows]).encode()).hexdigest()[:12]
            for r in rows:
                placed = folder / str(r.get("folder") or "") / str(r["name"])
                placed.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(r["path"], placed)
            folder.mkdir(parents=True, exist_ok=True)
            return {"path": str(folder)}
        if target == "file_facts":
            facts = {}
            for r in self._files(query):
                path = Path(r["path"])
                sha = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
                facts[str(r["id"])] = {"sha256": sha, "page_count": page_count(path)}
            return {"facts": facts}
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


def _drive(runner: Runner, st: store.Store, job_id: int, deadline: float) -> None:
    while time.monotonic() < deadline:
        runner.tick()
        if str(store.job(st.conn, job_id)["state"]) not in ("queued", "running"):
            return
        if runner.sessions:
            runner.wait_io(0.5)
    raise TimeoutError("the job did not end in time")


def report(conn: Any, job_id: int, started: float) -> dict[str, Any]:
    """The run as codes and counts only."""
    row = store.job(conn, job_id)
    helped = conn.execute("SELECT stop_code FROM help_requests WHERE job_id = ? AND state = 'open'", (job_id,))
    results = {str(s): json.loads(v) for s, v in conn.execute(
        "SELECT step, result_json FROM step_results WHERE job_id = ?", (job_id,))}  # fmt: skip
    settled = results.get("stage") or {}
    by_outcome: dict[str, int] = {}
    for item in settled.get("items") or []:
        by_outcome[item["outcome"]] = by_outcome.get(item["outcome"], 0) + 1
    found = helped.fetchone()
    return {
        "ending": {"state": row["state"], "help": found[0] if found else None},
        "whole": settled.get("whole"),
        "items": len(settled.get("items") or []),
        "by_outcome": by_outcome,
        "picked": {str(i["n"]): [f["id"] for f in i.get("files") or []] for i in settled.get("items") or []},
        "agreement": {str(i["n"]): i.get("agree") for i in settled.get("items") or []},
        "attached": [f["id"] for f in settled.get("attach") or []],
        "usage_micros": spend.spend_of(conn, job_id),
        "wall_s": round(time.monotonic() - started, 1),
    }


def run(args: argparse.Namespace, pack_kinds: Path) -> dict[str, Any]:
    started = time.monotonic()
    out, state = Path(args.out), Path(args.state)
    out.mkdir(parents=True, exist_ok=True)
    state.mkdir(parents=True, exist_ok=True)
    rows = listing(Path(args.src), Path(args.index) if args.index else None)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    ports.doorway = RecordsDoorway(matter=args.matter, rows=rows, out=out)
    refuse_on_client_key("rehearse_job --kind matter_documents")  # the agent's run would bill the firm's key
    ports.worker = CliWorker(args.worker_cmd)
    st = store.Store(state / "state.db")
    registry = Registry([pack_kinds])
    if registry.get(KIND) is None:
        raise SystemExit(f"the pack's kind did not load: {[(r.code, r.detail) for r in registry.refused]}")
    inputs = {"matter": args.matter, "ask": Path(args.ask_file).read_text(encoding="utf-8")}
    if args.subject:
        inputs["subject"] = args.subject
    job_id = intake.submit(
        st, registry, kind=KIND, inputs=inputs, routine_id="rehearsal", reply_to="requester",
        now=SystemClock().now(), cost_cap_micros=int(args.cap_usd * 1_000_000),
    )  # fmt: skip
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, time.monotonic() + args.timeout_s)
    finally:
        runner.close()
    return report(st.conn, job_id, started)


__all__ = ["RecordsDoorway", "listing", "page_count", "report", "run"]
