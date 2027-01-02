"""One agent run: the claude shim under ops-job on the client's key, as bin/ops-supervisor starts its lead.
A request's runs are reserved and counted with its other paid runs, from one limit (coordinator/limit). Each may spend
half of what is left, so it and the paid runs it starts never pass the limit together."""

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

import document_deliverables
from document_deliverables.coordinator import limit
from document_deliverables.plumbing import SEAT_APP
from tasks import ledger
from document_deliverables.seat.wire.seat_env import SEAT_TOKEN
from document_deliverables.coordinator.record import Place, Record

SYSTEM = Path(document_deliverables.__file__).resolve().parent
OPS_TASK, CLAUDE, SETTINGS = "/opt/ops/bin/ops-job", "/opt/ops/bin/claude", "operator/document_deliverables/settings.json"  # fmt: skip
PRICES = SYSTEM.parent / "adapter/cost_telemetry/anthropic_pricing.json"


class CostLimit(Exception):
    """The request reached its cost limit."""


class Stopped(Exception):
    """A step stopped without finishing: the Supervisor may start it again, once."""


def page(agent: str) -> Path:
    """The page an agent is told: the link in ``pages/`` to the one in its own folder. ``settings.json`` closes the
    Worker's and the Checker's folders to a shell, pages with the code; nothing closes ``pages/``, so ``cat`` opens it too."""
    return SYSTEM / "pages" / f"{agent}.md"


def launch(place: Place, message: str, usd: float, sid: str, out: Path, lock: int | None = None,
           seconds: float | None = None) -> None:  # fmt: skip
    """The run, its words in ``out``. ``seconds``: past it the run is killed, all of it, and :class:`Stopped` raised."""
    env = {k: v for k, v in os.environ.items() if k != SEAT_TOKEN}
    env.update({"OPS_LEAD": "1", SEAT_APP: place.seat_app})  # document_deliverables.tool reads the second
    cmd = [OPS_TASK, CLAUDE, "-p", message, "--session-id", sid, "--model", place.model, "--settings", str(place.repo / SETTINGS),
           "--max-budget-usd", f"{usd:.2f}", "--permission-mode", "auto", "--output-format", "json"]  # fmt: skip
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
    for one more. Where there are several, ``parts`` in the state keeps them apart for what reads them line by line."""
    last, step = words(got), run["step"]
    if not (said := ledger.session_said(run["sid"], run.get("since", ""), last)):
        print(f"{rec.row} {step}: its transcript does not lead to its result, which is all that is kept")
    rec.save(parts={**rec.state.get("parts", {}), step: [*said[:-1], last] if len(said) > 1 else []})
    return "\n\n".join([*said[:-1], last])


def run(rec: Record, step: str, message: str, once: bool = False) -> str:
    """The step's words. A run of this step that finished after its Coordinator died is taken, not paid for again.
    ``once``: it is never run a second time, whatever became of the first."""
    last = rec.state.get("run") or {}
    if last.get("step") == step and (once or not last.get("taken")):
        out = Path(last["out"])
        if (got := answer(out)) is None:
            limit.settle(out, ledger.session_usd(PRICES, last["sid"]))
        rec.save(run={**last, "taken": True})
        with contextlib.suppress(*[] if once else [Stopped]):
            return all_said(rec, last, got)
    if (money := limit.give(rec.home, "eight", 0.5, least=limit.AGENT_START_LIMIT_USD)) is None:
        raise CostLimit
    (out, usd), sid = money, str(uuid.uuid4())
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rec.save(run={"step": step, "sid": sid, "out": str(out), "since": since})
    launch(rec.place, message, usd, sid, out, rec.lock)
    if (got := answer(out)) is not None:
        rec.save(run={**rec.state["run"], "taken": True})
    return all_said(rec, rec.state["run"], got)
