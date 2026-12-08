"""One child process per step attempt, and the runner's side of every Ctx call.

The child is ``sys.executable -m workrunner.core.child`` with a fixed argv and
no shell; what it runs is named on its first stdin line. The runner reads the
child's stdout without blocking, so one long step never holds up another
job's quick one. ``timeout_s`` is enforced by killing the child.
"""

from __future__ import annotations

import json
import os
import select
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import IO, Any

from workrunner.core import drain, effects, help, kept, signals, spend, steps, waits, work
from workrunner.core.runtime import CtxRefused, Runtime, StepRun
from workrunner.ports.errors import CostLimitReached, StopRequested, WorkDeferred
from workrunner.ports.model import ModelReply

_PACKAGE_PARENT = str(Path(__file__).resolve().parents[2])
# -P (3.11+): no working directory or script directory on sys.path. The one import path is
# PYTHONPATH, fixed below to the directory holding the workrunner package.
CHILD_ARGV = (sys.executable, "-P", "-m", "workrunner.core.child")
# The step child's whole environment. Nothing is inherited from the runner, whose environment
# may hold credentials a step must never see; these are the names a Python process needs to
# import the package and read and write text the same way on every machine.
CHILD_ENV: dict[str, str] = {
    "PYTHONPATH": _PACKAGE_PARENT,
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONUTF8": "1",  # UTF-8 everywhere, without depending on which locales the machine has
}
CHILD_ENV_NAMES: tuple[str, ...] = tuple(CHILD_ENV)


class ChildGone(Exception):
    """The child closed its output with no outcome (it crashed or was killed)."""


class Child:
    def __init__(self, proc: subprocess.Popen[bytes], deadline: float) -> None:
        self.proc = proc
        self.deadline = deadline
        # A bytearray: a long line (a kept file's bytes) arrives in many chunks, and appending to
        # bytes would copy the whole line again for each one.
        self._buf = bytearray()
        # How far into _buf is known to hold no newline, so each read scans only the new bytes.
        self._scanned = 0
        stdout = proc.stdout
        if stdout is None:
            raise RuntimeError("child has no stdout")
        self._out = stdout
        os.set_blocking(stdout.fileno(), False)

    @classmethod
    def spawn(
        cls, *, start: dict[str, Any], timeout_s: float, monotonic_now: float, log: IO[bytes] | None = None
    ) -> Child:
        proc = subprocess.Popen(  # noqa: S603 - argv is CHILD_ARGV, the interpreter and a fixed module name; no shell
            list(CHILD_ARGV),
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=log if log is not None else subprocess.DEVNULL,
            env=dict(CHILD_ENV),
            # The kind's own directory: a step's relative path means its kind's files, never the runner's.
            cwd=str(Path(start["plugin"]).parent),
        )
        child = cls(proc, monotonic_now + timeout_s)
        child.send(start)
        return child

    def fileno(self) -> int:
        return self._out.fileno()

    def send(self, message: dict[str, Any]) -> None:
        stdin = self.proc.stdin
        if stdin is None:
            raise ChildGone("no stdin")
        try:
            stdin.write((json.dumps(message) + "\n").encode("utf-8"))
            stdin.flush()
        except (BrokenPipeError, ValueError) as exc:
            raise ChildGone(str(exc)) from exc

    def read_messages(self) -> list[dict[str, Any]]:
        """Every whole line the child has written so far. Raises ChildGone at end of output."""
        while True:
            try:
                chunk = os.read(self.fileno(), 65536)
            except BlockingIOError:
                break
            if not chunk:
                lines = self._take_lines()
                if lines:
                    return lines
                raise ChildGone(f"exit {self.proc.poll()}")
            self._buf += chunk
        return self._take_lines()

    def _take_lines(self) -> list[dict[str, Any]]:
        last = self._buf.rfind(b"\n", self._scanned)
        if last < 0:
            self._scanned = len(self._buf)
            return []
        whole = bytes(self._buf[:last])
        del self._buf[: last + 1]
        self._scanned = len(self._buf)  # what is left after the last newline holds none
        return [json.loads(line) for line in whole.split(b"\n") if line.strip()]

    def timed_out(self, monotonic_now: float) -> bool:
        return monotonic_now >= self.deadline

    def kill(self) -> None:
        if self.proc.poll() is None:
            self.proc.kill()
        self.proc.wait()
        for stream in (self.proc.stdin, self.proc.stdout):
            if stream is not None:
                stream.close()


def wait_readable(children: Sequence[Child], timeout: float) -> None:
    """Sleep until a child has output or the timeout passes."""
    if not children:
        return
    select.select([c.fileno() for c in children], [], [], timeout)


# -- Ctx calls, served by the runner ---------------------------------------------------------------


def _should_pause(rt: Runtime, run: StepRun, args: dict[str, Any]) -> bool:
    signals.ctx_stop_check(rt, run)
    if drain.ctx_should_pause(rt, run):
        run.paused = True
        return True
    return False


