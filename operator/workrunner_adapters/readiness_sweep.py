"""One $0 sweep: every switched-on kind's saved past real requests replayed through today's code, on the firm's
ops workspace, and each kind's READY gates read. Nothing is filed, sent or paid for.

    python -m workrunner_adapters.readiness_sweep --firm <slug> [--kinds k1,k2] [--limit N] --out <dir>
        [--home ~/workrunner] [--cases ~/cases] [--logs ~/logs] [--repo ~/dev/ss-console] [--timeout-s N]

Run it ON the firm's workspace (docs/runbooks/operator/readiness-sweep.md): the client's documents are read
there and never leave it. For every kind in the firm's ``workrunner.enabled_kinds`` (ops-machine/
workspaces.json), or the ``--kinds`` given:

1. THE SAVED REQUESTS. Each job home the work runner kept (``--home``: a document job's runner state, a
   lane's kept envelope; delivered work is kept 30 days, a held job until it is finished) and each miss case
   saved with its job copy (``--cases``, ops-case-save), sorted to that kind. A request that needed hand work
   comes first: a saved miss case, or a job whose last sitting (``--logs``, ``WORKRUNNER_END``) ended any way
   but delivered or still going. ``--limit`` per kind (default 10), so a kind with a hand-work request always
   replays at least one, and the sweep can fail.
2. EACH REPLAY (readiness_replay.py): the dry sitting on the job's saved answers, its own scratch home under
   ``--out``. Its outcome: ``reached_filing`` (the dry sitting delivered: every filing and the delivery record
   made, logged, not sent), ``stopped`` (by its ending code: a declared stop, a question, a hold;
   ``replay_no_saved_answer`` when today's code asked a call the old run never made), ``crashed`` (an
   exception escaped, or a step failed with one: the exception's class and where, never its message), or
   ``not_replayable`` (the seat no longer keeps the job's envelope: ``envelope_*``). A litigation job is
   replayed the same way: its child runs on the dry seat backend and the stub model client (litigation_dry.py),
   with its past run's saved reads, on a copy of the lane's data the sweep makes once in its own scratch
   (``<out>/lane-data``): ``delivered`` reached filing, ``could_not:<stage>`` stopped at that stage.
3. THE GATES (readiness_gates.py): load (refused at load is shown with its code), checkout against
   origin/main, lane proof, firm files, model key presence, the lane.

The answer: one line per kind on stdout and ``<out>/readiness.json``, codes, counts and job ids only. A kind
with no saved request says ``no_saved_requests`` with 0 replayed, never ok. Exit 0 only when every swept
kind replayed at least one request and every replay reached filing.
"""

from __future__ import annotations

import argparse
import json
import re
import shutil
import sqlite3
import sys
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from workrunner.core.registry import Registry
from workrunner_adapters import readiness_gates as gates
from workrunner_adapters import readiness_replay, seat_chron_job, seat_job
from workrunner_adapters.stub_worker import state_dbs

OPERATOR = Path(__file__).resolve().parents[1]
WORKSPACES = OPERATOR / "ops-machine" / "workspaces.json"
#: Endings that are not hand work: delivered, or a sitting still going on its own.
NOT_HAND = ("delivered", "already_delivered", "continue:", "waiting_usage:", "waiting_allowance:", "awaiting_firm:")
CODE = re.compile(r"^[a-z0-9_][a-z0-9_:.,+-]{0,95}$")
STEP_FAILED = re.compile(r"^step (\S+) failed: ([A-Za-z_][\w.]*):", re.M)
DEFECT = re.compile(r"^\d+ job \S+: ([A-Za-z_][\w.]*):", re.M)


@dataclass
class Saved:
    job_id: str
    kind: str
    home: Path
    hand_work: bool
    mtime: float


# -- the saved requests -------------------------------------------------------------------------------


def lane_kinds() -> dict[str, str]:
    """A lane's kept envelope file (each lane module's own name for it) -> the switched-on kind of its jobs."""
    from workrunner_adapters import demand_sitting, litigation_sitting, negotiation_sitting, records_sitting

    return {
        negotiation_sitting.ENVELOPE: seat_job.NEGOTIATION,
        demand_sitting.ENVELOPE: seat_job.DEMAND,
        records_sitting.ENVELOPE: seat_job.RECORDS,
        litigation_sitting.ENVELOPE: seat_job.LITIGATION,
    }


