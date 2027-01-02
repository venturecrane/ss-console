"""A delivered chronology replayed through the direct-call route at $0: every call served from the answer the old
task's own agent session recorded, never from a model.

    python -m document_deliverables.support.chron_replay --job <seat task id> --from <old task home> --out <dir>
        --seat-app <app> --repo <checkout> [--unit <unit>] [--serve-reshaped] [--timeout-s N]
    python -m document_deliverables.support.chron_replay --list ~/workrunner      (the task homes it can read, ids only)

WHY (the Supervisor, 2026-12-11: #4561 clears on a $0 replay). The direct route (packs/law_ca/chronology/
direct.py) asks the same questions as the session route, one call each. A replay proves it on real delivered
tasks: the old task's recorded answers (its ``state/<unit>/state.db`` calls and their kept files, which the
workspace keeps 30 days after delivery) are fed to the new route, and the two chronologies are compared.

WHAT IS SERVED (``ReplayModel``, ``ReplayWorker``):

* a direct call is served the old run's answer of the same key only when its request is the old run's
  UNCHANGED: the same brief (``direct.system`` of the old brief) and the same input files, byte for byte (each
  file's sha256 against the old run's kept reference); counted ``served``;
* a follow-up turn (the gap pass, now a second turn on the facts call's pages) changed shape: it is
  ``unreplayable``, unless ``--serve-reshaped`` asks for it to be served the old gap run's answer, counted
  ``reshaped`` apart, so a run can reach the end and be scored;
* an agent session (the form, the composed chronology) is served the old run of the same key and the same
  request hash;
* anything else (no old answer, an input that differs, a key the old route never had) is ``unreplayable``:
  the call raises, the step fails, the run stops, and NO model is called (fail closed).

THE MATTER. A delivered task's inputs were removed at delivery (seat_home ``keep_as_delivered``), so the
matter is laid out again exactly as a sitting does (chron_layout ``lay_out``: the seat's own read-only pulls,
never ``chron_take``), into ``<out>/inputs``. Filing goes to ``<out>/filed`` (case_folder ``CaseDoorway``):
nothing reaches the seat, the matter or a mailbox. An update task is not replayed (``update_not_replayed``).

THE OUTPUT, codes and counts only (``<out>/replay.json``, also printed): per unit, the served, reshaped and
unreplayable counts by stage, the unreplayable keys, the new run's ending, and the bar's measure (missing and
wrong counts) of the old run and the new; ``<out>/<unit>/visits-old.json`` and ``visits-new.json`` in
case_folder's shape, for the answer-key scorer (chron_keymatch.py).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
import sys
import time
from collections import Counter
from pathlib import Path
from typing import Any

from packs.law_ca.chronology import direct as DR
from document_deliverables.runs.core import intake, kept, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.ports.model import ModelReply
from document_deliverables.runs.ports.worker import WorkerReply
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports

KIND = "medical_chronology"
_ANSWER = re.compile(r"write OUT/(\S+?), write no file")
_HEAD = re.compile(r"^=== inputs/(.+?) ===\n?", re.S)


class Unreplayable(KeyError):
    """A call the old task holds no unchanged answer for: the step fails, and no model is called."""


def _parts(idem_key: str) -> tuple[str, str]:
    """(call key, request hash prefix) of a runner idem key ``<task>:<gen>:<step>:<call key>:<hash16>``."""
    parts = idem_key.split(":")
    return ":".join(parts[3:-1]), parts[-1]


class OldTask:
    """The old task's recorded runs: its calls and their kept files, read only."""

    def __init__(self, state_dir: Path) -> None:
        self.state_dir = state_dir
        self.conn = sqlite3.connect(f"file:{state_dir / 'state.db'}?mode=ro", uri=True)
        self.conn.row_factory = sqlite3.Row
        row = self.conn.execute("SELECT id, inputs_json FROM jobs WHERE kind = ? ORDER BY id", (KIND,)).fetchone()
        if row is None:
            raise SystemExit(f"no {KIND} task in {state_dir}")
        self.task_id, self.inputs = int(row["id"]), dict(json.loads(row["inputs_json"]))

    def runs(self, key: str) -> list[sqlite3.Row]:
        return list(self.conn.execute(
            "SELECT request_hash, request_json, reply_json FROM calls WHERE job_id = ? AND call_key = ? "
            "AND reply_json IS NOT NULL ORDER BY id DESC", (self.task_id, key)))  # fmt: skip

    def file(self, ref: dict[str, Any]) -> bytes:
        return kept.read_kept(self.state_dir, self.task_id, ref)

    def results(self) -> dict[str, Any]:
        rows = self.conn.execute(
            "SELECT step, result_json FROM step_results WHERE job_id = ? ORDER BY generation", (self.task_id,)
        )
        return {str(r["step"]): json.loads(r["result_json"]) for r in rows if r["result_json"]}


