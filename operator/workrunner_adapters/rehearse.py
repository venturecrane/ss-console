"""Rehearse one step of the law pack's discovery kind on one case folder, on the real runner.

    python -m workrunner_adapters.rehearse --case <folder> --step read_served --state <dir>
        [--model scripted|cli] [--model-cmd "claude -p ..."] [--variant N] [--compare-key]

The runner is the real one: the Registry over the pack's kinds, the
case-folder Doorway (read-only), the file stand-in responder and the rest of
the stand-ins, and the chosen model. It runs the case's job until the named
step has a result or the job waits or ends, then prints JSON lines holding
ONLY codes and counts: the outcome, per owed set its type, number and request
count, how many requests were read from scans, how many caption differences,
the model's token usage if it reports any, and with ``--compare-key`` the
pass and fail counts against key.json with the failing item ids. Never
document text: this runs in a client's workspace on real cases.
"""

from __future__ import annotations

import argparse
import json
import sqlite3
import sys
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from workrunner.core import intake, store
from workrunner.core.registry import Registry
from workrunner.core.runner import Runner
from workrunner.core.runtime import Runtime
from workrunner.ports.model import Model
from workrunner.standins.clock import SystemClock
from workrunner.standins.kit import standin_ports
from workrunner_adapters.case_folder import CaseFolderDoorway
from workrunner_adapters.compare import compare
from workrunner_adapters.kept import KeptReader, kept_reader

PACK_KINDS = Path(__file__).resolve().parents[1] / "packs" / "law_ca" / "kinds"
KIND = "discovery_responses"
DEFAULT_TIMEOUT_S = 600.0
ModelFactory = Callable[[str, KeptReader], Model]


def _drive(runner: Runner, st: store.Store, job_id: int, step: str, timeout_s: float) -> None:
    """Tick until the step has a result or the job leaves the runner's hands."""
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        runner.tick()
        state = str(store.job(st.conn, job_id)["state"])
        done = st.conn.execute("SELECT 1 FROM step_results WHERE job_id = ? AND step = ?", (job_id, step)).fetchone()
        if done or state not in ("queued", "running"):
            return
        if runner.sessions:
            runner.wait_io(0.05)
    raise TimeoutError(f"the job did not reach the end of {step} in {timeout_s:.0f}s")


def _one(conn: sqlite3.Connection, sql: str, *args: Any) -> sqlite3.Row | None:
    return conn.execute(sql, args).fetchone()


def _observe(conn: sqlite3.Connection, job_id: int, step: str) -> dict[str, Any]:
    """The outcome, the reading the step made, and what the run cost, read from the runner's own tables."""
    row = store.job(conn, job_id)
    result = _one(conn, "SELECT result_json FROM step_results WHERE job_id = ? AND step = ?", job_id, step)
    saved = _one(conn, "SELECT value_json FROM checkpoints WHERE job_id = ? AND step = ?", job_id, step)
    wait = _one(conn, "SELECT code FROM waits WHERE job_id = ? AND state = 'open' ORDER BY id DESC", job_id)
    helped = _one(conn, "SELECT stop_code FROM help_requests WHERE job_id = ? ORDER BY id DESC", job_id)
    if result is not None:
        outcome, reading = {"kind": "read"}, json.loads(result[0])
    else:
        reading = (json.loads(saved[0]) or {}).get("reading") if saved is not None else None
        if wait is not None:
            outcome = {"kind": "question", "code": wait[0]}
        elif helped is not None:
            outcome = {"kind": "help", "code": helped[0]}
        else:
            outcome = {"kind": "could_not_run", "code": str(row["state"])}
    usage = {"input_tokens": 0, "output_tokens": 0}
    turns = 0
    for (reply,) in conn.execute("SELECT reply_json FROM calls WHERE job_id = ? AND step = ?", (job_id, step)):
        turns += 1
        got = (json.loads(reply) or {}).get("usage") or {} if reply else {}
        for k in usage:
            usage[k] += int(got.get(k) or 0)
    attempts = _one(conn, "SELECT COUNT(*) FROM attempts WHERE job_id = ? AND step = ?", job_id, step)
    return {
        "outcome": outcome,
        "reading": reading,
        "usage": usage,
        "turns": turns,
        "attempts": int(attempts[0]) if attempts else 0,
    }


