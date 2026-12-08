"""The records reply's writes, shared by the records lane's report (``records_lane``) and the firm
workspace's send (``records/send_by_workspace``): one cut spooled once, the one review row, ROOT's
approve exactly where the review hold allows it, SMD's page for a held reply, the matter's bytes a
job fetched and cut (removed when it ends for good), and a send's scratch folder. One copy each, so
both routes hold alike.

Every function takes the lane (``records_lane.RecordsLane``, typed loosely so this module never
imports it back): its daemon state, broker, review dirs, gateway ids and clock.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from ..proof import holds as proof_holds, watch as proof_watch


def spooled(lane: Any, job_id: str, jd: Path, cut: dict[str, Any], proof: bool) -> dict[str, Any]:
    """One cut as a review-row file, spooled ONCE (the handle is saved). ``cut['path']``
    is relative to the job's ``data`` dir."""
    key = f"{cut['n']}-{cut['k']}"
    handles = dict(lane._daemon_state(job_id).get("spooled") or {})
    if key not in handles:
        if proof:
            handles[key] = ""
        else:
            blob = (jd / "data" / cut["path"]).read_bytes()
            handles[key] = lane.broker.put(blob, cut["sha256"])
        lane._write_state(job_id, spooled=handles)
    return {
        "file_id": cut["file_id"],
        "name": cut["name"],
        "sha256": cut["sha256"],
        "size": int(cut["size"]),
        "handle": handles[key],
        "pages": cut["pages"],
        "page_count": int(cut["page_count"]),
    }


def review_row(
    lane: Any, job_id: str, v: dict[str, Any], facts: dict[str, Any], files: list[dict[str, Any]], proof: bool
) -> dict[str, Any]:
    """The one review row: rebuilt from the saved dict on re-entry, never a second id."""
    from records_contract import batches as batches_mod, review_row as rr

    st = lane._daemon_state(job_id)
    row = st.get("row")
    if not isinstance(row, dict):
        env = lane._envelope(job_id)
        delivered = str(v.get("verdict")) == "delivered" or (
            str(v.get("verdict")) == "dry_run" and v.get("would_be") != "held"
        )
        row = rr.hold_row(
            message_id=str(env.get("message_ref") or ""),
            to=str(env.get("requester") or ""),
            text=str(facts.get("reply_text") or ""),
            html=str(facts.get("reply_html") or ""),
            batches=batches_mod.batches(files) if delivered or files else [],
            matter_id=lane._resolved_matter(job_id) or str(env.get("matter_id") or ""),
            session_id=f"records:{job_id}",
            reason="" if delivered else str(v.get("reason") or "")[: rr.REASON_CHARS],
            now=lane.clock(),
        )
        lane._write_state(job_id, row=row)
    review, _ = lane._review_dirs(job_id)
    created = not review.is_dir()
    path = review / f"{row['id']}.json"
    if path.exists() or path.is_symlink():
        # Written on an earlier pass of this report. The gateway's sweeper
        # may have moved it on since (sending, sent), and ROOT's approve
        # still names its id and digest: rewriting it as `review` would
        # send the records a second time. A row this job wrote is never
        # written again.
        return row
    path = rr.write_row(row, review)
    if not proof:
        uid, gid = lane.gateway_ids()
        if created:
            lane.chown(str(review), uid, gid)
        lane.chown(str(path), uid, gid)
    return row


def decide(lane: Any, job_id: str, row: dict[str, Any]) -> str | None:
    """ROOT's approve of exactly this row (its id and digest); a repeat finds it written."""
    from records_contract import review_row as rr

    _, decisions = lane._review_dirs(job_id)
    try:
        rr.decision_file(decisions, row["id"], row["digest"], "approve")
    except FileExistsError:
        pass
    return "approve"


def decision_for(lane: Any, job_id: str, verdict: str, row: dict[str, Any]) -> str | None:
    """The review hold, as the seat keeps it: ROOT approves a row only when its verdict is
    ``delivered`` (a held one, ``for_another_person`` among them, always waits for SMD) and
    the firm's ``matter_file_delivery`` no longer asks for SMD review (``review_first``)."""
    if verdict == "delivered" and not lane._review_by_smd():
        return lane._decide(job_id, row)
    return None


def held_alert(lane: Any, job_id: str, reason: str) -> None:
    """A held reply waits for SMD: SMD is paged under the hold's own code (``proof/holds.py``)."""
    code = proof_holds.classify(lane.LANE, reason)[1]
    if code is not None:
        proof_watch.alert(lane, job_id, code, reason)


#: What a job dir holds of the matter's own bytes: each file fetched and each cut made.
MATTER_BYTES = ("files", "cuts")
#: The endings no resume ever reopens, where those bytes go at once. A ``failed`` or
#: ``stopped_by_smd`` job may be resumed, and its run keeps every stage it finished, its cuts
#: among them (``resume.py``): those keep their bytes until ``retention.wipe_expired``.
FINISHED = frozenset({"delivered", "observed"})


#: The folder a records send's dry run fetches and cuts in, under the run dir
#: (``records/send_by_workspace.run``): removed when the run ends, even on SIGTERM or SIGHUP.
SEND_SCRATCH = ".records-send-"
#: How long a scratch folder may stand before it is a killed run's leftover (a run is minutes).
SEND_SCRATCH_SECONDS = 3600.0


def sweep_send_scratch(run_dir: Path, now: float) -> list[str]:
    """Remove each send scratch folder older than :data:`SEND_SCRATCH_SECONDS` (a run killed
    with SIGKILL leaves its fetched files and cuts there); the names removed. Called by every
    send and by this lane's tick."""
    import shutil

    gone = []
    for p in sorted(run_dir.glob(f"{SEND_SCRATCH}*")) if run_dir.is_dir() else []:
        try:
            old = p.is_dir() and not p.is_symlink() and now - p.stat().st_mtime > SEND_SCRATCH_SECONDS
        except OSError:
            continue
        if old:
            shutil.rmtree(p, ignore_errors=True)
            gone.append(p.name)
    return gone


def drop_matter_bytes(jd: Path) -> None:
    """The matter's bytes a job fetched and cut, removed (``data/files``, ``data/cuts``)."""
    import shutil

    for name in MATTER_BYTES:
        shutil.rmtree(jd / "data" / name, ignore_errors=True)


__all__ = [
    "FINISHED",
    "MATTER_BYTES",
    "SEND_SCRATCH",
    "SEND_SCRATCH_SECONDS",
    "decide",
    "decision_for",
    "drop_matter_bytes",
    "held_alert",
    "review_row",
    "spooled",
    "sweep_send_scratch",
]
