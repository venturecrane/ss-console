"""One agent run: the claude shim under ops-job on the client's key, as bin/ops-monitor starts its lead.
A request's runs are reserved and counted with its other paid runs, from one limit (plumbing/cost.py). Each may spend
half of what is left, so it and the paid runs it starts never pass the limit together."""

from __future__ import annotations

import contextlib
import json
import os
import re
import signal
import subprocess
import time
import uuid
from pathlib import Path
from typing import Any

from document_deliverables.plumbing import SEAT_APP, cost
from tasks import ledger
from tasks.seat_env import SEAT_TOKEN
from document_deliverables.record import Place, Record

PAGES = Path(__file__).resolve().parent / "pages"
OPS_JOB, CLAUDE, SETTINGS = "/opt/ops/bin/ops-job", "/opt/ops/bin/claude", "operator/document_deliverables/settings.json"  # fmt: skip
LEAST_USD = 0.50  # bin/ops-monitor's runaway stop: with less than this left, nothing is started
#: The last line asked for (asks.py): words that end with it are the whole answer, also where a tool is called after them.
CLOSED = re.compile(r"^\W*(?:VERDICT|LEAD|REPLY): .*\s*\Z", re.M)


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


def all_said(rec: Record, run: dict[str, Any], got: dict[str, Any] | None) -> str:
    """Every message the run ended a turn with: its result is the last alone, and a command that ends late wakes an agent
    for one more. Where its transcript does not lead to that result, the result, and the step is named in ``last_only``."""
    last = words(got)
    if not (said := ledger.session_said(run["sid"], run.get("since", ""), last, CLOSED)):
        rec.save(last_only=[*rec.state.get("last_only", []), run["step"]])
    return "\n\n".join([*said[:-1], last])


def run(rec: Record, step: str, message: str, once: bool = False) -> str:
    """The step's words. A run of this step that finished after its Coordinator died is taken, not paid for again.
    ``once``: it is never run a second time, whatever became of the first."""
    last = rec.state.get("run") or {}
    if last.get("step") == step and (once or not last.get("taken")):
        out = Path(last["out"])
        if (got := answer(out)) is None:
            cost.settle_agent(out, last["sid"])
        rec.save(run={**last, "taken": True})
        with contextlib.suppress(*[] if once else [Stopped]):
            return all_said(rec, last, got)
    if (money := cost.reserve(rec.home, "eight", 0.5, least=LEAST_USD)) is None:
        raise CostLimit
    (out, limit), sid = money, str(uuid.uuid4())
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rec.save(run={"step": step, "sid": sid, "out": str(out), "since": since})
    launch(rec.place, message, limit, sid, out, rec.lock)
    if (got := answer(out)) is not None:
        rec.save(run={**rec.state["run"], "taken": True})
    return all_said(rec, rec.state["run"], got)
