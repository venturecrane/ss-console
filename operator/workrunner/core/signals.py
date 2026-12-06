"""The signal inbox: answers, approvals, help cleared or handed back, stops and re-runs.

Builder B owns this file. ``receive`` only records (it runs outside the
runner, from the command line or the harness); ``apply_pending`` applies them
at the start of every tick, in arrival order (D2). An idem key seen before is a
duplicate (same payload) or a conflict (different payload): the first wins and
the later one is recorded, at apply time, so the record keeps arrival order.

Payloads (``type`` is one of SIGNAL_TYPES):
  answer        {"code": <question code or "cost_limit">, "value": str}
  approval      {"approved": bool}
  help_clear    {"clearance": str}
  help_step_in  {"result": <the blocked step's result>}
  stop          {}
  rerun         {"inputs": {...}}
"""

from __future__ import annotations

from typing import Any

from workrunner.core import hashing
from workrunner.core.runtime import Next, Runtime, StepRun
from workrunner.core.store import Store, job
from workrunner.ports.errors import StopRequested

SIGNAL_TYPES = ("answer", "approval", "help_clear", "help_step_in", "stop", "rerun")


def receive(st: Store, *, job_id: int, idem_key: str, payload: dict[str, Any], now: float) -> int:
    """Record one signal for the next tick. Never applies it."""
    kind = payload.get("type")
    if kind not in SIGNAL_TYPES:
        raise ValueError(f"signal type {kind!r}")
    with st.tx() as conn:
        job(conn, job_id)
        cur = conn.execute(
            "INSERT INTO signals (idem_key, job_id, type, payload_json, payload_hash, state, received_at) "
            "VALUES (?, ?, ?, ?, ?, 'new', ?)",
            (idem_key, job_id, kind, hashing.canonical(payload), hashing.sha256_of(payload), now),
        )
    return int(cur.lastrowid or 0)


def pending_count(rt: Runtime) -> int:
    return int(rt.store.conn.execute("SELECT COUNT(*) FROM signals WHERE state = 'new'").fetchone()[0])


def apply_pending(rt: Runtime) -> None:
    """Tick phase 1: apply every new signal in arrival order (answers, approvals, help, stop, re-run)."""
    if pending_count(rt):
        raise NotImplementedError("builder B: signals.apply_pending (re-runs within it are builder C's rules)")


def ctx_stop_check(rt: Runtime, run: StepRun) -> None:
    """Inside should_pause(): a job with a stop recorded raises StopRequested in the step."""
    if job(rt.store.conn, run.job_id)["stop_requested"]:
        raise StopRequested(f"job {run.job_id}")


def on_stopped(rt: Runtime, run: StepRun) -> Next:
    """The step's child raised StopRequested: ``stopped / stop_requested``, no response (D7). ``release``."""
    raise NotImplementedError("builder B: signals.on_stopped (a stop during a running step)")