class ReplayModel:
    """The Model port of a replay: each direct call served from the old task's unchanged run, or refused."""

    def __init__(self, old: OldTask, serve_reshaped: bool = False) -> None:
        self.old, self.serve_reshaped = old, serve_reshaped
        self.counts: dict[str, Counter[str]] = {"served": Counter(), "reshaped": Counter(), "unreplayable": Counter()}
        self.unreplayable: list[str] = []

    def price(self, request: dict[str, Any]) -> int:
        return 0

    def call(self, idem_key: str, request: dict[str, Any]) -> ModelReply:
        key = _parts(idem_key)[0]
        answer = _ANSWER.search(str(request.get("system") or ""))
        name = answer.group(1) if answer else ""
        reshaped = len(request.get("messages") or []) != 1
        for row in self.old.runs(key):
            old = json.loads(row["request_json"] or "{}")
            if reshaped and self.serve_reshaped or not reshaped and self._unchanged(old, request, name):
                self.counts["reshaped" if reshaped else "served"][DR.stage(key)] += 1
                return self._answer(json.loads(row["reply_json"]), name)
        self.counts["unreplayable"][DR.stage(key)] += 1
        self.unreplayable.append(key)
        raise Unreplayable(f"unreplayable: {key}")

    def call_many(self, pairs: list[tuple[str, dict[str, Any]]]) -> list[ModelReply]:
        return [self.call(k, q) for k, q in pairs]

    def _unchanged(self, old: dict[str, Any], request: dict[str, Any], name: str) -> bool:
        if "brief" not in old or DR.system(str(old["brief"]), name) != request.get("system"):
            return False
        was = {str(r.get("name")): str(r.get("sha256")) for r in old.get("reads") or [] if isinstance(r, dict)}
        return bool(was) and was == shas_of(request)

    def _answer(self, wire: dict[str, Any], name: str) -> ModelReply:
        content = wire.get("content") or {}
        ref = next((f for f in content.get("files") or [] if f.get("name") == name), None)
        if not content.get("ok") or ref is None:
            return ModelReply({"text": "", "json": None, "stop_reason": "end_turn"}, 0, {"replayed": 1})
        raw = self.old.file(ref).decode("utf-8")
        try:
            data = json.loads(raw)
        except ValueError:
            data = None
        return ModelReply({"text": raw, "json": data, "stop_reason": "end_turn"}, 0, {"replayed": 1})


def shas_of(request: dict[str, Any]) -> dict[str, str]:
    """Each input file a direct call carries, by name: the sha256 of its text, or its picture's kept sha256."""
    out, name = {}, ""
    for block in (request.get("messages") or [{}])[0].get("content") or []:
        if block.get("type") == "image":
            out[name] = str(block["kept"]["sha256"])
            continue
        m = _HEAD.match(str(block.get("text") or ""))
        if m:
            name = m.group(1)
            body = block["text"][m.end() :]
            if body or block["text"].endswith("\n"):
                out[name] = hashlib.sha256(body.encode("utf-8")).hexdigest()
    return out


