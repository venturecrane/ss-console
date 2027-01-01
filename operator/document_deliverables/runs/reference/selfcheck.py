"""The scenario table without pytest, and the kill-and-restart proof, for the seat's own image.

Three subcommands, each taking ``--state DIR``:

``matrix``  runs every row of the answer key, and each row's kill matrix, with
            plain checks; one line per row; exits 1 if any row fails.
``serve``   starts one task whose step runs for a while, prints ``mid-step``
            when that step is under way, and keeps the runner going after the
            task ends so a caller can ``docker exec`` into it. Started again on
            the same directory (after a kill) it recovers the task and carries on.
``verify``  checks that task: it was killed inside its long step, it then ended
            ``finished``, and each response and the one outside act happened once.

The long-running kind is written into the state directory by ``serve``, a
declaration and a plug-in beside the reference kinds, so this proof also
adds a kind without touching the runner.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
import time
from collections.abc import Sequence
from pathlib import Path

from document_deliverables.runs.core import intake, states, store
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Hooks, Runtime, StepRun
from document_deliverables.runs.reference import scenarios
from document_deliverables.runs.reference.harness import KINDS_SOURCE, DriverFailed, run_scenario
from document_deliverables.runs.reference.matrix import kill_matrix
from document_deliverables.runs.reference.observe import check_expect, observe
from document_deliverables.runs.reference.scenarios.schema import Scenario
from document_deliverables.runs.standins.clock import SystemClock
from document_deliverables.runs.standins.kit import standin_ports

MARKER = "mid-step"
SERVE_KIND = "slow_note"
SERVE_KEY = "selfcheck:serve"
LONG_STEP = "long"
LONG_STEP_S = 8
IDLE_S = 0.2

SERVE_TOML = f"""\
kind = "{SERVE_KIND}"
version = 1
plugin = "plugin.py"
max_attempts = 3
retry_backoff_s = 0

[inputs.note]
type = "str"

[cost]
cap_micros = 0

[effects.file_note]
text = "file one note with an outside receiver"

[[step]]
id = "{LONG_STEP}"
mode = "code"
reads = ["note"]
timeout_s = {LONG_STEP_S * 4}

