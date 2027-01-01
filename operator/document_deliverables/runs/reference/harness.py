"""Runs one scenario row against a temp state directory with the stand-ins.

Two halves. ``Driver`` lives in a child process (``python -m
document_deliverables.runs.reference.harness drive``): it sets the world up, submits the tasks,
ticks the runner and performs each script action at its moment (D19). A kill
(``os._exit(137)`` at a crash point) ends that process; ``run_scenario`` in the
calling process then starts it again on the same directory, and the driver
carries on from its saved progress with a fresh runner (D20). When it ends,
``observe`` reads what happened from the runner's and the stand-ins' files.

The driver saves its progress BEFORE performing each action, so an action is
never done twice by a restart. The only action that can end the process is
KillAt, and it must not be re-armed.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from document_deliverables.runs.core import crashpoint, effects, intake, signals, spend, states
from document_deliverables.runs.core.registry import Registry
from document_deliverables.runs.core.runner import Runner
from document_deliverables.runs.core.runtime import Hooks, Runtime, StepRun
from document_deliverables.runs.core.store import Store, task
from document_deliverables.runs.reference import (
    actions_a,
    actions_b,
    actions_c,
    actions_e,
    actions_f,
    actions_g,
    scenarios,
)
from document_deliverables.runs.reference.scenarios import schema, schema_agent, schema_batch
from document_deliverables.runs.standins.clock import START, ManualClock
from document_deliverables.runs.standins.doorway import StandinDoorway
from document_deliverables.runs.standins.kit import standin_ports
from document_deliverables.runs.standins.library import StandinLibrary

KINDS_SOURCE = Path(__file__).resolve().parent / "kinds"
OPERATOR_DIR = Path(__file__).resolve().parents[3]
DRIVE_TIMEOUT_S = 90.0
PROCESS_TIMEOUT_S = 180.0
ROUTINE = "routine-1"
DOCUMENT_KIND = "report"
SOURCE_TARGET = "records"
MAX_RESTARTS = 6


class DriverFailed(RuntimeError):
    """The driver process exited with an error. ``stderr`` is its whole error output, traceback included."""

    def __init__(self, row_id: str, code: int, stderr: str) -> None:
        super().__init__(f"{row_id}: driver exited {code}\n{stderr[-4000:]}")
        self.code = code
        self.stderr = stderr


class DriverStuck(RuntimeError):
    pass


Handler = Callable[["Driver", Any, int], None]


def _advance_clock(driver: Driver, action: schema.AdvanceClock, index: int) -> None:
    # Absolute, from the script, so a restart that repeats this cannot move time twice.
    target = START + sum(a.seconds for a in driver.row.script[: index + 1] if isinstance(a, schema.AdvanceClock))
    driver.clock.set(max(driver.clock.now(), target))


def _kill_at(driver: Driver, action: schema.KillAt, index: int) -> None:
    crashpoint.arm(action.point, driver.primary, action.ordinal)


def _store_fault(driver: Driver, action: schema.InjectStoreFault, index: int) -> None:
    driver.store.inject_fault(action.fault)


HANDLERS: dict[type, Handler] = {
    schema.AdvanceClock: _advance_clock,
    schema.KillAt: _kill_at,
    schema.InjectStoreFault: _store_fault,
    schema.AnswerClient: actions_b.answer_client,
    schema.Approve: actions_b.approve,
    schema.Refuse: actions_b.refuse,
    schema.HelperClear: actions_b.helper_clear,
    schema.HelperStepIn: actions_b.helper_step_in,
    schema.HelperSilent: actions_b.helper_silent,
    schema.Stop: actions_b.stop,
    schema.Signal: actions_b.raw_signal,
    schema.Rerun: actions_b.rerun,
    schema.SourceChanged: actions_a.source_changed,
    schema.Drain: actions_c.drain,
    schema.RestartWithKindVersion: actions_c.restart_with_kind_version,
    schema.RemoveKind: actions_c.remove_kind,
    schema_agent.ItemChanged: actions_e.item_changed,
    schema_batch.DrainInCall: actions_f.drain_in_call,
}


@dataclass
class Progress:
    next: int = 0
    primary: int | None = None
    companions: tuple[int, ...] = ()


class Driver:
    def __init__(self, row: schema.Scenario, state_dir: Path) -> None:
        self.row = row
        self.dir = state_dir
        self.kinds_dir = state_dir / "kinds"
        self._progress_path = state_dir / "progress.json"
        self._turns = actions_e.TurnCounter()
        self._last_run: StepRun | None = None
        fresh = not self._progress_path.exists()
        if fresh:
            shutil.copytree(KINDS_SOURCE, self.kinds_dir, ignore=shutil.ignore_patterns("__pycache__"))
            if row.plant_defect is not None:
                actions_c.plant_defect(self, row.plant_defect)
            self.progress = Progress()
        else:
            raw = json.loads(self._progress_path.read_text())
            self.progress = Progress(raw["next"], raw["primary"], tuple(raw["companions"]))
        self.open_runner()
        if fresh:
            self._seed_world()
            self.save()

    # -- the world -------------------------------------------------------------------------------

    def open_runner(self) -> None:
        """A fresh runner on this directory (startup recovery included). Also the restart builder C uses."""
        world = self.row.world
        self.ports = standin_ports(
            self.dir / "standins.db",
            level=self.row.level,
            receiver_lookup=world.receiver_lookup,
            receiver_fault=world.receiver_fault,
            call_micros=schema.STANDIN_CALL_MICROS,
        )
        self.ports.worker = actions_g.SecondWorker(self.dir / "standins.db", on_run=self._on_work_run)
        clock = self.ports.clock
        if not isinstance(clock, ManualClock):
            raise TypeError("the harness runs on the manual clock")
        self.clock = clock
        self.store = Store(self.dir / "state.db")
        self.registry = Registry([self.kinds_dir])
        self.rt = Runtime(self.store, self.registry, self.ports, self.dir, Hooks(before_ctx_reply=self._on_ctx))
        self.runner = Runner(self.rt)
        self.runner.start()

    def restart(self) -> None:
        self.runner.close()
        self.store.close()
        self.open_runner()

    def _seed_world(self) -> None:
        library, doorway = self.ports.library, self.ports.doorway
        if not isinstance(library, StandinLibrary) or not isinstance(doorway, StandinDoorway):
            raise TypeError("the harness seeds the stand-ins")
        library.seed(DOCUMENT_KIND, self.row.world.library_examples)
        doorway.seed_records(SOURCE_TARGET, self.row.world.source_records)
        actions_e.seed(self)
        if self.row.allowance_micros is not None:
            spend.set_allowance(self.store, self.row.allowance_micros)

    def save(self) -> None:
        tmp = self._progress_path.with_suffix(".tmp")
        p = self.progress
        tmp.write_text(json.dumps({"next": p.next, "primary": p.primary, "companions": list(p.companions)}))
        os.replace(tmp, self._progress_path)

    def submit_all(self) -> None:
        """Idempotent by submit key, so a kill right after a submit is answered by submitting again."""
        companions = tuple(
            self._submit(c.kind, c.inputs, f"{self.row.id}:companion:{i}", "requester-2")
            for i, c in enumerate(self.row.companions)
        )
        primary = self._submit(
            self.row.kind, self.row.inputs, f"{self.row.id}:primary", self.row.reply_to, self.row.cost_cap_micros
        )
        self.progress.primary, self.progress.companions = primary, companions
        self.save()

    def _submit(self, kind: str, inputs: dict[str, Any], key: str, reply_to: str | None, cap: int | None = None) -> int:
        return intake.submit(
            self.store,
            self.registry,
            kind=kind,
            inputs=dict(inputs),
            routine_id=ROUTINE,
            reply_to=reply_to,
            now=self.clock.now(),
            submit_key=key,
            cost_cap_micros=cap,
        )

    @property
    def primary(self) -> int:
        if self.progress.primary is None:
            raise RuntimeError("nothing submitted yet")
        return self.progress.primary

    # -- the script ------------------------------------------------------------------------------

    def _next(self) -> Any | None:
        return self.row.script[self.progress.next] if self.progress.next < len(self.row.script) else None

    def perform_chain(self) -> None:
        """The next action, then every one after it marked ``with_previous``, with no tick between."""
        self._perform_one()
        while (nxt := self._next()) is not None and nxt.when == "with_previous":
            self._perform_one()

    def _perform_one(self) -> None:
        index = self.progress.next
        action = self.row.script[index]
        self.progress.next = index + 1
        self.save()
        HANDLERS[type(action)](self, action, index)

    def _on_ctx(self, run: StepRun, op: str) -> None:
        self._last_run = run
        nxt = self._next()
        if nxt is None or run.task_id != self.progress.primary:
            self._turns.count(run, op)
            return
        if self._turns.at_moment(run, op, nxt.when):
            self.perform_chain()
        elif isinstance(nxt, schema_batch.DrainInCall):
            return  # performed from the worker, while the call is with it (_on_work_run)
        elif run.number == 1 and run.ctx_calls == 1 and nxt.when == f"during:{run.step.id}":
            self.perform_chain()

    def _on_work_run(self) -> None:
        """D42: a DrainInCall acts while the step's N-th paid call of an attempt is with the worker."""
        nxt, run = self._next(), self._last_run
        if not isinstance(nxt, schema_batch.DrainInCall) or run is None or run.task_id != self.progress.primary:
            return
        # As D33's moments do, it fires on the first attempt that reaches that call: the step's first, or the
        # one resumed after a kill before it. The driver saves its progress first, so it never fires twice.
        if nxt.when == f"during:{run.step.id}" and self._turns.calls(run) == nxt.call:
            self.perform_chain()

    def drive(self) -> None:
        try:
            self.submit_all()
            while (nxt := self._next()) is not None and nxt.when == "before_claim":
                self.perform_chain()
            self._loop()
        finally:
            self.runner.close()

    def _loop(self) -> None:
        deadline = time.monotonic() + DRIVE_TIMEOUT_S
        while True:
            self.runner.tick()
            if self._done():
                return
            if self.runner.idle():
                if self.progress.primary is not None and self.primary in self.rt.out_of_time:
                    # A work run found no time left in this sitting: the caller (the seat's next tick)
                    # starts a new one, a fresh runner on the same directory, which claims it at once.
                    self.restart()
                    continue
                nxt = self._next()
                if nxt is None:
                    return
                if nxt.when != "quiet":
                    raise DriverStuck(f"{self.row.id}: the runner is quiet; {type(nxt).__name__} waits for {nxt.when}")
                self.perform_chain()
                continue
            self.runner.wait_io(0.02)
            if time.monotonic() > deadline:
                raise DriverStuck(f"{self.row.id}: not done after {DRIVE_TIMEOUT_S}s")

    def _done(self) -> bool:
        """Every action done, the primary task ended, and nothing of its left to send or apply."""
        if self._next() is not None:
            return False
        if task(self.store.conn, self.primary)["state"] not in states.TERMINAL:
            return False
        return not effects.sendable_ids(self.store.conn, self.primary) and not signals.pending_count(self.rt)