class ReplayWorker:
    """The Worker port of a replay: an agent session served the old run of the same key and request, or refused."""

    metered = False

    def __init__(self, old: OldTask) -> None:
        self.old = old
        self.counts: Counter[str] = Counter()
        self.unreplayable: list[str] = []

    def run(self, idem_key: str, task: dict[str, Any]) -> WorkerReply:
        key, prefix = _parts(idem_key)
        for row in self.old.runs(key):
            if str(row["request_hash"]).startswith(prefix):
                content = json.loads(row["reply_json"]).get("content") or {}
                out, files = Path(task["out_dir"]), []
                for ref in content.get("files") or []:
                    data = self.old.file(ref)
                    target = out / str(ref["name"])
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_bytes(data)
                    files.append({"name": str(ref["name"]), "sha256": ref["sha256"], "size": len(data)})
                self.counts[DR.stage(key)] += 1
                return WorkerReply(bool(content.get("ok")), files, {}, 0, content.get("error_code"))
        self.unreplayable.append(key)
        raise Unreplayable(f"unreplayable: {key}")


def _bar(results: dict[str, Any]) -> dict[str, Any]:
    """The bar's measure as a run recorded it: counts only."""
    got = (results.get("measure") or {}).get("bar") or {}
    return {k: v for k, v in got.items() if isinstance(v, int | float | bool)}  # never a named miss


def replay_unit(old_state: Path, out: Path, folders: dict[str, Path], serve_reshaped: bool, timeout_s: float,
                tools: Any) -> dict[str, Any]:  # fmt: skip
    """One client's task replayed: its counts, its ending and both runs' bar measures."""
    from document_deliverables.support.case_folder import CaseDoorway, visits_record
    from document_deliverables.support.rehearse_task import PACK_KINDS

    old = OldTask(old_state)
    state = out / "state"
    state.mkdir(parents=True, exist_ok=True)
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    model, worker = ReplayModel(old, serve_reshaped), ReplayWorker(old)
    ports.model, ports.worker = model, worker  # type: ignore[assignment] - the replay's own ports
    door = CaseDoorway(matter=str(old.inputs["matter"]), folders=folders, filed=out / "filed", state_dir=state,
                       tools=tools)  # fmt: skip
    door.route = {"direct": True, "batch": []}
    ports.doorway = door
    st = store.Store(state / "state.db")
    registry = Registry([PACK_KINDS])
    inputs = {**old.inputs, "pages_left": 10**9}  # a replay is billed nothing: never asks the allowance question
    task_id = intake.submit(st, registry, kind=KIND, inputs=inputs, routine_id="replay", reply_to="requester",
                           now=SystemClock().now(), cost_cap_micros=1)  # fmt: skip
    runner = Runner(Runtime(st, registry, ports, state), slots=1)
    runner.start()
    try:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline and str(store.task(st.conn, task_id)["state"]) in ("queued", "running"):
            runner.tick()
            if runner.sessions:
                runner.wait_io(0.5)
    finally:
        runner.close()
    rows = st.conn.execute("SELECT step, result_json FROM step_results WHERE job_id = ?", (task_id,))
    new = {str(r[0]): json.loads(r[1]) for r in rows if r[1]}
    olds = old.results()
    (out / "visits-old.json").write_text(json.dumps(visits_record(olds), indent=1), encoding="utf-8")
    (out / "visits-new.json").write_text(json.dumps(visits_record(new), indent=1), encoding="utf-8")
    helped = st.conn.execute("SELECT step, stop_code FROM help_requests WHERE job_id = ?", (task_id,)).fetchall()
    return {
        "ending": str(store.task(st.conn, task_id)["state"]),
        "help": [list(h) for h in helped],
        "served": dict(model.counts["served"]), "reshaped": dict(model.counts["reshaped"]),
        "unreplayable": dict(model.counts["unreplayable"]), "sessions_served": dict(worker.counts),
        "unreplayable_keys": sorted({*model.unreplayable, *worker.unreplayable}),
        "bar_old": _bar(olds), "bar_new": _bar(new),
    }  # fmt: skip


