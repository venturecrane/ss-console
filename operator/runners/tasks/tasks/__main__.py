"""CLI: the task runner's commands (``tasks --help``): the litigation run, the
library tools, ``tasks validate-config PATH`` and the tools SMD runs by hand.
The chronology's old seat run (``tasks run``, ``rehearse``, ``dag``,
``explain-date``, ``probe``) was removed 2026-12-12, and the seat's own
negotiation run (``tasks negotiate``, ``negotiate-dry-run``,
``negotiate-correct-summary``) 2026-12-14: the firm's workspace makes every
chronology (packs/law_ca/chronology) and runs the negotiation watch."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from .medchron import config as config_mod
from . import stop_request, verdict as verdict_mod


def _report_of(task_dir: Path) -> str:
    """The litigation task's ``report`` as its task file names it (``status``
    when absent or unreadable: the status run then refuses the file itself)."""
    from records_contract import both_names

    try:
        data = both_names.read_json(task_dir / "job.json")
    except (OSError, ValueError):
        return "status"
    return str(data.get("report") or "status") if isinstance(data, dict) else "status"


def _litigation_run(args: argparse.Namespace, run_cls, lit_rehearse, lit_firm):
    """The run ``tasks litigate`` asked for: the real task, or a rehearsal
    (read-only seat, its own state dir, an optional read limit, a report)."""
    jd = Path(args.task_dir)
    kw = {"inputs_dir": args.inputs, "pricing": args.pricing, "log": lambda m: print(m, file=sys.stderr)}
    if not args.rehearse:
        if args.read_limit is not None or args.read_matters or args.offline:
            raise lit_rehearse.RehearsalError("rehearsal: --read-limit, --read-matters and --offline need --rehearse")
        if _report_of(jd) == "deadlines":  # the $0 deadlines report (litigation/deadlines/)
            from .litigation.deadlines.run import DeadlinesRun

            return DeadlinesRun(jd, inputs_dir=args.inputs, log=kw["log"])
        if _report_of(jd) == "reassign":  # the $0 staff reassignment (litigation/reassign/)
            from .litigation.reassign.run import ReassignRun

            return ReassignRun(jd, inputs_dir=args.inputs, log=kw["log"])
        if _report_of(jd) == "discovery12":  # the 12-section discovery breakdown (litigation/discovery12/)
            from .litigation.discovery12.run import Discovery12Run

            return Discovery12Run(jd, state_dir=args.state_dir, full=bool(args.full), **kw)
        return run_cls(jd, state_dir=args.state_dir, **kw)
    if _report_of(jd) == "discovery12":  # the breakdown's proof: real reads on named matters, nothing filed
        from .litigation.discovery12.proof import Discovery12Proof

        return Discovery12Proof(
            jd,
            report_path=Path(args.rehearse),
            reuse_check=bool(args.reuse_check),
            only=[x.strip() for x in (args.read_matters or "").split(",") if x.strip()],
            state_dir=args.state_dir,
            **kw,
        )
    lit_rehearse.ensure_task(jd, lit_firm.load(args.inputs).data["firm"]["slug"], [])
    return lit_rehearse.RehearsalRun(
        jd,
        report_path=Path(args.rehearse),
        state_dir=args.state_dir or str(jd / "rehearsal-state"),
        read_limit=args.read_limit,
        read_matters=[x.strip() for x in (args.read_matters or "").split(",") if x.strip()],
        offline=bool(args.offline),
        **kw,
    )


def _cmd_litigate(args: argparse.Namespace) -> int:
    """One litigation status task (``litigation/run.py``). The verdict is ONE
    JSON object: the only line on stdout, and the same text in verdict.json.
    Everything else the run (or a library it imports) writes to stdout is
    sent to stderr. Exit 0 delivered, 1 held, 2 failed."""
    import contextlib
    import json

    from .litigation import firm as lit_firm, task as lit_task, rehearse as lit_rehearse
    from .litigation.outcome import Verdict
    from .litigation.run import LitigationRun

    with contextlib.redirect_stdout(sys.stderr):
        try:
            r = _litigation_run(args, LitigationRun, lit_rehearse, lit_firm)
        except lit_rehearse.RehearsalError as exc:
            v = Verdict("failed", stage="setup", reason=str(exc))
        except lit_task.LitigationTaskError as exc:
            v = Verdict("failed", stage="envelope", reason=f"envelope_invalid: {exc}")
        except lit_firm.LitigationConfigError as exc:
            v = Verdict("failed", stage="config", reason=f"config_missing: {str(exc)[:300]}")
        except Exception as exc:  # noqa: BLE001 - a verdict, never a trace on stdout
            v = Verdict("failed", stage="setup", reason=f"unexpected: {type(exc).__name__}: {str(exc)[:300]}")
        else:
            r.reopen([x.strip() for x in (args.redo or "").split(",") if x.strip()])
            v = r.run()
    payload = v.to_json()
    if args.rehearse and not Path(args.rehearse).is_file():
        # a rehearsal writes its report on every exit path, a setup failure included
        Path(args.rehearse).write_text(json.dumps({"rehearsal": {"verdict": json.loads(payload)}}), encoding="utf-8")
    verdict_mod.write(Path(args.task_dir), payload)
    print(payload)
    return v.exit_code


def _cmd_d12_seed(args: argparse.Namespace) -> int:
    """Save a delivered discovery breakdown's case results (with SMD's later
    corrections) as the records the next list reuses
    (``litigation/discovery12/carry.py``). Keys come from the source task's own
    texts. Prints ONE JSON object: what was saved and every case left out with
    its reason. The seat is opened read-only."""
    import contextlib
    import json

    from .litigation.discovery12 import carry
    from .litigation.discovery12.run import Discovery12Run
    from .litigation.rehearse import ReadOnlySeat

    jd = Path(args.task_dir)
    finals = json.loads(Path(args.finals).read_text(encoding="utf-8"))
    if not isinstance(finals, list):
        print(json.dumps({"error": "--finals is not a list of case records"}))
        return 2

    def read_only():
        from document_deliverables.seat.wire.seat import open_seat

        return ReadOnlySeat(open_seat(r.task.slug))

    with contextlib.redirect_stdout(sys.stderr):
        r = Discovery12Run(
            jd, state_dir=args.state_dir, inputs_dir=args.inputs, seat_factory=read_only,
            log=lambda m: print(m, file=sys.stderr),
        )  # fmt: skip
        r.cache.read_only = True
        hand = {x.strip() for x in (args.hand or "").split(",") if x.strip()}
        completes = json.loads(Path(args.completes).read_text(encoding="utf-8")) if args.completes else None
        out = carry.seed(r, finals, args.provenance, hand, completes)
    print(json.dumps(out))
    return 0 if out["saved"] else 1


def _add_tools(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    """The commands SMD runs by hand on a seat, beside the kinds' own."""
    from . import work_kind_proof_cli, rewake

    work_kind_proof_cli.add(sub)
    rewake.add(sub)


