"""``python -m document_deliverables.runs``: submit, signal, run, show, purge-kept, probe-kept.

Piece 1 has no real ports, so ``run`` wires the stand-ins (their file sits in
the state directory) on the system clock. Every command takes ``--state-dir``.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from document_deliverables.runs.core import events, intake, kept, signals, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Runtime
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports

DEFAULT_KINDS = Path(__file__).resolve().parents[1] / "reference" / "kinds"


def _store(args: argparse.Namespace) -> store.Store:
    state_dir = Path(args.state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    return store.Store(state_dir / "state.db")


def _registry(args: argparse.Namespace) -> Registry:
    return Registry([Path(k) for k in (args.kinds or [str(DEFAULT_KINDS)])])


def cmd_submit(args: argparse.Namespace) -> int:
    st = _store(args)
    task_id = intake.submit(
        st,
        _registry(args),
        kind=args.kind,
        inputs=json.loads(args.inputs),
        routine_id=args.routine,
        reply_to=args.reply_to,
        now=SystemClock().now(),
        submit_key=args.submit_key,
    )
    print(task_id)
    return 0


def cmd_signal(args: argparse.Namespace) -> int:
    signals.receive(
        _store(args),
        task_id=args.task,
        idem_key=args.idem_key,
        payload=json.loads(args.payload),
        now=SystemClock().now(),
    )
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    state_dir = Path(args.state_dir)
    st = _store(args)
    ports = standin_ports(state_dir / "standins.db", level=args.level, clock=SystemClock())
    runner = Runner(Runtime(st, _registry(args), ports, state_dir), slots=args.slots)
    runner.start()
    try:
        if args.once:
            runner.tick()
        else:
            runner.run_forever()
    finally:
        runner.close()
    return 0


def cmd_show(args: argparse.Namespace) -> int:
    st = _store(args)
    row = store.task(st.conn, args.task)
    out = {k: row[k] for k in row.keys()}
    out["events"] = events.types(st.conn, args.task)
    print(json.dumps(out, indent=2, sort_keys=True))
    return 0


def cmd_purge_kept(args: argparse.Namespace) -> int:
    print(kept.purge_task(Path(args.state_dir), args.task))
    return 0


def cmd_probe_kept(args: argparse.Namespace) -> int:
    """Prints what remains of the task's kept files; non-zero while anything does."""
    remaining = kept.probe_task(Path(args.state_dir), args.task)
    print(remaining)
    return 1 if remaining else 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="python -m document_deliverables.runs", description="submit, signal, run, show, purge-kept, probe-kept"
    )
    ap.add_argument("--state-dir", required=True)
    ap.add_argument("--kinds", action="append", help="a directory of kinds (repeatable)")
    sub = ap.add_subparsers(dest="command", required=True)
    s = sub.add_parser("submit")
    s.add_argument("--kind", required=True)
    s.add_argument("--inputs", default="{}")
    s.add_argument("--routine", default="default")
    s.add_argument("--reply-to")
    s.add_argument("--submit-key")
    s.set_defaults(func=cmd_submit)
    g = sub.add_parser("signal")
    g.add_argument("--task", "--job", type=int, required=True)
    g.add_argument("--idem-key", required=True)
    g.add_argument("--payload", required=True)
    g.set_defaults(func=cmd_signal)
    r = sub.add_parser("run")
    r.add_argument("--once", action="store_true")
    r.add_argument("--slots", type=int, default=2)
    r.add_argument("--level", default="handles")
    r.set_defaults(func=cmd_run)
    w = sub.add_parser("show")
    w.add_argument("--task", "--job", type=int, required=True)
    w.set_defaults(func=cmd_show)
    for name, func in (("purge-kept", cmd_purge_kept), ("probe-kept", cmd_probe_kept)):
        k = sub.add_parser(name)
        k.add_argument("--task", "--job", type=int, required=True)
        k.set_defaults(func=func)
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv if argv is not None else sys.argv[1:])
    return int(args.func(args))
