"""A chronology kind of work WITH a child, for the shared daemon's tests only. Not product code.

The seat has had no chronology run of its own since 2026-12-12: ``MedchronWorkKind``
never admits a task (``RUNS_ON_SEAT`` false) and starts no child; the firm's
workspace makes every chronology. But the chronology kind of work was the vehicle of
the shared ``Daemon``'s tests (a tick, a wake and its retries, the reply watch,
the proof gate, the infrastructure retry, an ending the broker did not take,
``tasks rewake``), and those mechanisms still run on the seat for every kind of work and
for a chronology the workspace delivers. This stand-in gives those tests a kind of work
with a scripted child again: the task file and the verdict mapping the kind of work had
before 2026-12-12, cut to what the shared mechanisms read (no redo, no update
outcome, no coverage record, no unrecorded-ending store: that went with the
run, 2026-12-14). A test of the chronology's own verdict wording
does not belong here; it went with the run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from tasks import task_notes, requeue, run_record, spend, verdict as verdict_mod
from tasks.broker_client import BrokerError
from tasks.daemon import TERMINAL
from tasks.medchron.work_kind import MedchronWorkKind
from tasks.proof import holds, watch as proof_watch


def _ledger_fields(outcomes: list[dict[str, Any]]) -> tuple[str, dict[str, Any], str | None]:
    """(state, ledger fields, stage) from a non-empty verdict list, as the kind mapped them."""
    rank = {"delivered": 0, "dry_run": 0, "held": 1, "refused": 2, "failed": 3}
    worst = max(outcomes, key=lambda o: rank.get(str(o.get("outcome")), 3))
    outcome = str(worst.get("outcome"))
    cents = int(round(max(float(o.get("dollars") or 0) for o in outcomes) * 100))
    pages = int(max(int(o.get("pages") or 0) for o in outcomes))
    documents = int(max(int(o.get("documents") or 0) for o in outcomes))
    reason = worst.get("reason")
    stage = str(worst.get("stage") or "") or None
    state = {"refused": "held", "delivered": "delivered", "held": "held"}.get(outcome, "failed")
    if outcome == "refused":
        reason = f"refused: {reason}"
    fields: dict[str, Any] = {"documents": documents, "pages": pages, "cents": cents}
    if reason:
        fields["reason"] = str(reason)[:500]
    if state == "delivered":
        fields["delivery"] = {
            "folder_id": worst.get("folder_id"),
            "files": [f for o in outcomes for f in (o.get("files") or [])],
        }
    return state, fields, stage


def _wake_owed(d: Any, state: str, reason: Any) -> bool:
    """Whether the scripted ending leaves a wake: every ending but a failed chronology's, and a held one's only
    when it goes back as an update."""
    if d.WORK_KIND != "medchron" or state not in ("failed", "held"):
        return True
    return state == "held" and holds.classify("medchron", reason)[0] == holds.REROUTED_TO_UPDATE


class ScriptedChronologyWorkKind(MedchronWorkKind):
    """``MedchronWorkKind`` with the child it no longer has: runs, maps the verdict, wakes."""

    RUNS_ON_SEAT = True

    def _write_task(self, task_id: str) -> Path:
        jd = self.task_dir(task_id)
        env = json.loads((jd / "envelope.json").read_text(encoding="utf-8"))
        (jd / "data").mkdir(exist_ok=True)
        doc = {"slug": self.customer_slug, "matter": env.get("matter"), "units": env.get("units")}
        (jd / "job.yaml").write_text(json.dumps(doc), encoding="utf-8")
        self._chown_child(jd)
        return jd

    def _report(self, task_id: str, code: int, out: str) -> str:
        outcomes = verdict_mod.read(self.task_dir(task_id), out)
        stage: str | None = None
        if not outcomes:
            state, fields = "failed", {"reason": verdict_mod.lost(code)[:500]}
        else:
            state, fields, stage = _ledger_fields(outcomes)
        reported = fields.get("cents")
        cents = spend.recorded_cents(
            self.task_dir(task_id), self.WORK_KIND, reported if isinstance(reported, int) else None
        )
        if cents or "cents" in fields:
            fields["cents"] = cents
        if not proof_watch.in_proof_run(self) and requeue.maybe_requeue(self, task_id, outcomes, state, fields, stage):
            return "requeued"
        paged_before = dict(self._daemon_state(task_id).get("proof_alerts") or {})
        self.proof_recorded = None
        state, fields = proof_watch.settle(self, task_id, outcomes, state, fields)
        fields["run"] = run_record.block(
            "end" if state == "delivered" else "stop",
            stage=stage,
            reason=fields.get("reason") if state != "delivered" and outcomes else None,
            code=None if outcomes or state == "delivered" else "no_verdict",
            with_release=state == "delivered",
        )
        try:
            self.broker.record(task_id, state, fields)
        except BrokerError:
            pass  # the state file keeps it, as every kind's ending does
        finished = self.clock() if state in TERMINAL or state == "held" else None
        self._write_state(task_id, state=state, finished_at=finished, reason=fields.get("reason"))
        if state == "failed" and (self._daemon_state(task_id).get("proof_alerts") or {}) == paged_before:
            task_notes.tell(self, task_id, why=str(fields.get("reason") or "the task ended failed"))
        if finished is not None and _wake_owed(self, state, fields.get("reason")):
            task = self._compose_wake(task_id, state, fields, stage=stage)
            self._write_state(task_id, wake={"pending": True, "attempts": 0, "task": task})
        return state
