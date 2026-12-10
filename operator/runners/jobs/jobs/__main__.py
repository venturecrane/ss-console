"""CLI: `jobs run <job_dir> [--from STAGE] [--dry-run] [--firm-config PATH]
[--pricing PATH] [--json]`, `jobs rehearse <job_dir> [--redo STAGE,...]
[--firm-config PATH] [--pricing PATH] [--json]`, `jobs dag`,
`jobs validate-config PATH`."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from typing import Any

from .medchron import config as config_mod, dag, driver as driver_mod, rehearsal
from . import proof_mode, stop_request, verdict as verdict_mod


def _cmd_run(args: argparse.Namespace) -> int:
    try:
        # Progress goes to stderr: with --json, stdout is the machine-read
        # verdict and nothing else (the daemon parses it; live-caught
        # 2026-08-31 when interleaved [run] lines made the report unreadable
        # and a real refusal recorded as "exited 4 without a verdict").
        # Routing our own lines away from stdout fixed the lines we emit and
        # nothing else, so the verdict is also written to a file the daemon
        # prefers (ss#2906, verdict.py) -- a library's banner on stdout can no
        # longer cost a finished run its outcome.
        d = driver_mod.Driver(
            Path(args.job_dir),
            firm_config=args.firm_config,
            pricing=args.pricing,
            dry_run=args.dry_run,
            start=args.start,
            redo=tuple(x.strip() for x in (getattr(args, "redo", "") or "").split(",") if x.strip()),
            log=lambda m: print(m, file=sys.stderr),
        )
        outcomes = d.run()
    except (driver_mod.DriverError, config_mod.ConfigError) as exc:
        print(f"jobs: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - the envelope or budget refused; the CLI prints a sentence, never a trace
        print(f"jobs: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    # Only a real run writes the file. A rehearsal is handed the SAME job dir
    # and must never leave a verdict there: the daemon would read it as the
    # next attempt's outcome.
    verdict_mod.write(Path(args.job_dir), driver_mod.to_json(outcomes))
    print(driver_mod.to_json(outcomes) if args.json else driver_mod.report(outcomes))
    return _exit_code(outcomes)


def _cmd_demand(args: argparse.Namespace) -> int:
    """One demand job (``demand/run.py``). Same verdict contract as ``run``:
    the JSON list goes to verdict.json and stdout, progress to stderr."""
    import json

    from .demand import firm as demand_firm, job as demand_job
    from .demand.run import DemandRun

    try:
        r = DemandRun(
            Path(args.job_dir), inputs_dir=args.inputs, pricing=args.pricing, log=lambda m: print(m, file=sys.stderr)
        )
    except (demand_firm.DemandConfigError, demand_job.DemandJobError) as exc:
        print(f"jobs: {exc}", file=sys.stderr)
        return 2
    v = r.run()
    payload = json.dumps(v.to_list())
    verdict_mod.write(Path(args.job_dir), payload)
    print(payload)
    return {"delivered": 0, "held": 3, "failed": 1}.get(v.outcome, 1)


def _argv_without_redo(argv: list[str]) -> list[str]:
    """``argv`` with ``--redo`` and its value removed: the stages it reopened
    are already reopened in the job's state, and reopening them again in the
    fresh process would redo finished (paid) work."""
    out: list[str] = []
    skip = False
    for a in argv:
        if skip:
            skip = False
        elif a == "--redo":
            skip = True
        elif not a.startswith("--redo="):
            out.append(a)
    return out


def _reexec_without_redo() -> None:
    """Replace this process with a fresh run of the same command (same pid, so
    the daemon's child bookkeeping and stdout verdict are unchanged)."""
    import os

    argv = _argv_without_redo(sys.argv)
    # `python -m jobs` puts this file's path in argv[0]; run it as a module
    # again, or its relative imports break. The installed `jobs` script runs
    # as itself.
    head = ["-m", "jobs"] if argv[0].endswith("__main__.py") else [argv[0]]
    sys.stdout.flush()
    sys.stderr.flush()
    # nosemgrep: python.lang.security.audit.dangerous-os-exec-tainted-env-args.dangerous-os-exec-tainted-env-args - re-runs this process with its own argv (the daemon's fixed `jobs draft <job_dir>` line) minus --redo; no input reaches it
    os.execv(sys.executable, [sys.executable, *head, *argv[1:]])


def _cmd_draft(args: argparse.Namespace) -> int:
    """One drafting job (``drafting/run.py``). Same verdict contract as
    ``demand``: the JSON list goes to verdict.json and stdout, progress to
    stderr. ``--redo`` (a resume request's stages) reopens those stages."""
    import json

    from .drafting import firm as drafting_firm, job as drafting_job
    from .drafting.revise.propounded_run import runner_for

    try:
        # A revision of a filed brief (the broker put ``revise`` on the
        # envelope from its job store) never reads the matter file; one of
        # every filed response of a request carries ``units`` (set_run.py),
        # and of every filed propounded set, ``units`` on a discovery_set
        # (propounded_run.py).
        job = drafting_job.load(Path(args.job_dir))
        runner = runner_for(job.revise, job.document_class)
        r = runner(
            Path(args.job_dir),
            inputs_dir=args.inputs,
            pricing=args.pricing,
            log=lambda m: print(m, file=sys.stderr),
            reexec=_reexec_without_redo,
        )
    except (drafting_firm.DraftingConfigError, drafting_job.DraftingJobError) as exc:
        print(f"jobs: {exc}", file=sys.stderr)
        return 2
    for stage in (x.strip() for x in (args.redo or "").split(",") if x.strip()):
        st = r._state()
        if st.pop(stage, None) is not None:
            r._put(stage, {"status": "reopened"})
    v = r.run()
    payload = json.dumps(v.to_list())
    verdict_mod.write(Path(args.job_dir), payload)
    print(payload)
    return {"delivered": 0, "held": 3, "failed": 1}.get(v.outcome, 1)


def _report_of(job_dir: Path) -> str:
    """The litigation job's ``report`` as its job file names it (``status``
    when absent or unreadable: the status run then refuses the file itself)."""
    import json

    try:
        data = json.loads((job_dir / "job.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return "status"
    return str(data.get("report") or "status") if isinstance(data, dict) else "status"


def _litigation_run(args: argparse.Namespace, run_cls, lit_rehearse, lit_firm):
    """The run ``jobs litigate`` asked for: the real job, or a rehearsal
    (read-only seat, its own state dir, an optional read limit, a report)."""
    jd = Path(args.job_dir)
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
    lit_rehearse.ensure_job(jd, lit_firm.load(args.inputs).data["firm"]["slug"], [])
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
    """One litigation status job (``litigation/run.py``). The verdict is ONE
    JSON object: the only line on stdout, and the same text in verdict.json.
    Everything else the run (or a library it imports) writes to stdout is
    sent to stderr. Exit 0 delivered, 1 held, 2 failed."""
    import contextlib
    import json

    from .litigation import firm as lit_firm, job as lit_job, rehearse as lit_rehearse
    from .litigation.outcome import Verdict
    from .litigation.run import LitigationRun

    with contextlib.redirect_stdout(sys.stderr):
        try:
            r = _litigation_run(args, LitigationRun, lit_rehearse, lit_firm)
        except lit_rehearse.RehearsalError as exc:
            v = Verdict("failed", stage="setup", reason=str(exc))
        except lit_job.LitigationJobError as exc:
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
    verdict_mod.write(Path(args.job_dir), payload)
    print(payload)
    return v.exit_code


def _cmd_d12_seed(args: argparse.Namespace) -> int:
    """Save a delivered discovery breakdown's case results (with SMD's later
    corrections) as the records the next list reuses
    (``litigation/discovery12/carry.py``). Keys come from the source job's own
    texts. Prints ONE JSON object: what was saved and every case left out with
    its reason. The seat is opened read-only."""
    import contextlib
    import json

    from .litigation.discovery12 import carry
    from .litigation.discovery12.run import Discovery12Run
    from .litigation.rehearse import ReadOnlySeat

    jd = Path(args.job_dir)
    finals = json.loads(Path(args.finals).read_text(encoding="utf-8"))
    if not isinstance(finals, list):
        print(json.dumps({"error": "--finals is not a list of case records"}))
        return 2

    def read_only():
        from .seat import open_seat

        return ReadOnlySeat(open_seat(r.job.slug))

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


def _cmd_negotiate(args: argparse.Namespace) -> int:
    """One negotiation-watch job (``negotiation/run.py``). The verdict is ONE
    JSON object: stdout's only line, and the same text in verdict.json.
    Exit 0 delivered, 2 failed."""
    import contextlib
    import json

    from .negotiation.run import EXIT, NegotiationRun

    with contextlib.redirect_stdout(sys.stderr):
        try:
            if proof_mode.active():
                v = _negotiate_proof(args)
            else:
                run = NegotiationRun(
                    Path(args.job_dir),
                    state_dir=args.state_dir,
                    pricing=args.pricing,
                    log=lambda m: print(m, file=sys.stderr),
                )
                v = run.run()
        except Exception as exc:  # noqa: BLE001 - a verdict, never a trace on stdout
            v = {"verdict": "failed", "stage": "setup", "reason": f"unexpected: {type(exc).__name__}: {str(exc)[:300]}"}
    payload = json.dumps(v)
    verdict_mod.write(Path(args.job_dir), payload)
    print(payload)
    return EXIT.get(str(v.get("verdict")), 2)


def _negotiate_proof(args: argparse.Namespace) -> dict[str, Any]:
    """A proof run of the negotiation watch (``proof_mode.py``): the job's own
    envelope through the dry-run path (``negotiation/dryrun.py``), with a
    throwaway cursor inside the job dir. Its report is the artifact SMD reads.

    The throwaway cursor starts as a COPY of the cursor the lane hands the
    child (in a proof run, the twin's own copy of the real one,
    ``proof_run.seed_state``), so the proof measures what the live run would
    do from the state it would read; with none, the dry run seeds as a first
    run does. Nothing is ever written back (2026-10-13: a litigation proof on
    an empty state passed while live held on the stored one)."""
    import shutil

    from .negotiation import dryrun
    from .negotiation.run import default_state_dir

    state = Path(args.job_dir) / "state"
    src = default_state_dir()
    if not state.exists() and src.is_dir() and src.resolve() != state.resolve():
        shutil.copytree(src, state, symlinks=False, ignore_dangling_symlinks=True)
    run = dryrun.NegotiationDryRun(
        Path(args.job_dir),
        state_dir=Path(args.job_dir) / "state",
        pricing=args.pricing,
        log=lambda m: print(m, file=sys.stderr),
    )
    summary = run.run()
    ok = summary.get("verdict") == "delivered"
    return {
        **summary,
        "verdict": proof_mode.OUTCOME if ok else "failed",
        "stage": "write" if ok else str(summary.get("stage") or "dry_run"),
    }


def _cmd_negotiate_dry_run(args: argparse.Namespace) -> int:
    """The negotiation watch on real data, stopping before any write or email
    (``negotiation/dryrun.py``). One JSON summary line on stdout."""
    import contextlib
    import json

    from .negotiation import dryrun

    wd = Path(args.workdir)
    with contextlib.redirect_stdout(sys.stderr):
        dryrun.write_job(
            wd,
            slug=args.slug,
            seed_saved_before=args.seed_saved_before,
            design=args.design,
            firm_words=[w.strip().lower() for w in args.firm_words.split(",") if w.strip()],
            statuses=[s.strip() for s in args.statuses.split(",") if s.strip()],
            cap_usd=args.cap_usd,
            job_id="01DRYRVN000000000000000000",
        )
        run = dryrun.NegotiationDryRun(
            wd,
            pricing=args.pricing,
            only_matters=[m.strip() for m in args.matters.split(",") if m.strip()],
            log=lambda m: print(m, file=sys.stderr),
        )
        summary = run.run()
    print(json.dumps(summary))
    return 0 if summary.get("verdict") == "delivered" else 2


def _add_negotiate_dry_run(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    dr = sub.add_parser("negotiate-dry-run", help="the negotiation watch on real data; no write, no email")
    dr.add_argument("workdir", help="a THROWAWAY dir: job.json, the cursor and the report land here")
    dr.add_argument("--slug", required=True)
    dr.add_argument("--seed-saved-before", default="", help="the first-run cutoff (UTC ISO), as authored")
    dr.add_argument("--design", default="", help="the firm's Negotiation Details design guid")
    dr.add_argument("--firm-words", default="")
    dr.add_argument("--statuses", default="Open")
    dr.add_argument("--matters", default="", help="limit to these matter ids or numbers, comma-separated")
    dr.add_argument("--cap-usd", type=float, default=20.0, help="the run's spend cap")
    dr.add_argument("--pricing", default=None)
    dr.set_defaults(fn=_cmd_negotiate_dry_run)


def _cmd_negotiate_correct_summary(args: argparse.Namespace) -> int:
    """One tab's Operator-written summary brought in line with its rows
    (``negotiation/correct.py``). One JSON line on stdout: before, after."""
    import contextlib
    import json

    from .negotiation import correct
    from .seat import open_seat

    accepted: dict[int, str] = {}
    for pair in args.accepted:
        row, _, when = pair.partition("=")
        accepted[int(row)] = when.strip()
    with contextlib.redirect_stdout(sys.stderr):
        seat: Any = open_seat(args.slug)  # the client backend (on the Machine); its .client is the connector's
        layout = correct.bind_layout(seat.client, args.design)
        out = correct.correct(layout, args.matter, args.plaintiff_index, accepted, args.write)
    print(json.dumps(out, default=str))
    return 0 if out["status"] in ("written", "would_write") or out["status"].startswith("unchanged") else 2


def _add_negotiate_correct_summary(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    cs = sub.add_parser("negotiate-correct-summary", help="rewrite one tab's Operator summary from its rows; no email")
    cs.add_argument("--slug", required=True)
    cs.add_argument("--design", default="", help="the firm's Negotiation Details design guid")
    cs.add_argument("--matter", required=True, help="the matter id")
    cs.add_argument("--plaintiff-index", type=int, default=0)
    cs.add_argument(
        "--accepted", action="append", default=[], help="ROW=YYYY-MM-DD: a document showed that row's offer accepted"
    )
    cs.add_argument("--write", action="store_true", help="write it (without: show only)")
    cs.set_defaults(fn=_cmd_negotiate_correct_summary)


def _add_tools(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    """The commands SMD runs by hand on a seat, beside the lanes' own."""
    from . import lane_proof_cli, rewake
    from .demand import replay as demand_replay

    _add_negotiate_dry_run(sub)
    demand_replay.add(sub)
    _add_negotiate_correct_summary(sub)
    lane_proof_cli.add(sub)
    rewake.add(sub)


def _exit_code(outcomes) -> int:
    worst = {"delivered": 0, "dry_run": 0, "rehearsed": 0, "held": 3, "refused": 4, "failed": 1}
    return max(worst.get(o.outcome, 1) for o in outcomes) if outcomes else 1


def _cmd_rehearse(args: argparse.Namespace) -> int:
    """Every $0 gate against a COPY of the job's workdir; nothing spent, nothing
    real touched. The workdir path goes to stderr; the verdict is stdout."""
    redo = tuple(x.strip() for x in (args.redo or "").split(",") if x.strip())
    try:
        _copy, outcomes = rehearsal.run(
            Path(args.job_dir),
            firm_config=args.firm_config,
            pricing=args.pricing,
            log=lambda m: print(m, file=sys.stderr),
            redo=redo,
        )
    except (driver_mod.DriverError, config_mod.ConfigError, rehearsal.RehearsalError) as exc:
        print(f"jobs: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - same contract as run: a sentence, never a trace
        print(f"jobs: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2
    print(driver_mod.to_json(outcomes) if args.json else driver_mod.report(outcomes))
    return _exit_code(outcomes)


def _cmd_dag(_args: argparse.Namespace) -> int:
    problems = dag.validate_dag()
    for s in dag.STAGES:
        kind = "decide" if s.decision else ("paid" if s.paid else ("ext" if s.external else "free"))
        print(f"{s.name:24s} {kind:6s} {s.scope:5s} {s.script}")
    if problems:
        print("\n".join(problems), file=sys.stderr)
        return 1
    return 0


def _cmd_validate(args: argparse.Namespace) -> int:
    try:
        cfg = config_mod.load(args.path)
    except config_mod.ConfigError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    print(f"{cfg.path}: OK ({cfg.slug})")
    return 0


def _cmd_explain_date(args: argparse.Namespace) -> int:
    """Record why a billed date of service is not in the chronology, so a held
    dos_check passes on resume. Internal only: nothing here reaches the firm."""
    import datetime
    import json
    from pathlib import Path

    from .medchron import dos_check, job as job_mod

    try:
        datetime.date.fromisoformat(args.date)
    except ValueError:
        print(f"jobs: {args.date!r} is not a date in YYYY-MM-DD form")
        return 2
    if not args.reason.strip():
        print("a reason is required")
        return 2
    try:
        job = job_mod.load(Path(args.job_dir))
    except Exception as exc:  # noqa: BLE001 - the CLI prints a sentence, never a trace
        print(f"jobs: {type(exc).__name__}: {exc}")
        return 2
    run = job.data_root / job.slug / "runs" / args.unit
    if not run.is_dir():
        print(f"no run directory {run}")
        return 2
    path = run / dos_check.EXPLAINED_FILE
    rows = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else []
    rows.append({"date": args.date, "reason": args.reason.strip()})
    path.write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    print(f"recorded {args.date} in {path}")
    return 0


def _dispatch(args: argparse.Namespace) -> int:
    """Run the chosen command. A job run (``run``, ``draft``) watches for the
    daemon's Machine-stop checkpoint (``stop_request.py``) and exits 76 at it,
    writing no verdict, so the job stays claimed and the next boot resumes it."""
    if args.cmd in ("run", "draft") and not getattr(args, "dry_run", False):
        stop_request.arm(args.job_dir)
    elif args.cmd in ("demand", "negotiate", "litigate"):
        # No Machine-stop checkpoint in these runners (a seat restart drains
        # them as before); SMD's job stop still lands at their next model call.
        stop_request.arm_smd(args.job_dir)
    try:
        return int(args.fn(args))
    except stop_request.StopRequested as stop:
        print(f"jobs: {stop}; exiting {stop_request.STOP_EXIT} for the next boot to resume", file=sys.stderr)
        return stop_request.STOP_EXIT


def _add_litigate(sub: "argparse._SubParsersAction[argparse.ArgumentParser]") -> None:
    """``litigate`` (one litigation job) and ``litigate-d12-seed`` (the discovery
    breakdown's saved records from a delivered job)."""
    lt = sub.add_parser("litigate", help="run one litigation status job, inventory to read-back")
    lt.add_argument("job_dir")
    lt.add_argument("--inputs", default=None, help="the litigation inputs dir (default: JOBS_LITIGATION_INPUTS)")
    lt.add_argument("--pricing", default=None)
    lt.add_argument("--redo", default="", help="comma-separated stages to reopen (a resume request)")
    lt.add_argument("--state-dir", default=None, help="the persistent state dir (default: the lane's, on the volume)")
    lt.add_argument(
        "--rehearse",
        default=None,
        metavar="REPORT_JSON",
        help="run through book, gates and parity on a read-only seat; file nothing; write the report here",
    )
    lt.add_argument("--read-limit", type=int, default=None, help="rehearsal: read only this many matters")
    lt.add_argument("--read-matters", default="", help="rehearsal: matter ids read first, comma-separated")
    lt.add_argument(
        "--offline", action="store_true", help="rehearsal: no seat; replay a copied job dir from its cached text"
    )
    lt.add_argument("--full", action="store_true", help="discovery breakdown: read every case, saved records or not")
    lt.add_argument(
        "--reuse-check",
        action="store_true",
        help="discovery proof: rebuild every reused case, read none, spend nothing",
    )
    lt.set_defaults(fn=_cmd_litigate)
    sd = sub.add_parser("litigate-d12-seed", help="save a delivered discovery breakdown's corrected case results")
    sd.add_argument("job_dir", help="the delivered discovery12 job the results came from")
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
# A lane's child builds the whole argument tree before it runs its own command.
# These three parsers import the drafting lane's modules at their top (their
# choices and constants), so building them eagerly put 84 drafting modules in
# every chronology child, and nearly any drafting change into the chronology's
# fingerprint (``bin/lib/lane_fingerprints.py``). Each is registered by its name
# and help only and takes every word after it (no option prefix: NUL); its
# handler puts the real parser in the stand-in's place, in the same tree, and
# parses again, so help, usage and errors read as they always have
# (``test_cli_lazy_parsers.py`` pins them against the real parsers).
_LATER = {"add_help": False, "prefix_chars": "\x00"}


def _cmd_later(args: argparse.Namespace) -> int:
    if args.cmd == "firmbase":
        from .firmbase.cli import add_parser
    elif args.cmd == "library-setup":
        from .library_setup.cli import add_parser
    elif args.cmd == "library-list":
        from .library_setup.listing import add_parser
    else:
        from .library_setup.stock import add_parser
    p, sub = _tree()
    real = argparse.ArgumentParser(prog="jobs").add_subparsers(dest="cmd", required=True)
    add_parser(real)
    sub.choices[args.cmd] = real.choices[args.cmd]
    return _dispatch(p.parse_args([args.cmd, *args.rest]))


def _tree() -> tuple[argparse.ArgumentParser, "argparse._SubParsersAction[argparse.ArgumentParser]"]:
    """The argument tree and its subcommand action."""
    p = argparse.ArgumentParser(prog="jobs")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="run a job envelope through the DAG")
    r.add_argument("job_dir")
    r.add_argument("--from", dest="start", default=None, help="resume from this stage")
    r.add_argument(
        "--redo",
        default="",
        help="comma-separated stages to reopen before the walk; a resume names the stages the fix touched",
    )
    r.add_argument("--dry-run", action="store_true", help="author nothing, run nothing, report decisions and holds")
    r.add_argument("--firm-config", default=None)
    r.add_argument("--pricing", default=None)
    r.add_argument("--json", action="store_true")
    r.set_defaults(fn=_cmd_run)
    rh = sub.add_parser("rehearse", help="run every $0 gate against a copy of the workdir; spend nothing")
    rh.add_argument("job_dir")
    rh.add_argument("--redo", default="", help="comma-separated $0 stages to reopen in the copy before the walk")
    rh.add_argument("--firm-config", default=None)
    rh.add_argument("--pricing", default=None)
    rh.add_argument("--json", action="store_true")
    rh.set_defaults(fn=_cmd_rehearse)
    dm = sub.add_parser("demand", help="run one demand job (gap audit + draft demand) from pull to read-back")
    dm.add_argument("job_dir")
    dm.add_argument("--inputs", default=None, help="the demand firm-inputs dir (default: JOBS_DEMAND_INPUTS)")
    dm.add_argument("--pricing", default=None)
    dm.set_defaults(fn=_cmd_demand)
    dr = sub.add_parser("draft", help="run one drafting job (one document of one class) from pull to read-back")
    dr.add_argument("job_dir")
    dr.add_argument("--inputs", default=None, help="the drafting firm-inputs dir (default: JOBS_DRAFTING_INPUTS)")
    dr.add_argument("--pricing", default=None)
    dr.add_argument("--redo", default="", help="comma-separated stages to reopen (a resume request)")
    dr.set_defaults(fn=_cmd_draft)
    _add_litigate(sub)
    from .casefile.cli import add_parser as _casefile_parser
    from .records.cli import add_parser as _records_parser

    _casefile_parser(sub)
    # Built when run (``_cmd_later``): their parsers import the drafting lane's modules.
    fb = sub.add_parser("firmbase", help="make a firm's base from one of its filed Word documents", **_LATER)
    fb.add_argument("rest", nargs=argparse.REMAINDER)
    fb.set_defaults(fn=_cmd_later)
    ls = sub.add_parser("library-setup", help="find the firm's own files to set up one kind from; reads only", **_LATER)
    ls.add_argument("rest", nargs=argparse.REMAINDER)
    ls.set_defaults(fn=_cmd_later)
    lk = sub.add_parser(
        "library-stock", help="make a firm's discovery, demand or chronology library file from its own papers", **_LATER
    )
    lk.add_argument("rest", nargs=argparse.REMAINDER)
    lk.set_defaults(fn=_cmd_later)
    ll = sub.add_parser(
        "library-list", help="what the firm's Document Library holds for one kind; reads only", **_LATER
    )
    ll.add_argument("rest", nargs=argparse.REMAINDER)
    ll.set_defaults(fn=_cmd_later)
    _records_parser(sub)
    ng = sub.add_parser("negotiate", help="run one negotiation-watch job: new offer documents to Negotiation Details")
    ng.add_argument("job_dir")
    ng.add_argument("--pricing", default=None)
    ng.add_argument("--state-dir", default=None, help="the lane's persistent state dir (default: on the volume)")
    ng.set_defaults(fn=_cmd_negotiate)
    _add_tools(sub)
    d = sub.add_parser("dag", help="print the stage order and validate it")
    d.set_defaults(fn=_cmd_dag)
    v = sub.add_parser("validate-config", help="validate a firm config file")
    v.add_argument("path")
    v.set_defaults(fn=_cmd_validate)
    pr = sub.add_parser("probe", help="run a registered gate's planted violation; exit 0 only when it is refused")
    pr.add_argument("gate", choices=["claim_audit", "extractive", "cross_client", "provenance"])
    pr.set_defaults(fn=lambda a: __import__("jobs.medchron.probes", fromlist=["run_probe"]).run_probe(a.gate))
    ex = sub.add_parser("explain-date", help="record why a billed date of service is not in the chronology")
    ex.add_argument("job_dir")
    ex.add_argument("unit")
    ex.add_argument("date", help="YYYY-MM-DD")
    ex.add_argument("reason")
    ex.set_defaults(fn=_cmd_explain_date)
    return p, sub


def main(argv: list[str] | None = None) -> int:
    return _dispatch(_tree()[0].parse_args(argv))


if __name__ == "__main__":
    raise SystemExit(main())
