"""Resume requests: a marker the broker drops, resolved by the root daemon.

WHY THE WORK IS SPLIT THIS WAY (ss#2903). The broker cannot re-queue a job
itself. `jobs/` is root:jobs 0710 and the broker runs as workspace-broker
(uid 10001, groups workspace-connectors and audit-readers), so it can neither
read a job's envelope nor tell a wiped job dir from a present one -- it would
get EACCES, which is a third state indistinguishable from both "gone" and
"fine". It writes `queue/.resume-<id>.json`, a directory it owns, and the
daemon -- root, the only process that traverses `jobs/`, and the only writer of
`daemon.json` -- resolves it. Same division as the sticky-stop release: an
external condition the daemon polls, never a flag pushed into its state.

The marker leads with a dot because `Daemon._queued()` skips dotfiles, so it
can never be claimed as an envelope and run as a job named `.resume-...`.
"""

from __future__ import annotations

import contextlib
import json
import logging
import signal
import time
from typing import Any

from . import run_record, smd_stop, stop_request, verdict as verdict_mod
from .broker_client import BrokerError
from .proof import review as _review

#: The job-dir markers ``proof/review.gate`` reads: review.py's own constants,
#: so the daemon that writes them and the child that reads them cannot drift.
RELEASE_MARKER: str = _review.RELEASE_MARKER
REDO_MARKER: str = _review.REDO_MARKER
#: The drafting lane's pre-filing hold release (``drafting/review_first.py``
#: reads it from here: a core module imports no lane).
HELD_RELEASE_MARKER = "release-held.json"

logger = logging.getLogger("jobs.daemon")

MARKER_PREFIX = ".resume-"
#: The signals a Machine stop delivers. A child that died of one of these while
#: the daemon was stopping was cut short by the stop, not by its own defect.
STOP_SIGNALS = frozenset({-signal.SIGTERM, -signal.SIGINT})
#: A child that found ``.stop-request`` at a checkpoint and exited there
#: (``stop_request.py``): stopped by the Machine, never by its own defect.
CHECKPOINT_EXIT = stop_request.STOP_EXIT
#: How long a lane waits for the daemon's own stop flag after its child died of
#: a stop signal: the same signal reaches the daemon's main thread, which sets
#: the flag between bytecodes, so this is a race window and not a timeout.
STOP_FLAG_GRACE_SECONDS = 5.0
#: The outcomes that are a job's real ending. Recorded even during a stop:
#: the work happened, and a re-run would only repeat it.
FINISHED_OUTCOMES = verdict_mod.FINISHED_OUTCOMES


def take_requests(d: Any) -> list[str]:
    """Re-queue every job a marker asks for. Returns the ids actually re-queued.

    Three fields are cleared or carried on the way through, each closing a hole
    that is real rather than hypothetical:

    * `finished_at` is cleared BEFORE `wipe_expired` runs in the same tick.
      `tick` wipes before it claims and the marker leaves `daemon.json`
      otherwise untouched, so a job that crossed the 72 h window between the
      request and the claim would have its `data/` deleted and then silently
      restart from stage 1 at full price -- indistinguishable, from outside,
      from a successful resume.
    * `wake` is cleared. `_report` left one pending that describes the FAILURE,
      and `dispatch_wakes` runs before the claim; firing it against a job that
      is running again is the duplicate deliver turn the daemon holds to be
      worse than a lost one.
    * `attempts` is left alone and `resumes` counted separately, so the
      per-attempt number stays usable for a future "resumed six times" guard.

    A marker whose job dir or envelope is gone is refused and REMOVED, not left
    to be retried every tick: the artifacts a resume needs are gone, and the
    honest answer is the one the ledger already gives -- still failed. On a
    lane that keeps run records the refusal is recorded on the row
    (``resume_refused``), so the person who asked can see their step did not
    take and resubmit (2026-11-17: before, it left only a log line).

    On such a lane the marker's step (``run_record.marker_event``: a resume,
    redo, release, or the ``*_decide`` / ``redo_doc`` tool that names itself)
    is kept as ``run_pending`` and rides the attempt's ``running`` record.
    """
    if not d.queue.is_dir():
        return []
    resumed: list[str] = []
    for marker in sorted(d.queue.glob(f"{MARKER_PREFIX}*.json")):
        try:
            req = json.loads(marker.read_text(encoding="utf-8"))
            job_id = str(req.get("job_id") or "")
        except (OSError, ValueError) as exc:
            logger.error("unreadable resume marker %s: %s", marker.name, exc)
            marker.unlink(missing_ok=True)
            continue
        env = d.job_dir(job_id) / "envelope.json"
        if not job_id or not env.is_file():
            logger.error("resume %s refused: the job dir or its envelope is gone (wiped?)", job_id or marker.name)
            marker.unlink(missing_ok=True)
            if job_id and run_record.on(d):
                _record_refused(d, job_id, req)
            continue
        st = d._daemon_state(job_id)
        if st.get("state") == "delivered":
            # A marker written for a job that has since DELIVERED (a decide tool
            # run while the job ran on): resuming it would clear the delivery's
            # pending wake, so the firm would never hear, and re-queue an envelope
            # the claim then sets aside (the lifecycle matrix, 2026-11-17).
            logger.error("resume %s refused: the job is delivered", job_id)
            marker.unlink(missing_ok=True)
            if run_record.on(d):
                _record_refused(d, job_id, req)
            continue
        with flight_guard(d, job_id) as flying:
            if flying is not None:
                # The finisher is filing this job (drafting/finisher/flight.py): a run
                # now would file a second version and send a second reply. The
                # flight's own recovery finishes it; the resume is refused, removed.
                logger.error("resume %s refused: a finisher filing is in flight (%s)", job_id, flying.get("phase"))
                marker.unlink(missing_ok=True)
                if run_record.on(d):
                    _record_refused(d, job_id, req)
                continue
            _requeue(d, job_id, env, st, req, marker)
        resumed.append(job_id)
    return resumed