def run_case(
    case_dir: Path,
    state_dir: Path,
    make_model: ModelFactory,
    *,
    step: str = "read_served",
    ask: str | None = None,
    timeout_s: float = DEFAULT_TIMEOUT_S,
) -> dict[str, Any]:
    """Run one case's job on the real runner to the end of ``step``; returns what _observe reads."""
    state_dir.mkdir(parents=True, exist_ok=True)
    doorway = CaseFolderDoorway(case_dir)
    the_ask = ask if ask is not None else str(doorway.case["ask"])
    model = make_model(the_ask, kept_reader(state_dir))
    ports = standin_ports(state_dir / "standins.db", clock=SystemClock())
    ports.model, ports.doorway = model, doorway
    st = store.Store(state_dir / "state.db")
    registry = Registry([PACK_KINDS])
    if registry.get(KIND) is None:
        raise RuntimeError(f"the pack's kind {KIND} did not load: {[(r.code, r.detail) for r in registry.refused]}")
    job_id = intake.submit(
        st,
        registry,
        kind=KIND,
        inputs={"matter": str(doorway.case["matter"]), "ask": the_ask},
        routine_id="rehearsal",
        reply_to="requester",
        now=SystemClock().now(),
    )
    runner = Runner(Runtime(st, registry, ports, state_dir), slots=1)
    runner.start()
    try:
        _drive(runner, st, job_id, step, timeout_s)
    except Exception:
        if not getattr(model, "unusable", False):
            raise
        # The model adapter gave up (a malformed reply twice) and raised inside the runner's call.
    finally:
        runner.close()
    observed = _observe(st.conn, job_id, step)
    if getattr(model, "unusable", False):
        # Never a clean read: a model that could not answer leaves the case could-not-run whatever the job did.
        observed.update(outcome={"kind": "could_not_run", "code": "model_unusable"}, reading=None)
    st.close()
    return observed


def report_lines(case: str, observed: dict[str, Any]) -> list[dict[str, Any]]:
    """Codes and counts only."""
    found = observed.get("reading")
    reading: dict[str, Any] = found if isinstance(found, dict) else {}
    sets = reading.get("owed_sets") or []
    scans = sum(1 for s in sets for r in s.get("requests") or [] if r.get("read_from_scan"))
    lines: list[dict[str, Any]] = [{"case": case, "outcome": observed["outcome"]}]
    lines += [
        {
            "set": s.get("file"),
            "type": s.get("set_type"),
            "number": s.get("set_number"),
            "requests": s.get("request_count"),
        }
        for s in sets
    ]
    lines.append(
        {
            "read_from_scan": scans,
            "caption_differences": len(reading.get("caption_differences") or []),
            "turns": observed.get("turns", 0),
            "attempts": observed.get("attempts", 0),
            "usage": observed.get("usage") or {},
        }
    )
    return lines


def _model_factory(args: argparse.Namespace, case_dir: Path) -> ModelFactory:
    if args.model == "scripted":
        from workrunner_adapters.model_scripted import ScriptedModel

        return lambda ask, kept: ScriptedModel(case_dir, ask=ask, kept=kept)
    from workrunner_adapters.model_cli import CliModel

    return lambda ask, kept: CliModel(command=args.model_cmd, kept=kept)


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m workrunner_adapters.rehearse", description=(__doc__ or "").strip().splitlines()[0]
    )
    ap.add_argument("--case", required=True, help="one case folder")
    ap.add_argument("--step", required=True, choices=["read_served"])
    ap.add_argument("--state", required=True, help="a state directory for this run (one per case)")
    ap.add_argument("--model", choices=["scripted", "cli"], default="scripted")
    ap.add_argument("--model-cmd", default=None, help="the command the cli model runs once per turn")
    ap.add_argument("--variant", type=int, default=None, help="use key.json's variants[N] ask")
    ap.add_argument("--compare-key", action="store_true")
    ap.add_argument("--timeout-s", type=float, default=DEFAULT_TIMEOUT_S)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    case_dir = Path(args.case).resolve()
    key = json.loads((case_dir / "key.json").read_text(encoding="utf-8")) if (case_dir / "key.json").exists() else None
    ask = key["variants"][args.variant]["ask"] if args.variant is not None and key else None
    observed = run_case(
        case_dir, Path(args.state), _model_factory(args, case_dir), step=args.step, ask=ask, timeout_s=args.timeout_s
    )
    lines = report_lines(case_dir.name, observed)
    if args.compare_key:
        if key is None:
            raise SystemExit("--compare-key needs the case's key.json")
        lines.append({"compare": compare(key, observed["outcome"], observed.get("reading"), args.variant).summary()})
    for line in lines:
        print(json.dumps(line, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