def kind_of_home(home: Path) -> str | None:
    """The switched-on kind a saved job home is of, from its kept envelope or its runner state."""
    from workrunner_adapters.sitting_lanes import lane_of_home

    lane = lane_of_home(home)
    if lane is not None:
        if lane.envelope_file == seat_chron_job.ENVELOPE:
            env = json.loads((home / lane.envelope_file).read_text(encoding="utf-8"))
            return f"revise_{seat_job.CHRONOLOGY}" if env.get("update") else seat_job.CHRONOLOGY
        return lane_kinds().get(lane.envelope_file)
    dbs = state_dbs(home)
    if not dbs:
        return None
    conn = sqlite3.connect(f"file:{dbs[0]}?mode=ro", uri=True)
    try:
        row = conn.execute("SELECT kind, inputs_json FROM jobs ORDER BY id LIMIT 1").fetchone()
    except sqlite3.Error:
        return None
    finally:
        conn.close()
    if row is None:
        return None
    klass = next((c for c, k in seat_job.KIND_OF.items() if k == row[0]), None)
    if klass is None:
        return None
    return f"revise_{klass}" if json.loads(row[1] or "{}").get("revise") else klass


def past_endings(logs: Path) -> dict[str, str]:
    """Each job's last sitting's ending (``WORKRUNNER_END <job> <code>``), its newest attempt's log first."""
    out: dict[str, tuple[int, str]] = {}
    for log in logs.glob("workrunner-*-a*.log") if logs.is_dir() else []:
        m = re.fullmatch(r"workrunner-(.+)-a(\d+)\.log", log.name)
        if not m:
            continue
        found = re.findall(rf"^WORKRUNNER_END {re.escape(m.group(1))} (\S+)", log.read_text(errors="replace"), re.M)
        if found and int(m.group(2)) >= out.get(m.group(1), (-1, ""))[0]:
            out[m.group(1)] = (int(m.group(2)), found[-1])
    return {job: code for job, (_n, code) in out.items()}


def needed_hand_work(ending: str | None) -> bool:
    return ending is not None and not ending.startswith(NOT_HAND)


def saved_requests(home_root: Path, cases: Path, logs: Path) -> list[Saved]:
    """Every saved request a replay can read: the work runner's job homes, then miss cases' job copies."""
    endings, out, seen = past_endings(logs), [], set()
    misses = {p.parent.name: p.parent for p in cases.glob("*/*/miss.json")} if cases.is_dir() else {}
    homes = [p for p in sorted(home_root.iterdir()) if p.is_dir()] if home_root.is_dir() else []
    homes += [d / "job" for d in misses.values() if (d / "job").is_dir()]
    for home in homes:
        job = home.parent.name if home.name == "job" and (home.parent / "miss.json").is_file() else home.name
        kind = kind_of_home(home)
        if job in seen or kind is None:
            continue
        seen.add(job)
        hand = job in misses or needed_hand_work(endings.get(job))
        out.append(Saved(job, kind, home, hand, home.stat().st_mtime))
    return out


def chosen(saved: list[Saved], kind: str, limit: int) -> list[Saved]:
    """A kind's requests to replay: hand work first, then the newest."""
    mine = [s for s in saved if s.kind == kind]
    return sorted(mine, key=lambda s: (not s.hand_work, -s.mtime, s.job_id))[:limit]


# -- one replay's outcome -----------------------------------------------------------------------------


def step_crashes(home: Path) -> list[dict[str, str]]:
    """Each step that failed with an exception, and each runner defect, from the runner's own logs."""
    out = []
    for log in sorted(home.rglob("steps.log")):
        for step, exc in STEP_FAILED.findall(log.read_text(errors="replace")):
            out.append({"exception": exc, "first_frame": f"step:{step}"})
    for log in sorted(home.rglob("defects.log")):
        out += [{"exception": exc, "first_frame": "runner"} for exc in DEFECT.findall(log.read_text(errors="replace"))]
    return out


def outcome(line: dict[str, Any], home: Path) -> dict[str, Any]:
    """reached_filing, stopped (code), crashed (exception, frame) or not_replayable (code)."""
    if "crash" in line:
        return {"outcome": "crashed", **line["crash"]}
    ending = str(line.get("ending") or "")
    code = ending if CODE.match(ending) else "unparsed_ending"
    if ending.startswith("delivered"):
        return {"outcome": "reached_filing"}
    if line.get("no_saved_answer_by_stage"):
        return {"outcome": "stopped", "code": "replay_no_saved_answer"}
    crashes = step_crashes(home)
    if crashes:
        return {"outcome": "crashed", **crashes[0]}
    if ending.startswith("envelope_"):
        return {"outcome": "not_replayable", "code": code}
    return {"outcome": "stopped", "code": code}


