"""Rehearse one step of the law pack's discovery kind on one case folder, on the real runner.

    python -m workrunner_adapters.rehearse (--case <folder> | --cases <dir>) --step read_served --state <dir>
        [--model scripted|cli] [--model-cmd "<command>"] [--model-input stream-json|text]
        [--variant N] [--compare-key] [--result-out <file>]

The runner is the real one: the Registry over the pack's kinds, the
case-folder Doorway (read-only), the file stand-in responder and the rest of
the stand-ins, and the chosen model. It runs each case's job until the named
step has a result or the job waits or ends, then prints one JSON line per case
holding ONLY codes and counts: the outcome, per owed set its type, number and
request count, requests read and read from scans, scan pages, caption
differences, turns, attempts and the model's token usage, and with
``--compare-key`` the pass and fail counts against key.json and the failing
item ids (``no_key`` when the case has none). ``--cases`` runs every case
folder under a directory and ends with a summary line; ``--result-out`` writes
the same lines to a file. Never document text: this runs in a client's
workspace on real cases.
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
# A real case on a print-mode model: up to 40 turns, each a fresh run of the command.
DEFAULT_TIMEOUT_S = 3600.0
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
    helped = _one(
        conn, "SELECT stop_code FROM help_requests WHERE job_id = ? AND state = 'open' ORDER BY id DESC", job_id
    )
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
    job_id: int | None = None,
) -> dict[str, Any]:
    """Run one case's job on the real runner to the end of ``step``; returns what _observe reads.

    With ``job_id``, the job already in ``state_dir`` is carried on (after a signal, say) instead of
    a new one being submitted.
    """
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
    if job_id is None:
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
        if not getattr(model, "unusable", ""):
            raise
        # The model adapter gave up and raised inside the runner's call: the case ends below.
    finally:
        runner.close()
    observed = _observe(st.conn, job_id, step)
    observed["job_id"] = job_id
    unusable = getattr(model, "unusable", "")
    if unusable:
        # Never a clean read: a model that could not answer leaves the case could-not-run whatever the job did.
        code = unusable if isinstance(unusable, str) else "model_unusable"
        observed.update(outcome={"kind": "could_not_run", "code": code}, reading=None)
    st.close()
    return observed


def scan_pages(case_dir: Path) -> int:
    """Pages with no text layer in the case: a real case's rendered pages, a fictional case's scans."""
    return sum(1 for p in (case_dir / "files").glob("*/pages/*") if p.name.endswith((".png", ".scan.txt")))


def _set_line(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "file": s.get("file"),
        "type": s.get("set_type"),
        "number": s.get("set_number"),
        "requests": s.get("request_count"),
    }


def case_line(case_dir: Path, observed: dict[str, Any]) -> dict[str, Any]:
    """One case as codes and counts only: never a word of a document."""
    found = observed.get("reading")
    reading: dict[str, Any] = found if isinstance(found, dict) else {}
    sets = reading.get("owed_sets") or []
    requests = [r for s in sets for r in s.get("requests") or []]
    return {
        "case": case_dir.name,
        "outcome": observed["outcome"],
        "sets": [_set_line(s) for s in sets],
        "requests": len(requests),
        "read_from_scan": sum(1 for r in requests if r.get("read_from_scan")),
        "scan_pages": scan_pages(case_dir),
        "caption_differences": len(reading.get("caption_differences") or []),
        "turns": observed.get("turns", 0),
        "attempts": observed.get("attempts", 0),
        "usage": observed.get("usage") or {},
    }


def summary_line(lines: list[dict[str, Any]]) -> dict[str, Any]:
    kinds = [line["outcome"]["kind"] for line in lines]
    return {
        "summary": {
            "cases": len(lines),
            **{k: kinds.count(k) for k in ("read", "question", "help", "could_not_run")},
            "requests": sum(line["requests"] for line in lines),
            "read_from_scan": sum(line["read_from_scan"] for line in lines),
            "usage_per_case": {line["case"]: line["usage"] for line in lines},
            "wall_s_per_case": {line["case"]: line.get("wall_s") for line in lines},
        }
    }


def _model_factory(args: argparse.Namespace, case_dir: Path) -> ModelFactory:
    if args.model == "scripted":
        from workrunner_adapters.model_scripted import ScriptedModel

        return lambda ask, kept: ScriptedModel(case_dir, ask=ask, kept=kept)
    from workrunner_adapters.model_cli import CliModel

    return lambda ask, kept: CliModel(command=args.model_cmd, kept=kept, input_mode=args.model_input)


def _read_key(case_dir: Path) -> dict[str, Any] | None:
    path = case_dir / "key.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def rehearse_one(case_dir: Path, state_dir: Path, args: argparse.Namespace) -> dict[str, Any]:
    """One case to its line. A runner fault ends that case as could-not-run; the run goes on."""
    key = _read_key(case_dir)
    ask = key["variants"][args.variant]["ask"] if args.variant is not None and key else None
    started = time.monotonic()
    try:
        observed = run_case(
            case_dir, state_dir, _model_factory(args, case_dir), step=args.step, ask=ask, timeout_s=args.timeout_s
        )
    except Exception as exc:  # noqa: BLE001 - one case's fault is reported as its code; the other cases still run
        observed = {"outcome": {"kind": "could_not_run", "code": f"runner_error:{type(exc).__name__}"}, "reading": None}
    line = case_line(case_dir, observed)
    line["wall_s"] = round(time.monotonic() - started, 1)
    if args.compare_key:
        if key is None:
            line["compare"] = "no_key"
        else:
            same = same_files(case_dir)
            line["compare"] = compare(key, observed["outcome"], observed.get("reading"), args.variant, same).summary()
    return line


def same_files(case_dir: Path) -> dict[str, str]:
    """Each file id to the first file id holding the same bytes, from the case folder's own listing."""
    doorway = CaseFolderDoorway(case_dir)
    first: dict[str, str] = {}
    out: dict[str, str] = {}
    for f in doorway.read("files", {"matter": doorway.case["matter"]}):
        out[f["id"]] = first.setdefault(f["sha256"], f["id"])
    return out


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m workrunner_adapters.rehearse", description=(__doc__ or "").strip().splitlines()[0]
    )
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--case", help="one case folder")
    where.add_argument("--cases", help="a directory of case folders: every one is run")
    ap.add_argument("--step", required=True, choices=["read_served"])
    ap.add_argument("--state", required=True, help="a state directory; with --cases, one subdirectory per case")
    ap.add_argument("--model", choices=["scripted", "cli"], default="scripted")
    ap.add_argument("--model-cmd", default=None, help="the command the cli model runs once per turn")
    ap.add_argument("--model-input", choices=["stream-json", "text"], default="stream-json")
    ap.add_argument("--variant", type=int, default=None, help="use key.json's variants[N] ask")
    ap.add_argument("--compare-key", action="store_true")
    ap.add_argument("--result-out", default=None, help="also write the lines to this file")
    ap.add_argument("--timeout-s", type=float, default=DEFAULT_TIMEOUT_S)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    state = Path(args.state)
    if args.case:
        lines = [rehearse_one(Path(args.case).resolve(), state, args)]
    else:
        cases = sorted(d for d in Path(args.cases).resolve().iterdir() if (d / "case.json").is_file())
        lines = [rehearse_one(d, state / d.name, args) for d in cases]
        lines.append(summary_line(lines))
    text = "".join(json.dumps(line, sort_keys=True) + "\n" for line in lines)
    sys.stdout.write(text)
    if args.result_out:
        Path(args.result_out).write_text(text, encoding="utf-8")
    return 0 if all(case_passed(line, args.compare_key) for line in lines if "case" in line) else 1


def case_passed(line: dict[str, Any], against_key: bool) -> bool:
    """A case passes when it ran, and, judged against a key, has one and matches it in every item."""
    if line["outcome"]["kind"] == "could_not_run":
        return False
    if not against_key:
        return True
    verdict = line.get("compare")
    return isinstance(verdict, dict) and not verdict["failing"]


if __name__ == "__main__":
    raise SystemExit(main())