#: What a work run asked with ``reply_at_cap`` gets when its reservation is refused at the job's cap: a reply
#: saying so, nothing reserved or paid. The step decides (the chronology's one more read run goes to help).
OVER_CAP = "over_cap"


def _work(rt: Runtime, run: StepRun, a: dict[str, Any]) -> Any:
    """Ctx.work. A run asked with ``reply_at_cap`` and refused at the job's cap, with no limit met before it
    in this attempt, is answered ``{ok: False, error_code: over_cap}`` instead of ending the attempt at the
    cost question. The allowance, and every run asked without it, end the attempt as they always have."""
    before = run.limit_hit
    try:
        return work.ctx_work(
            rt,
            run,
            str(a["call_key"]),
            str(a["brief"]),
            list(a["reads"]),
            int(a["timeout_s"]),
            None if a.get("max_cost_micros") is None else int(a["max_cost_micros"]),
        )
    except CostLimitReached as exc:
        if a.get("reply_at_cap") is not True or before is not None or (str(exc) or "cap") != "cap":
            raise
        run.limit_hit = None  # this refusal is the step's to answer: the attempt goes on
        reply = {"ok": False, "error_code": OVER_CAP, "files": [], "files_refused": [], "result": {}}
        return ModelReply(content={**reply, "usage_micros": 0}, cost_micros=0).to_wire()


Op = Callable[[Runtime, StepRun, dict[str, Any]], Any]
OPS: dict[str, Op] = {
    "inputs": lambda rt, run, a: steps.ctx_inputs(rt, run),
    "result_of": lambda rt, run, a: steps.ctx_result_of(rt, run, str(a["step_id"])),
    "answer": lambda rt, run, a: waits.ctx_answer(rt, run, str(a["code"])),
    "clearance": lambda rt, run, a: help.ctx_clearance(rt, run),
    "saved": lambda rt, run, a: steps.ctx_saved(rt, run),
    "save": lambda rt, run, a: steps.ctx_save(rt, run, a["value"]),
    "model": lambda rt, run, a: spend.ctx_model(rt, run, str(a["call_key"]), dict(a["request"])),
    "work": lambda rt, run, a: _work(rt, run, a),
    "effect": lambda rt, run, a: effects.ctx_effect(rt, run, str(a["key"]), str(a["target"]), dict(a["payload"])),
    "read": lambda rt, run, a: steps.ctx_read(rt, run, str(a["target"]), dict(a["query"])),
    "library.examples": lambda rt, run, a: steps.ctx_library_examples(rt, run, str(a["document_kind"])),
    "library.read": lambda rt, run, a: steps.ctx_library_read(rt, run, str(a["doc_id"])),
    "keep": lambda rt, run, a: kept.ctx_keep(
        rt, run, str(a["name"]), str(a["data"]), a.get("part"), int(a.get("offset") or 0)
    ),
    "keep.piece": lambda rt, run, a: kept.ctx_keep_piece(rt, run, str(a["part"]), int(a["offset"]), str(a["data"])),
    "scratch": lambda rt, run, a: kept.ctx_scratch(rt, run),
    "keep_file": lambda rt, run, a: kept.ctx_keep_file(rt, run, str(a["name"]), str(a["file"])),
    "kept": lambda rt, run, a: kept.ctx_kept(
        rt, run, dict(a["ref"]), None if a.get("offset") is None else int(a["offset"])
    ),
    "should_pause": _should_pause,
    "now": lambda rt, run, a: rt.now(),
}


def note_call(rt: Runtime, run: StepRun, request: dict[str, Any]) -> None:
    """Once per Ctx call, when it arrives: count it and let the harness act first (D19)."""
    run.ctx_calls += 1
    if rt.hooks.before_ctx_reply is not None:
        rt.hooks.before_ctx_reply(run, str(request.get("name")))


def serve(rt: Runtime, run: StepRun, request: dict[str, Any]) -> dict[str, Any]:
    """The reply to one Ctx call. StoreFault and LeaseLost propagate: the caller retries or drops the step."""
    op = OPS.get(str(request.get("name")))
    if op is None:
        return {"error": f"no Ctx call {request.get('name')!r}"}
    try:
        return {"ok": op(rt, run, dict(request.get("args") or {}))}
    except (CtxRefused, KeyError, TypeError, ValueError) as exc:
        return {"error": f"{type(exc).__name__}: {exc}"}
    except CostLimitReached as exc:
        run.limit_hit = run.limit_hit or str(exc) or "cap"
        return {"raise": "cost_limit", "detail": str(exc)}
    except StopRequested as exc:
        run.stop_served = True  # the runner decides from this, whatever the child reports next
        return {"raise": "stop", "detail": str(exc)}
    except WorkDeferred as exc:
        run.deferred = run.deferred or str(exc) or "deferred"
        return {"raise": "deferred", "detail": str(exc)}
