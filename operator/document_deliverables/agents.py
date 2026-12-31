"""One agent run: the claude shim under ops-job on the client's key, as bin/ops-monitor starts its lead.

A request's runs are reserved and counted with its other paid runs, by its route (finish.py ``reserve``).
Each may spend half of what is left, so it and the paid runs it starts never pass the limit together."""

from __future__ import annotations

import contextlib
import json
import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path
from typing import TYPE_CHECKING, Any

from document_deliverables.plumbing import SEAT_APP, cost
from tasks.seat_env import SEAT_TOKEN
from document_deliverables.record import Place, Record

if TYPE_CHECKING:
    from document_deliverables.finish import Route

PAGES = Path(__file__).resolve().parent / "pages"
OPS_JOB, CLAUDE, SETTINGS = "/opt/ops/bin/ops-job", "/opt/ops/bin/claude", "operator/document_deliverables/settings.json"  # fmt: skip
#: This run's python, as settings.json allows it: the venv ops-machine/run chose, or the one before it.
PYTHON = f"runners/{'jobs' if '/runners/jobs/' in sys.executable else 'tasks'}/.venv/bin/python"
LEAST_USD = 0.50  # bin/ops-monitor's runaway stop: with less than this left, nothing is started


class CostLimit(Exception):
    """The request reached its cost limit."""


class Stopped(Exception):
    """A step stopped without finishing: the Supervisor may start it again, once."""


def launch(place: Place, message: str, limit: float, sid: str, out: Path, lock: int | None = None,
           seconds: float | None = None) -> None:  # fmt: skip
    """The run, its words in ``out``. ``seconds``: past it the run is killed, all of it, and :class:`Stopped` raised."""
    env = {k: v for k, v in os.environ.items() if k != SEAT_TOKEN}
    env.update({"OPS_LEAD": "1", SEAT_APP: place.seat_app})  # document_deliverables.tool reads the second
    cmd = [OPS_JOB, CLAUDE, "-p", message, "--session-id", sid, "--model", place.model, "--settings", str(place.repo / SETTINGS),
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


def run(rec: Record, route: Route, step: str, message: str) -> str:
    """The step's words. A run of this step that finished after its Coordinator died is taken, not paid for again."""
    last = rec.state.get("run") or {}
    if last.get("step") == step and not last.get("taken"):
        out = Path(last["out"])
        if (got := answer(out)) is None:
            cost.settle_agent(out, last["sid"])
        rec.save(run={**last, "taken": True})
        with contextlib.suppress(Stopped):
            return words(got)
    if (money := route.reserve(LEAST_USD)) is None:
        raise CostLimit
    (out, limit), sid = money, str(uuid.uuid4())
    rec.save(run={"step": step, "sid": sid, "out": str(out)})
    launch(rec.place, message, limit, sid, out, rec.lock)
    if (got := answer(out)) is not None:
        rec.save(run={**rec.state["run"], "taken": True})
    return words(got)
