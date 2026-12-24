"""One agent run: the claude shim under ops-job on the client's key, as bin/ops-monitor starts its lead.

A request's runs are reserved and counted with its other paid runs, by its route (finish.py ``reserve``, ``settle``).
Each may spend half of what is left, so it and the paid runs it starts never pass the limit together.
"""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import time
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from eight.plumbing import since as reading
from eight.record import Place, Record
from eight.tool import SEAT_APP

if TYPE_CHECKING:
    from eight.finish import Route

PAGES = Path(__file__).resolve().parent / "pages"
OPS_JOB, CLAUDE = "/opt/ops/bin/ops-job", "/opt/ops/bin/claude"
LEAST_USD = 0.50  # bin/ops-monitor's runaway stop: with less than this left, nothing is started


class CostLimit(Exception):
    """The request reached its cost limit."""


class Stopped(Exception):
    """A step stopped without finishing: the Supervisor may start it again, once."""


def launch(place: Place, settings: Path, message: str, limit: float, sid: str, out: Path, lock: int | None = None,
           seconds: float | None = None, lead: str = "") -> None:  # fmt: skip
    """The run, its words in ``out``. ``seconds``: past it the run is killed, all of it, and :class:`Stopped` raised.
    ``lead``: a Lead's step, by name. Its ``thread`` moves the mark of what the work is made from, and no other's may."""
    env = {k: v for k, v in os.environ.items() if k not in ("OPS_HAND_WORK", "FLY_API_TOKEN", reading.STEP)} | {
        "OPS_LEAD": "1"
    }
    env.update({SEAT_APP: place.seat_app}, **({reading.STEP: lead} if lead else {}))  # eight.tool reads both
    cmd = [OPS_JOB, CLAUDE, "-p", message, "--session-id", sid, "--model", place.model, "--settings", str(settings),
           "--max-budget-usd", f"{limit:.2f}", "--permission-mode", "auto", "--output-format", "json"]  # fmt: skip
    with out.open("w", encoding="utf-8") as said:
        run = subprocess.Popen(  # noqa: S603 - no shell: the fixed shim path, our own words as one argument
            cmd, cwd=place.repo, env=env, stdin=subprocess.DEVNULL, stdout=said,
            pass_fds=() if lock is None else (lock,), start_new_session=seconds is not None,
        )  # fmt: skip
        try:
            run.wait(seconds)
        except subprocess.TimeoutExpired as exc:
            os.killpg(run.pid, signal.SIGKILL)
            run.wait()
            raise Stopped("agent_timed_out") from exc


def answer(out: Path) -> dict[str, Any] | None:
    """The run's JSON result, or None when it left none (killed)."""
    said = out.read_text(encoding="utf-8", errors="replace").splitlines() if out.exists() else []
    try:
        return next((json.loads(line) for line in said if line.startswith("{")), None)
    except ValueError:
        return None


def words(got: dict[str, Any] | None) -> str:
    if got is None:
        raise Stopped("agent_killed")
    if got.get("subtype") == "error_max_budget_usd":
        raise CostLimit
    if got.get("is_error") or not str(got.get("result") or "").strip():
        raise Stopped("agent_failed")
    return str(got["result"])


def run(rec: Record, route: Route, step: str, message: str, lead: bool = False) -> str:
    """The step's words. A run of this step that finished after its Coordinator died is taken, not paid for again."""
    last = rec.state.get("run") or {}
    if last.get("step") == step and not last.get("taken"):
        out = Path(last["out"])
        if (got := answer(out)) is None:
            route.settle(out, last["sid"], last["since"])
        rec.save(run={**last, "taken": True})
        with contextlib.suppress(Stopped):
            return words(got)
    if (money := route.reserve(LEAST_USD)) is None:
        raise CostLimit
    (out, limit), sid = money, str(uuid.uuid4())
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rec.save(run={"step": step, "sid": sid, "since": since, "out": str(out)})
    launch(rec.place, route.agent_settings(rec.place.repo), message, limit, sid, out, rec.lock,
           lead=step if lead else "")  # fmt: skip
    if (got := answer(out)) is not None:
        rec.save(run={**rec.state["run"], "taken": True})
    return words(got)