def scratch_lane_data(home_root: Path, out: Path) -> Path:
    """The litigation lane's data, copied once from the workspace (read, never written) into the sweep's own
    scratch; every litigation replay copies it from here into its own home (litigation_dry ``lay_scratch``).
    The workspace holding none: a path that does not exist, and each replay reads the seat as a first list."""
    from workrunner_adapters.litigation_sitting import DATA

    dest = out / "lane-data" / DATA
    if not dest.exists() and (home_root / DATA).is_dir():
        shutil.copytree(home_root / DATA, dest, symlinks=True)
    return dest


def sweep_kind(
    kind: str, picks: list[Saved], out: Path, seat: Any, timeout_s: float, lane_data: Path
) -> dict[str, Any]:
    counts: Counter[str] = Counter()
    stops: Counter[str] = Counter()
    crashes: Counter[str] = Counter()
    rows = []
    for n, s in enumerate(picks, 1):
        where = out / "replays" / kind / f"{n:02d}"
        line = readiness_replay.replay(
            s.home, s.job_id, where, seat, timeout_s=timeout_s, cap_usd=450.0, lane_data=lane_data
        )
        got = outcome(line, where / "home" / s.job_id)
        counts["replayed"] += 1
        counts[got["outcome"]] += 1
        if got["outcome"] in ("stopped", "not_replayable"):
            stops[got["code"]] += 1
        if got["outcome"] == "crashed":
            crashes[f"{got['exception']} at {got['first_frame']}"] += 1
        rows.append({"job": s.job_id, "hand_work": s.hand_work, **got, "served": line.get("served", {})})
    return {"counts": dict(counts), "stopped_by_code": dict(stops), "crashed_by": dict(crashes), "replays": rows}


def verdict(load: dict[str, Any], found: int, counts: dict[str, int]) -> str:
    if load["state"] != "loaded":
        return str(load["state"])
    if not found:
        return "no_saved_requests"
    for bad in ("crashed", "stopped", "not_replayable"):
        if counts.get(bad):
            return bad
    return "reached_filing"


# -- the sweep ----------------------------------------------------------------------------------------


@dataclass
class Where:
    """Where the sweep reads: the firm, its workspace's folders and this checkout."""

    firm: str
    repo: Path
    home: Path
    cases: Path
    logs: Path
    secrets: Path
    workspaces: Path = WORKSPACES


def enabled_kinds(workspaces: Path, firm: str) -> list[str]:
    data = json.loads(workspaces.read_text(encoding="utf-8"))
    ws = (data.get("workspaces") or {}).get(firm)
    if ws is None:
        raise SystemExit(f"no workspace {firm!r} in {workspaces}")
    return [str(k) for k in (ws.get("workrunner") or {}).get("enabled_kinds") or []]


def kind_gates(kind: str, w: Where, seat: Any, common: dict[str, Any], enabled: list[str]) -> dict[str, Any]:
    return {
        "checkout_at_main": common["checkout"]["at_main"],
        "lane_proof": gates.lane_proof(common["proofs"], kind),
        "firm_files": {
            "library": gates.library_counts(seat, kind),
        },
        "model_key_present": common["model_key_present"],
        "lane": gates.lane_state(kind, enabled),
    }


def run(w: Where, seat: Any, out: Path, *, kinds: list[str] | None = None, limit: int = 10,
        timeout_s: float = 1800.0, pack_roots: list[Path] | None = None) -> dict[str, Any]:  # fmt: skip
    """The sweep: every kind's replays and gates, written to ``<out>/readiness.json``."""
    out.mkdir(parents=True, exist_ok=True)
    enabled = enabled_kinds(w.workspaces, w.firm)
    swept = kinds or enabled
    registry = Registry(pack_roots or [seat_job.PACK_KINDS])
    common = {
        "checkout": gates.checkout(w.repo),
        "proofs": gates.lane_proofs(w.repo, w.firm),
        "model_key_present": gates.model_key_present(w.secrets),
    }
    saved = saved_requests(w.home, w.cases, w.logs)
    report: dict[str, Any] = {"firm": w.firm, "checkout": common["checkout"], "kinds": {}}
    lane_data = scratch_lane_data(w.home, out)
    for kind in swept:
        load = gates.load_state(kind, registry)
        mine = [s for s in saved if s.kind == kind]
        picks = chosen(saved, kind, limit) if load["state"] == "loaded" else []
        swept_kind = sweep_kind(kind, picks, out, seat, timeout_s, lane_data)
        report["kinds"][kind] = {
            "verdict": verdict(load, len(mine), swept_kind["counts"]),
            "load": load,
            "saved_requests": len(mine),
            "hand_work_known": sum(s.hand_work for s in mine),
            "hand_work_included": sum(s.hand_work for s in picks),
            **swept_kind,
            "gates": kind_gates(kind, w, seat, common, enabled),
        }
    (out / "readiness.json").write_text(json.dumps(report, indent=1, sort_keys=True), encoding="utf-8")
    return report