[[step]]
id = "file"
mode = "code"
after = ["{LONG_STEP}"]
effects = ["file_note"]
"""

SERVE_PLUGIN = f'''\
import time

from document_deliverables.runs.api import CheckVerdict, Done, Retry


def run_step(step_id, ctx):
    if ctx.should_pause():
        return Retry()
    if step_id == "{LONG_STEP}":
        time.sleep({LONG_STEP_S})
        return Done({{"note": ctx.inputs()["note"]}})
    ctx.effect("file_note", "notes", {{"note": ctx.result_of("{LONG_STEP}")["note"]}})
    return Done({{"filed": True}})


def check_step(step_id, ctx, result):
    return CheckVerdict(ok=True)
'''


def say(line: str) -> None:
    print(line, flush=True)


# -- matrix ----------------------------------------------------------------------------------------


def row_problems(row: Scenario, base: Path, *, kills: bool) -> list[str]:
    try:
        run_scenario(row, base / "clean")
        problems = check_expect(row, observe(row, base / "clean"))
        if kills and row.kill_matrix and not problems:
            problems += kill_matrix(row, base / "kills")
    except (DriverFailed, RuntimeError) as exc:
        last = [line for line in str(exc).splitlines() if line.strip()]
        return [last[-1] if last else type(exc).__name__]
    return problems


def cmd_matrix(state: Path, only: Sequence[str], *, kills: bool) -> int:
    rows = [r for r in scenarios.ALL if not only or r.id in only]
    unknown = set(only) - {r.id for r in rows}
    if unknown:
        say(f"FAIL no such rows: {sorted(unknown)}")
        return 1
    failed = 0
    for row in rows:
        problems = row_problems(row, state / row.id, kills=kills)
        failed += bool(problems)
        say(f"{'FAIL' if problems else 'PASS'} {row.id}" + (f": {'; '.join(problems)}" if problems else ""))
    say(f"{len(rows) - failed} passed, {failed} failed")
    return 1 if failed else 0


# -- serve -----------------------------------------------------------------------------------------


def _serve_runtime(state: Path) -> Runtime:
    extra = state / "kinds"
    (extra / SERVE_KIND).mkdir(parents=True, exist_ok=True)
    (extra / SERVE_KIND / "kind.toml").write_text(SERVE_TOML, encoding="utf-8")
    (extra / SERVE_KIND / "plugin.py").write_text(SERVE_PLUGIN, encoding="utf-8")
    registry = Registry([KINDS_SOURCE, extra])
    ports = standin_ports(state / "standins.db", clock=SystemClock())
    return Runtime(store.Store(state / "state.db"), registry, ports, state)


def cmd_serve(state: Path) -> int:
    state.mkdir(parents=True, exist_ok=True)
    rt = _serve_runtime(state)
    told = False

    def on_ctx(run: StepRun, op: str) -> None:
        nonlocal told
        if run.step.id == LONG_STEP and not told:
            told = True
            say(MARKER)

    rt.hooks = Hooks(before_ctx_reply=on_ctx)
    task_id = intake.submit(
        rt.store,
        rt.registry,
        kind=SERVE_KIND,
        inputs={"note": "a note to file"},
        routine_id="selfcheck",
        reply_to="selfcheck-reader",
        now=rt.now(),
        submit_key=SERVE_KEY,
    )
    runner = Runner(rt)
    say(f"serving task {task_id}; recovered {runner.start()}")
    ended = False
    try:
        while True:
            runner.tick()
            state_now = str(store.task(rt.store.conn, task_id)["state"])
            if not ended and state_now in states.TERMINAL and runner.idle():
                ended = True
                say(f"ended {state_now}")
            if runner.sessions:
                runner.wait_io(IDLE_S)
            else:
                time.sleep(IDLE_S)
    finally:
        runner.close()


# -- verify ----------------------------------------------------------------------------------------


def verify_problems(state: Path) -> list[str]:
    db = sqlite3.connect(f"file:{state / 'state.db'}?mode=ro", uri=True)
    sdb = sqlite3.connect(f"file:{state / 'standins.db'}?mode=ro", uri=True)
    try:
        found = db.execute("SELECT id, state FROM jobs WHERE submit_key = ?", (SERVE_KEY,)).fetchone()
        if found is None:
            return ["no served task in this state directory"]
        task_id, ending = int(found[0]), str(found[1])
        out = [] if ending == "finished" else [f"the task is {ending}, not finished"]
        attempts = db.execute(
            "SELECT outcome FROM attempts WHERE job_id = ? AND step = ? ORDER BY id", (task_id, LONG_STEP)
        ).fetchall()
        if not any(a[0] is None for a in attempts[:-1]) or attempts[-1:] != [("done",)]:
            out.append(f"the long step was not killed mid-way and then done: attempts {[a[0] for a in attempts]}")
        evs = [r[0] for r in db.execute("SELECT type FROM events WHERE job_id = ? ORDER BY id", (task_id,))]
        if "recovered" not in evs:
            out.append("no restart recovered the task")
        prefix = f"{task_id}:%"
        sent = sdb.execute(
            "SELECT which, COUNT(*) FROM responder_sent WHERE idem_key LIKE ? GROUP BY idem_key ORDER BY MIN(seq)",
            (prefix,),
        ).fetchall()
        if sent != [("got_it", 1), ("here_it_is", 1)]:
            out.append(f"responses sent: {sent}, expected got_it and here_it_is once each")
        applied = sdb.execute(
            "SELECT COUNT(*), COUNT(DISTINCT idem_key) FROM doorway_applied WHERE idem_key LIKE ?", (prefix,)
        ).fetchone()
        if tuple(applied) != (1, 1):
            out.append(f"outside acts applied {applied[0]} times under {applied[1]} keys, expected once")
        return out
    finally:
        db.close()
        sdb.close()


def cmd_verify(state: Path) -> int:
    problems = verify_problems(state)
    for problem in problems:
        say(f"FAIL {problem}")
    if problems:
        return 1
    say("PASS the served task ended finished after a kill mid-step, each response and act once")
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        prog="python -m document_deliverables.runs.reference.selfcheck", description=(__doc__ or "").splitlines()[0]
    )
    sub = ap.add_subparsers(dest="command", required=True)
    m = sub.add_parser("matrix", help="every row of the answer key, with its kill matrix")
    m.add_argument("--state", required=True, type=Path)
    m.add_argument("--row", action="append", default=[], help="only this row (repeatable)")
    m.add_argument("--no-kills", action="store_true", help="skip the kill matrices")
    for name in ("serve", "verify"):
        sub.add_parser(name).add_argument("--state", required=True, type=Path)
    args = ap.parse_args(argv)
    if args.command == "matrix":
        return cmd_matrix(args.state, args.row, kills=not args.no_kills)
    return cmd_serve(args.state) if args.command == "serve" else cmd_verify(args.state)


if __name__ == "__main__":
    sys.exit(main())
