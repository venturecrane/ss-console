"""One agent run: the claude shim under ops-job on the client's key, as bin/ops-monitor starts its lead.

A request's runs are reserved and counted with its other paid runs (prepare_reads ``reserve``, ``conversation_left``), so the
limit is one number whoever spent it. Each run may spend half of what is left, so that it and the paid reads it starts
beside itself (side_run.py) can never pass the limit together.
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
from typing import Any

from workrunner_adapters import lead_spend, prepare_reads

from eight.record import Place, Record

PAGES = Path(__file__).resolve().parent / "pages"
LEAST_USD = 0.50  # bin/ops-monitor's runaway stop: with less than this left, nothing is started


class CostLimit(Exception):
    """The request reached its cost limit."""


class Stopped(Exception):
    """A step stopped without finishing: the Supervisor may start it again, once."""


def launch(place: Place, message: str, limit: float, sid: str, out: Path, lock: int | None = None,
           seconds: float | None = None) -> None:  # fmt: skip
    """The run, its words in ``out``. ``seconds``: past it the run is killed, all of it, and :class:`Stopped` raised."""
    env = {k: v for k, v in os.environ.items() if k not in ("OPS_HAND_WORK", "FLY_API_TOKEN")} | {"OPS_LEAD": "1"}
    settings = place.repo / "operator" / "ops-machine" / "finisher" / "lead-settings.json"
    cmd = [os.environ.get("OPS_JOB", "/opt/ops/bin/ops-job"), os.environ.get("OPS_CLAUDE_SHIM", "/opt/ops/bin/claude"),
           "-p", message, "--session-id", sid, "--model", place.model, "--settings", str(settings),
           "--max-budget-usd", f"{limit:.2f}", "--permission-mode", "auto", "--output-format", "json"]  # fmt: skip
    keep = () if lock is None else (lock,)
    with out.open("w", encoding="utf-8") as said:
        run = subprocess.Popen(  # noqa: S603 - the shim, with our own words
            cmd, cwd=place.repo, env=env, stdin=subprocess.DEVNULL, stdout=said, pass_fds=keep,
            start_new_session=seconds is not None,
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


def run(rec: Record, step: str, message: str) -> str:
    """The step's words. A run of this step that finished after its Coordinator died is taken, not paid for again."""
    last = rec.state.get("run") or {}
    if last.get("step") == step and not last.get("taken"):
        out = Path(last["out"])
        if (got := answer(out)) is None:
            cost = lead_spend.spent(lead_spend.projects_dir(), last["sid"], last["since"])
            if cost is not None:  # else it stays counted at all it was given
                prepare_reads.settle(out, cost)
        rec.save(run={**last, "taken": True})
        with contextlib.suppress(Stopped):
            return words(got)
    left = prepare_reads.conversation_left(rec.home)  # what today's lead spent on it before the switch counts too
    if left < LEAST_USD:
        raise CostLimit
    out, sid = prepare_reads.reserve(rec.home, "eight", left / 2), str(uuid.uuid4())
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rec.save(run={"step": step, "sid": sid, "since": since, "out": str(out)})
    launch(rec.place, message, left / 2, sid, out, rec.lock)
    if (got := answer(out)) is not None:
        rec.save(run={**rec.state["run"], "taken": True})
    return words(got)