def flight_guard(d: Any, job_id: str) -> Any:
    """The lane's flight guard (a lane with no finisher has none): the re-queue
    here, and ``Daemon.claim_next``'s claim, run inside it, so no flight can be
    written between their check and their write."""
    guard = getattr(d, "flight_guard", None)
    return guard(job_id) if guard is not None else contextlib.nullcontext(None)


def _requeue(d: Any, job_id: str, env: Any, st: dict[str, Any], req: dict[str, Any], marker: Any) -> None:
    # SMD chose to run a job it once stopped: the old stop is spent. Its
    # state goes back to the ledger's own word for it, ``failed``, which a
    # resume revives; left at ``stopped_by_smd``, ``smd_stop.stale_envelope``
    # sets the re-queued envelope aside and the job never runs (A&P update
    # 01M7WYTT, 2026-11-21: resume accepted, envelope moved to ended).
    smd_stop.clear(d.job_dir(job_id))
    (d.queue / f"{job_id}.json").write_text(env.read_text(encoding="utf-8"), encoding="utf-8")
    unstopped = {"state": "failed"} if st.get("state") == smd_stop.STATE else {}
    d._write_state(
        job_id,
        **unstopped,
        finished_at=None,
        wake=None,
        resumes=int(st.get("resumes") or 0) + 1,
        resume_reason=str(req.get("reason") or "")[:500],
        resume_redo=[str(s) for s in (req.get("redo") or [])],
        # SMD's release of a review hold (proof/review.py): carried to the
        # attempt it is for, consumed there like ``resume_redo``.
        resume_release=bool(req.get("release_review")),
        # SMD's release of a ledger brief held before it filed
        # (drafting/review_first.py): files the held bytes, writes no notes.
        resume_release_held=bool(req.get("release_held")),
        resume_release_by=str(req.get("by") or "")[:120],
    )
    if run_record.on(d):
        d._write_state(job_id, run_pending=run_record.block(run_record.marker_event(req), by=_by(req)))
    marker.unlink(missing_ok=True)
    logger.info("resume %s: re-queued, redo=%s", job_id, req.get("redo") or [])


def _by(req: dict[str, Any]) -> str:
    """Who took the step a marker carries: every marker is written by SMD
    (root's ``medchron_job_resume``, a ``*_decide`` tool, ``redo_doc``) unless
    it names the firm or the runner itself."""
    by = req.get("by_class")
    return by if by in ("firm", "smd", "code") else "smd"


def _record_refused(d: Any, job_id: str, req: dict[str, Any]) -> None:
    """A same-state note on the row that the asked-for step could not run."""
    try:
        row = d.broker.status(job_id)
        state = str((row or {}).get("state") or "")
        if state:
            blk = run_record.block("resume_refused", by=_by(req), code=run_record.marker_event(req))
            d.broker.record(job_id, state, {"run": blk})
    except (BrokerError, ValueError) as exc:
        logger.warning("could not record the refused resume of %s: %s", job_id, exc)