def _cmd_validate(args: argparse.Namespace) -> int:
    try:
        cfg = config_mod.load(args.path)
    except config_mod.ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"{cfg.path}: OK ({cfg.slug})")
    return 0


def _dispatch(args: argparse.Namespace) -> int:
    """Run the chosen command. A litigation run watches for SMD's
    task stop (``stop_request.py``) and exits 76 at it, writing no verdict."""
    if args.cmd == "litigate":
        # No Machine-stop checkpoint in these runners (a seat restart drains
        # them as before); SMD's task stop still lands at their next model call.
        stop_request.arm_smd(args.task_dir)
    try:
        return int(args.fn(args))
    except stop_request.StopRequested as stop:
        print(f"tasks: {stop}; exiting {stop_request.STOP_EXIT} for the next boot to resume", file=sys.stderr)
        return stop_request.STOP_EXIT


def _add_litigate(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    """``litigate`` (one litigation task) and ``litigate-d12-seed`` (the discovery
    breakdown's saved records from a delivered task)."""
    lt = sub.add_parser("litigate", help="run one litigation status task, inventory to read-back")
    lt.add_argument("task_dir")
    lt.add_argument("--inputs", default=None, help="the litigation inputs dir (default: TASKS_LITIGATION_INPUTS)")
    lt.add_argument("--pricing", default=None)
    lt.add_argument("--redo", default="", help="comma-separated stages to reopen (a resume request)")
    lt.add_argument("--state-dir", default=None, help="the persistent state dir (default: the kind's, on the volume)")
    lt.add_argument(
        "--rehearse",
        default=None,
        metavar="REPORT_JSON",
        help="run through book, gates and parity on a read-only seat; file nothing; write the report here",
    )
    lt.add_argument("--read-limit", type=int, default=None, help="rehearsal: read only this many matters")
    lt.add_argument("--read-matters", default="", help="rehearsal: matter ids read first, comma-separated")
    lt.add_argument(
        "--offline", action="store_true", help="rehearsal: no seat; replay a copied task dir from its cached text"
    )
    lt.add_argument("--full", action="store_true", help="discovery breakdown: read every case, saved records or not")
    lt.add_argument(
        "--reuse-check",
        action="store_true",
        help="discovery proof: rebuild every reused case, read none, spend nothing",
    )
    lt.set_defaults(fn=_cmd_litigate)
    sd = sub.add_parser("litigate-d12-seed", help="save a delivered discovery breakdown's corrected case results")
    sd.add_argument("task_dir", help="the delivered discovery12 task the results came from")
    sd.add_argument("--finals", required=True, help="the case records (final.json shape), corrections applied")
    sd.add_argument("--provenance", required=True, help="who corrected what, saved with every record")
    sd.add_argument("--hand", default="", help="matter numbers read by hand (each needs its own provenance)")
    sd.add_argument(
        "--completes",
        default=None,
        help="the merged rows as delivered (final-complete.json shape), after-merge fixes applied",
    )
    sd.add_argument("--inputs", default=None)
    sd.add_argument("--state-dir", default=None)
    sd.set_defaults(fn=_cmd_d12_seed)


# ---- subcommands whose parser is built only when they run -------------------------------
# A kind's child builds the whole argument tree before it runs its own command.
# These three parsers import the drafting kind's modules at their top (their
# choices and constants), so building them eagerly put 84 drafting modules in
# every chronology child, and nearly any drafting change into the chronology's
# fingerprint (``bin/lib/work_kind_fingerprints.py``). Each is registered by its name
# and help only and takes every word after it (no option prefix: NUL); its
# handler puts the real parser in the stand-in's place, in the same tree, and
# parses again, so help, usage and errors read as they always have
# (``test_cli_lazy_parsers.py`` pins them against the real parsers).
_LATER = {"add_help": False, "prefix_chars": "\x00"}


#: Each command built when run: its help line and the module whose ``add_parser`` builds it (named in full,
#: so the kind fingerprint walk, ``bin/lib/work_kind_fingerprints.py``, resolves the import by its literal name).
_LAZY = {
    "firmbase": ("make a firm's base from one of its filed Word documents", "tasks.firmbase.cli"),
    "library-setup": ("find the firm's own files to set up one kind from; reads only", "tasks.library_setup.cli"),
    "library-stock": (
        "make a firm's discovery, demand or chronology library file from its own papers",
        "tasks.library_setup.stock",
    ),
    "library-list": ("what the firm's Document Library holds for one kind; reads only", "tasks.library_setup.listing"),
}


def _cmd_later(args: argparse.Namespace) -> int:
    import importlib

    add_parser = importlib.import_module(_LAZY[args.cmd][1]).add_parser
    p, sub = _tree()
    real = argparse.ArgumentParser(prog="tasks").add_subparsers(dest="cmd", required=True)
    add_parser(real)
    sub.choices[args.cmd] = real.choices[args.cmd]
    return _dispatch(p.parse_args([args.cmd, *args.rest]))


def _tree() -> tuple[argparse.ArgumentParser, "argparse._SubParsersAction[argparse.ArgumentParser]"]:
    """The argument tree and its subcommand action."""
    p = argparse.ArgumentParser(prog="tasks")
    sub = p.add_subparsers(dest="cmd", required=True)
    _add_litigate(sub)

    # Built when run (``_cmd_later``): their parsers import the drafting kind's modules.
    for name, (help_, _module) in _LAZY.items():
        lazy = sub.add_parser(name, help=help_, **_LATER)
        lazy.add_argument("rest", nargs=argparse.REMAINDER)
        lazy.set_defaults(fn=_cmd_later)
    _add_tools(sub)
    v = sub.add_parser("validate-config", help="validate a firm config file")
    v.add_argument("path")
    v.set_defaults(fn=_cmd_validate)
    return p, sub


def main(argv: list[str] | None = None) -> int:
    return _dispatch(_tree()[0].parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
