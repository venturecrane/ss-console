"""The seat sends one records request's confirmed plan (``send_by_workspace``'s ``apply``): the one send both
records routes share (``deliver``). A crash anywhere is finished by the same confirm, which runs this again
over the SAME saved plan (never a re-plan), and nothing is done twice:

* THE QUEUE COPY of the job is set aside first, so the daemon's own route never acts on a job being sent;
* EACH ATTACHMENT is spooled into the broker once, its handle saved before the row names it
  (``deliver.spooled``); one no longer in the run's folder as vetted is never sent (exit 3, SMD looks);
* THE ONE REVIEW ROW, to the person who asked in the request's own thread, with the plan's words and
  files, built once and saved before it is written (``deliver.row``); a row this job wrote is never
  written again;
* ROOT's APPROVE of exactly that row when the firm's config no longer asks for SMD's read
  (``records_lane.review_by_smd``: ``matter_file_delivery.review_first``); else the row waits for SMD;
* THE RECORD (``review``) and the lane's review watch, which records the job delivered once the gateway's
  sweeper has sent it (or, for a whole-request answer, failed with its code: the firm was told).

One send per job ever: one row per job (saved), and the broker's reply-once mark taken at the send's first
POST (``workspace_broker/records_reply``).
"""

from __future__ import annotations

import hashlib
from typing import Any

from .. import smd_stop
from ..workspace_write import Transient
from . import deliver

#: The verdict's proof block when nothing is attached (``proof/gate.problem``).
REVIEW = "code_only"


def _file(lane: Any, job_id: str, c: dict[str, Any]) -> dict[str, Any]:
    """One attachment as a review-row file, spooled once, its bytes the ones vetted in the plan."""
    data = lane.job_dir(job_id) / "data"
    path = data / c["path"]
    spooled = c["key"] in (lane._daemon_state(job_id).get(deliver.SPOOLED) or {})
    if not spooled and (not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != c["sha256"]):
        # The vetted bytes left the run's folder before they were spooled: nothing goes until SMD looks.
        raise Transient(f"attachment {c['key']} is not in the run's folder as vetted; nothing was sent")
    handle = deliver.spooled(lane, job_id, c["key"], path, c["sha256"], False)
    return {k: c[k] for k in ("file_id", "name", "sha256", "size", "pages", "page_count")} | {"handle": handle}


def verdict_of(plan: dict[str, Any]) -> dict[str, Any]:
    """The verdict the review watch reads when the row is sent (``records_lane._finish``)."""
    # No cents: the take's progress records the job's spend, and the send must not overwrite it (review
    # item 6, 2026-12-09).
    v: dict[str, Any] = {"verdict": plan["verdict"], "stage": "send", "items": plan["items"]}
    if plan["verdict"] != "delivered":
        return {**v, "reason": plan["reason"]}
    files = [
        {"name": c["name"], "file_id": c["file_id"], "size": c["size"], "sha256": c["sha256"]} for c in plan["cuts"]
    ]
    proof = {"readback": "confirmed", "review": REVIEW, "review_cents": 0, "review_model": ""}
    return {**v, "proof": {**proof, **({"files": files} if files else {"nothing_to_file": True})}}


def apply(lane: Any, job_id: str, plan: dict[str, Any]) -> None:
    """The attachments spooled, the one row, ROOT's approve when the firm no longer reviews, the record."""
    from records_contract import batches as batches_mod, review_row as rr

    # FIRST, before anything is spooled or recorded (review item 5, 2026-12-09): the job's queue copy is set
    # aside, so a Machine stopped anywhere below never leaves the daemon's own route a queued job it would
    # act on (a false lane_unproven page, or a claim that never records the delivery). The job's own
    # envelope stays in its job dir, and the same confirm finishes the rest.
    queued = lane.queue / f"{job_id}.json"
    if queued.is_file():
        smd_stop.set_aside(lane, queued, job_id, "being sent by the firm's workspace")
    files = [_file(lane, job_id, c) for c in plan["cuts"]]

    def build() -> dict[str, Any]:
        return rr.hold_row(
            message_id=plan["message_ref"],
            to=plan["to"],
            text=plan["text"],
            html=plan["html"],
            batches=batches_mod.batches(files) if files else [],
            matter_id=str((plan["matter"] or {}).get("id") or ""),
            session_id=f"records:{job_id}",
            reason=str(plan["reason"] or "")[: rr.REASON_CHARS],
            now=lane.clock(),
        )

    row = deliver.row(lane, job_id, build, False)
    decision = None if lane._review_by_smd() else deliver.decide(lane, job_id, row)
    v = verdict_of(plan)
    # Recorded on an earlier pass of this confirm when the lane's review watch already has it.
    if not lane._daemon_state(job_id).get("review_watch"):
        lane._write_state(job_id, reported={"verdict": v})
        fields = {k: v[k] for k in ("verdict", "stage", "items")}
        if deliver.report(lane, job_id, {**fields, **({"reason": v["reason"]} if "reason" in v else {})}, row,
                          decision) != "review":  # fmt: skip
            raise Transient("the broker did not take the reply's record now; the same confirm finishes it")


__all__ = ["REVIEW", "apply", "verdict_of"]