# -- the calling side --------------------------------------------------------------------------------


@dataclass
class RunResult:
    codes: list[int]

    @property
    def kills(self) -> int:
        return sum(1 for c in self.codes if c == 137)


def _env(extra: dict[str, str] | None) -> dict[str, str]:
    env = {k: v for k, v in os.environ.items() if not k.startswith("WORKRUNNER_FAULT")}
    env["PYTHONPATH"] = os.pathsep.join(p for p in (str(OPERATOR_DIR), env.get("PYTHONPATH", "")) if p)
    env.update(extra or {})
    return env


def run_scenario(row: schema.Scenario, state_dir: Path, *, fault_env: dict[str, str] | None = None) -> RunResult:
    """Drive the row to its end, restarting after every kill. ``fault_env`` applies to the first process only."""
    state_dir.mkdir(parents=True, exist_ok=True)
    codes: list[int] = []
    env = _env(fault_env)
    argv = [
        sys.executable,
        "-m",
        "document_deliverables.runs.reference.harness",
        "drive",
        "--row",
        row.id,
        "--state",
        str(state_dir),
    ]
    for _ in range(MAX_RESTARTS):
        proc = subprocess.run(  # noqa: S603 - argv is the interpreter, this module and a row id from the table; no shell
            argv, env=env, capture_output=True, text=True, timeout=PROCESS_TIMEOUT_S, check=False
        )
        codes.append(proc.returncode)
        if proc.returncode == 0:
            return RunResult(codes)
        if proc.returncode != 137:
            raise DriverFailed(row.id, proc.returncode, proc.stderr)
        env = _env(None)
    raise RuntimeError(f"{row.id}: still not done after {MAX_RESTARTS} restarts")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="drive one scenario row (the harness's child process)")
    sub = ap.add_subparsers(dest="command", required=True)
    d = sub.add_parser("drive")
    d.add_argument("--row", required=True)
    d.add_argument("--state", required=True)
    args = ap.parse_args(argv)
    Driver(scenarios.by_id(args.row), Path(args.state)).drive()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