def lay_out_matter(args: argparse.Namespace, old_home: Path, out: Path, tools: Any) -> tuple[Any, str | None]:
    """The matter laid out again as a sitting lays it out, through the seat's read-only pulls."""
    from document_deliverables.support.chron_layout import lay_out
    from document_deliverables.seat.calls.seat_calls import RealSeat
    from document_deliverables.seat.calls.seat_chron_task import ENVELOPE, Sitting

    env = json.loads((old_home / ENVELOPE).read_text(encoding="utf-8"))
    if env.get("update"):
        return None, "update_not_replayed"
    seat = RealSeat(args.seat_app, Path(args.repo), log=lambda line: print(line, file=sys.stderr),
                    scratch=out / "scratch")  # fmt: skip
    s = Sitting(args.task, out, seat, env, {"limits": {}})
    return s, lay_out(s, tools)


def run(args: argparse.Namespace, tools: Any = None) -> dict[str, Any]:
    from document_deliverables.support import chron_records
    from document_deliverables.support.chron_layout import s_folders

    old_home, out = Path(args.from_home), Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    tools = tools or chron_records.Poppler()
    s, why = lay_out_matter(args, old_home, out, tools)
    report: dict[str, Any] = {"task": args.task, "units": {}}
    if why:
        report["ending"] = why
    else:
        units = [u for u in s.units if args.unit in (None, str(u["unit"]))]
        for u in units:
            name = str(u["unit"])
            report["units"][name] = replay_unit(old_home / "state" / name, out / name, s_folders(out / "inputs"),
                                                args.serve_reshaped, args.timeout_s, tools)  # fmt: skip
    shutil.rmtree(out / "scratch", ignore_errors=True)
    (out / "replay.json").write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8")
    return report


def listing(root: Path) -> list[dict[str, Any]]:
    """Every task home under ``root`` a replay can read: a chronology's (its envelope), with its delivery date,
    whether it is an update, and per client how many recorded runs its state holds. Ids and counts only."""
    out = []
    for home in sorted(p for p in root.iterdir() if p.is_dir() and (p / "envelope.json").is_file()):
        env = json.loads((home / "envelope.json").read_text(encoding="utf-8"))
        if "units" not in env:
            continue
        runs = {}
        for unit in env["units"]:
            db = home / "state" / str(unit["unit"]) / "state.db"
            if db.is_file():
                conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
                runs[str(unit["unit"])] = int(conn.execute("SELECT COUNT(*) FROM calls").fetchone()[0])
                conn.close()
        delivered = home / ".DELIVERED"
        out.append({"task": home.name, "delivered": delivered.read_text().strip() if delivered.is_file() else "",
                    "update": bool(env.get("update")), "recorded_runs": runs})  # fmt: skip
    return out


def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(prog="chron_replay", description=(__doc__ or "").split("\n\n")[0])
    p.add_argument("--list", dest="list_root", default=None, help="list the replayable task homes under this folder")
    p.add_argument("--task", "--job", help="the seat task id of the delivered chronology")
    p.add_argument("--from", dest="from_home", help="its job home (~/workrunner/<job>)")
    p.add_argument("--out")
    p.add_argument("--seat-app")
    p.add_argument("--repo")
    p.add_argument("--unit", default=None, help="one client of a joint matter (default: every client)")
    p.add_argument("--serve-reshaped", action="store_true", help="serve a reshaped call the old answer, apart")
    p.add_argument("--timeout-s", type=float, default=7200.0)
    args = p.parse_args(argv)
    if args.list_root:
        print(json.dumps(listing(Path(args.list_root)), indent=1))
        return 0
    if not all((args.task, args.from_home, args.out, args.seat_app, args.repo)):
        p.error("--job, --from, --out, --seat-app and --repo are required for a replay")
    print(json.dumps(run(args), sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
