"""A records reply, sent once: the one send both records routes share (2026-12-09).

Lifted out of ``records_lane.RecordsLane`` (``_spooled``, ``_row``, ``_decide`` and the report half of
``_report_verdict``) when the firm's workspace route got its seat writer (``jobs.records.send_apply``),
so the seat's own route and the workspace's write the SAME way and there is no second copy:

* each file is spooled into the broker ONCE, its handle saved in the job's daemon state (``spooled``)
  before anything that names it, so a crash re-enters and spools nothing twice;
* the one SMD review row (``records_contract.review_row``) is built once and saved (``row``) before it is
  written; a row this job wrote is never written again, whatever its status now (the gateway's sweeper may
  have moved it on, and ROOT's approve names its id and digest);
* ROOT's approve decision, only when the caller says the firm no longer asks for SMD's read;
* the broker's record (``review``, or the verdict's state) and the daemon's review watch.

The gateway's review sweeper sends the row once it is approved, in the request's own thread, to the
person who asked and nobody else: no one copied on the request is copied, on any part, with or without
files (``asker_only``, ``workspace_broker/records_reply``; review item 3, 2026-12-09). The broker takes
the job's reply-once mark at the first POST (``records_reply``): one email per job, ever.
"""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any, Callable

from ..broker_client import BrokerError
from ..proof import holds as proof_holds, watch as proof_watch

logger = logging.getLogger("jobs.records")

#: The daemon state keys this module keeps.
SPOOLED, ROW = "spooled", "row"
#: The whole-request codes (``records_contract.replies.WHOLE``): the reply tells the asker why nothing was
#: looked for, so a job held with one ends ``failed`` with it once that reply has gone, and pages nobody.
FIRM_TOLD = ("no_matter", "not_open", "one_matter", "not_told")


def spooled(lane: Any, job_id: str, key: str, path: Path, sha256: str, proof: bool) -> str:
    """One file's broker handle, spooled ONCE (the handle is saved before it is used)."""
    handles = dict(lane._daemon_state(job_id).get(SPOOLED) or {})
    if key not in handles:
        handles[key] = "" if proof else lane.broker.put(path.read_bytes(), sha256)
        lane._write_state(job_id, **{SPOOLED: handles})
    return str(handles[key])


def review_dirs(lane: Any, job_id: str) -> tuple[Path, Path]:
    from records_contract import review_row as rr

    if proof_watch.in_proof_run(lane):
        jd = lane.job_dir(job_id)
        return jd / "proof-review", jd / "proof-decisions"
    return rr.review_dir(), rr.decisions_dir()


def row(lane: Any, job_id: str, build: Callable[[], dict[str, Any]], proof: bool) -> dict[str, Any]:
    """The one review row: built by ``build`` once and saved, rebuilt from the saved dict on re-entry,
    never a second id."""
    from records_contract import review_row as rr

    saved = lane._daemon_state(job_id).get(ROW)
    if not isinstance(saved, dict):
        saved = build()
        lane._write_state(job_id, **{ROW: saved})
    review, _ = review_dirs(lane, job_id)
    created = not review.is_dir()
    path = review / f"{saved['id']}.json"
    if path.exists() or path.is_symlink():
        # Written on an earlier pass. The gateway's sweeper may have moved it on since (sending, sent), and
        # ROOT's approve still names its id and digest: rewriting it as `review` would send the records a
        # second time. A row this job wrote is never written again.
        return saved
    path = rr.write_row(saved, review)
    if not proof:
        uid, gid = lane.gateway_ids()
        if created:
            lane.chown(str(review), uid, gid)
        lane.chown(str(path), uid, gid)
    return saved


def decide(lane: Any, job_id: str, r: dict[str, Any]) -> str:
    """ROOT's approve of exactly this row (its id and digest), written once."""
    from records_contract import review_row as rr

    _, decisions = review_dirs(lane, job_id)
    try:
        rr.decision_file(decisions, r["id"], r["digest"], "approve")
    except FileExistsError:
        pass
    return "approve"


def report(lane: Any, job_id: str, fields: dict[str, Any], r: dict[str, Any], decision: str | None) -> str:
    """The broker's record of the row (``review``), then the daemon's review watch, then a hold's page.
    ``fields`` are the verdict's (``verdict``, ``stage``, ``items``, a reason when not delivered, and on the
    seat's own route ``cents``; the workspace route sends none, its take's progress records the spend);
    "deferred" when the broker could not take it (re-entered next tick)."""
    fields = {**fields, "delivery": {"review_id": r["id"], "digest": r["digest"],
                                     **({"decision": decision} if decision else {})}}  # fmt: skip
    try:
        lane.broker.record(job_id, None, fields)
    except BrokerError as exc:
        logger.error("could not record review for %s: %s (re-entered next tick)", job_id, exc)
        return "deferred"
    lane._write_state(job_id, state="review", review_watch={"id": r["id"], "since": lane.clock(), "alerted": False})
    if fields.get("verdict") == "held":
        code = proof_holds.classify(lane.LANE, fields.get("reason"))[1]
        if code is not None:
            proof_watch.alert(lane, job_id, code, fields["reason"])
    return "review"


def firm_told(v: dict[str, Any]) -> str:
    """The whole-request code a held verdict carries, when its reply told the firm why ("" otherwise)."""
    code = str(v.get("reason") or "").split(":", 1)[0].strip()
    return code if v.get("verdict") == "held" and code in FIRM_TOLD else ""


__all__ = ["FIRM_TOLD", "ROW", "SPOOLED", "decide", "firm_told", "report", "review_dirs", "row", "spooled"]