def start_run(d: Any, job_id: str, base: list[str]) -> list[str]:
    """Mark the job running and return the runner argv for this attempt.

    One call because the two are the same decision: `resume_redo` is CONSUMED
    as the child is launched, so one request buys exactly one attempt and a job
    that fails again parks again -- which is what stops a deterministic defect
    re-running every tick the way a cap-refused hold once did.

    `--redo` rides along when the request named stages. Without it the driver
    skips every `done` stage, including the one the fix changed, because
    `is_done` is `status == "done"` and `input_sha` is recorded but never
    compared -- and the run would ship a document built by the old code,
    cheaply and with a green row.
    """
    st = d._daemon_state(job_id)
    redo = [str(x) for x in (st.get("resume_redo") or [])]
    # The request that cut the previous attempt is spent: a resumed child that
    # found it would stop at its first checkpoint, every boot.
    (d.job_dir(job_id) / stop_request.NAME).unlink(missing_ok=True)
    marker = d.job_dir(job_id) / RELEASE_MARKER
    if st.get("resume_release"):
        # The child reads this file, never argv: one marker every lane's runner
        # reads the same way (proof/review.release_requested), and a release
        # is for exactly this attempt.
        marker.write_text(json.dumps({"reason": st.get("resume_reason") or "released by SMD"}), encoding="utf-8")
        d._chown_child(marker)
        logger.info("resuming %s with its review hold RELEASED by SMD", job_id)
    else:
        marker.unlink(missing_ok=True)
    held = d.job_dir(job_id) / HELD_RELEASE_MARKER
    if st.get("resume_release_held"):
        held.write_text(
            json.dumps({"by": st.get("resume_release_by") or "SMD", "why": st.get("resume_reason") or ""}),
            encoding="utf-8",
        )
        d._chown_child(held)
        logger.info("resuming %s with its pre-filing hold RELEASED by SMD", job_id)
    else:
        held.unlink(missing_ok=True)
    redo_marker = d.job_dir(job_id) / REDO_MARKER
    if "review" in redo:
        redo_marker.write_text("{}", encoding="utf-8")
        d._chown_child(redo_marker)
    else:
        redo_marker.unlink(missing_ok=True)
    d._write_state(
        job_id,
        state="running",
        attempts=int(st.get("attempts", 0)) + 1,
        held_paused=False,
        resume_redo=[],
        resume_release=False,
        resume_release_held=False,
        # A job paused for a release runs again: no longer paused (release_drain.py).
        **({"paused_for_release": None} if st.get("paused_for_release") else {}),
    )
    # ``review`` travels as the marker above, never as argv: it is no DAG stage
    # (the driver refuses an unknown --redo name) and the demand and
    # negotiation runners take no --redo at all, so passing it would turn
    # SMD's "review it again" into an argparse failure (2026-10-13).
    redo = [s for s in redo if s != "review"]
    if not redo:
        return base
    logger.info("resuming %s with --redo %s", job_id, ",".join(redo))
    return [*base, "--redo", ",".join(redo)]


def cut_short_by_stop(d: Any, job_id: str, code: int, out: str) -> bool:
    """True when the Machine's stop ended this attempt, so the job must be
    left claimed for the next boot to resume rather than recorded failed.

    A deploy stops the Machine: the stop signal reaches the child and the
    daemon together, the child dies without a verdict, and recording that
    as ``failed`` turns a restart into a dead request that only a root
    resume can revive, while the requester holds a reply saying the work
    is underway (a demand queued seconds before a release restarted the
    seat, 2026-10-08). Left claimed and
    non-terminal, the job is picked up by ``_in_progress`` on the next boot
    and the driver's state file skips the stages that finished, which is
    the daemon's stated contract for a crash mid-job (daemon.py header).

    Only a stop counts here. A child killed by a signal with the daemon
    running (the cgroup's OOM SIGKILL, or a SIGTERM no stop explains) is not a
    stop: it returns False and goes to the lane's report. On the chronology
    lane that report retries it after a delay, a bounded number of times, as
    an infrastructure ending (``requeue.py``, stop audit row 20, 2026-10-24),
    and records it failed only after the last retry. A real ending
    (delivered, held, refused) is recorded even mid-stop: the work happened.

    A child that exited :data:`CHECKPOINT_EXIT` stopped at a checkpoint on the
    daemon's own request and wrote no verdict: kept claimed whatever the flag
    reads, because only a stop writes that request.

    SMD's job stop (``smd_stop.py``) is asked first and wins over all of this:
    a job SMD stopped is recorded ``stopped_by_smd`` and never resumed, Machine
    stop or not."""
    if smd_stop.finish(d, job_id, code, out):
        return True
    if code == CHECKPOINT_EXIT:
        logger.warning("%s job %s checkpointed on the stop request (exit %s); left claimed", d.LANE, job_id, code)
        return True
    if code in STOP_SIGNALS:
        waited = 0.0
        while not d.stopping() and waited < STOP_FLAG_GRACE_SECONDS:
            time.sleep(0.1)
            waited += 0.1
    if not d.stopping():
        return False
    outcomes = verdict_mod.read(d.job_dir(job_id), out)
    if any(isinstance(o, dict) and str(o.get("outcome")) in FINISHED_OUTCOMES for o in outcomes):
        return False
    logger.warning(
        "%s job %s cut short by the Machine's stop (exit %s); left claimed for the next boot",
        d.LANE,
        job_id,
        code,
    )
    return True