def summary(report: dict[str, Any]) -> list[str]:
    """One line per kind: codes and counts only."""
    lines = [f"READINESS {report['firm']} checkout_at_main={report['checkout']['at_main']}"]
    for kind, k in report["kinds"].items():
        c = k["counts"]
        stops = ",".join(f"{code}={n}" for code, n in sorted(k["stopped_by_code"].items())) or "-"
        crash = ",".join(f"{what}={n}" for what, n in sorted(k["crashed_by"].items())) or "-"
        lines.append(
            f"{kind} verdict={k['verdict']} saved={k['saved_requests']} replayed={c.get('replayed', 0)} "
            f"reached_filing={c.get('reached_filing', 0)} stopped={c.get('stopped', 0)} "
            f"crashed={c.get('crashed', 0)} not_replayable={c.get('not_replayable', 0)} "
            f"hand_work={k['hand_work_included']}/{k['hand_work_known']} stops={stops} crashes={crash}"
        )
    return lines


def passed(report: dict[str, Any]) -> bool:
    return all(k["verdict"] == "reached_filing" for k in report["kinds"].values())


def build_parser() -> argparse.ArgumentParser:
    home = Path.home()
    ap = argparse.ArgumentParser(prog="python -m workrunner_adapters.readiness_sweep")
    ap.add_argument("--firm", required=True, help="the workspace's slug in workspaces.json")
    ap.add_argument("--kinds", default=None, help="comma-separated switched-on kinds (default: every one)")
    ap.add_argument("--limit", type=int, default=10, help="saved requests replayed per kind, hand work first")
    ap.add_argument("--out", required=True, help="an empty folder on the workspace: scratch homes and the report")
    ap.add_argument("--home", default=str(home / "workrunner"), help="the work runner's job homes")
    ap.add_argument("--cases", default=str(home / "cases"), help="saved miss cases (ops-case-save)")
    ap.add_argument("--logs", default=str(home / "logs"), help="the work runner's sitting logs")
    ap.add_argument("--repo", default=str(home / "dev" / "ss-console"), help="this workspace's checkout")
    ap.add_argument("--secrets", default=str(home / ".ops-secrets"), help="read for a model key's presence only")
    ap.add_argument("--timeout-s", type=float, default=1800.0, help="one replay's wall")
    return ap


def real_seat(app: str, checkout: Path, scratch: Path) -> Any:
    """The firm's seat from its workspace, read only through the dry doorway (dry_sitting ``DrySeat``)."""
    from workrunner_adapters.seat_calls import RealSeat

    return RealSeat(app, checkout, log=lambda line: print(line, file=sys.stderr), scratch=scratch)


def main(argv: list[str] | None = None, seat_of: Callable[[str, Path, Path], Any] | None = None) -> int:
    a = build_parser().parse_args(argv)
    ws = json.loads(WORKSPACES.read_text(encoding="utf-8"))["workspaces"].get(a.firm) or {}
    out, repo = Path(a.out), Path(a.repo)
    seat = (seat_of or real_seat)(str(ws.get("seat_app") or f"hermes-{a.firm}"), repo, out / "readback")
    w = Where(a.firm, repo, Path(a.home), Path(a.cases), Path(a.logs), Path(a.secrets))
    kinds = [k.strip() for k in a.kinds.split(",") if k.strip()] if a.kinds else None
    report = run(w, seat, out, kinds=kinds, limit=a.limit, timeout_s=a.timeout_s)
    print("\n".join(summary(report)))
    return 0 if passed(report) else 1


if __name__ == "__main__":
    raise SystemExit(main())
