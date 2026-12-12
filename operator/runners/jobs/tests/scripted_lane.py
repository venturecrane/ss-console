"""A chronology lane WITH a child, for the shared daemon's tests only. Not product code.

The seat has had no chronology run of its own since 2026-12-12: ``MedchronLane``
never admits a job (``RUNS_ON_SEAT`` false) and starts no child; the firm's
workspace makes every chronology. But the chronology lane was the vehicle of
the shared ``Daemon``'s tests (a tick, a wake and its retries, the reply watch,
the proof gate, the infrastructure retry, an ending the broker did not take,
``jobs rewake``), and those mechanisms still run on the seat for every lane and
for a chronology the workspace delivers. This stand-in gives those tests a lane
with a scripted child again: the job file and the verdict mapping the lane had
before 2026-12-12, cut to what the shared mechanisms read (no redo, no update
outcome, no coverage record). A test of the chronology's own verdict wording
does not belong here; it went with the run.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from jobs import job_notes, requeue, run_record, spend, verdict as verdict_mod
from jobs.broker_client import BrokerError
from jobs.daemon import TERMINAL
from jobs.medchron import unrecorded
from jobs.medchron.lane import MedchronLane
from jobs.proof import watch as proof_watch


def _ledger_fields(outcomes: list[dict[str, Any]]) -> tuple[str, dict[str, Any], str | None]:
    """(state, ledger fields, stage) from a non-empty verdict list, as the lane mapped them."""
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


class ScriptedChronologyLane(MedchronLane):
    """``MedchronLane`` with the child it no longer has: runs, maps the verdict, wakes."""

    RUNS_ON_SEAT = True

    def _write_job(self, job_id: str) -> Path:
        jd = self.job_dir(job_id)
        env = json.loads((jd / "envelope.json").read_text(encoding="utf-8"))
        (jd / "data").mkdir(exist_ok=True)
        doc = {"slug": self.customer_slug, "matter": env.get("matter"), "units": env.get("units")}
        (jd / "job.yaml").write_text(json.dumps(doc), encoding="utf-8")
        self._chown_child(jd)
        return jd

    def _report(self, job_id: str, code: int, out: str) -> str:
        outcomes = verdict_mod.read(self.job_dir(job_id), out)
        stage: str | None = None
        if not outcomes:
            state, fields = "failed", {"reason": verdict_mod.lost(code)[:500]}
        else:
            state, fields, stage = _ledger_fields(outcomes)
        reported = fields.get("cents")
        cents = spend.recorded_cents(self.job_dir(job_id), self.LANE, reported if isinstance(reported, int) else None)
        if cents or "cents" in fields:
            fields["cents"] = cents
        if not proof_watch.in_proof_run(self) and requeue.maybe_requeue(self, job_id, outcomes, state, fields, stage):
            return "requeued"
        paged_before = dict(self._daemon_state(job_id).get("proof_alerts") or {})
        self.proof_recorded = None
        state, fields = proof_watch.settle(self, job_id, outcomes, state, fields)
        fields["run"] = run_record.block(
            "end" if state == "delivered" else "stop",
            stage=stage,
            reason=fields.get("reason") if state != "delivered" and outcomes else None,
            code=None if outcomes or state == "delivered" else "no_verdict",
            with_release=state == "delivered",
        )
        missed = ""
        try:
            self.broker.record(job_id, state, fields)
        except BrokerError as exc:
            missed = str(exc) or type(exc).__name__
        finished = self.clock() if state in TERMINAL or state == "held" else None
        self._write_state(job_id, state=state, finished_at=finished, reason=fields.get("reason"))
        if state == "failed" and (self._daemon_state(job_id).get("proof_alerts") or {}) == paged_before:
            job_notes.tell(self, job_id, why=str(fields.get("reason") or "the job ended failed"))
        if finished is not None and proof_watch.wake_owed(self, state, fields.get("reason")):
            task = self._compose_wake(job_id, state, fields, stage=stage)
            self._write_state(job_id, wake={"pending": True, "attempts": 0, "task": task})
        if missed:
            proof = state == "delivered" and self.proof_recorded is False
            unrecorded.keep(self, job_id, state, fields, proof=proof, why=missed)
        return state

    def poll_requests(self) -> None:
        super().poll_requests()
        if not unrecorded.retry(self):
            return

    def before_wipe(self, job_id: str) -> None:
        unrecorded.at_wipe(self, job_id)
