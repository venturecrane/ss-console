"""How long a task's working copy stays on the seat.

A task's workdir holds the matter's source documents and the text extracted
from them -- a firm's client medical records, on our disk. The daemon has
always said "workdirs are wiped 72 h after a terminal state, never before",
and that is what it did: `wipe_expired` tested `state in TERMINAL`, and
TERMINAL is `{delivered, failed}`.

A task that STOPS AND WAITS is in neither. `held` and `refused` are not
terminal -- that is the point of them, a person is meant to clear them -- so
nothing ever deleted their workdirs. `finished_at` was already stamped for a
held task, so the expiry data was sitting right there; only the state test
excluded it.

Found live 2026-09-24 on the law firm's seat: four task dirs, 15 to 24 days
old, 1.77 GB, four separate full copies of the same matter because each
re-submit downloaded it again. They were deleted by hand. This module is so
that the next one deletes itself.

WHY A SEPARATE, LONGER WINDOW. A terminal task is finished: 72 hours is a
grace period for reading the evidence. A held task is UNFINISHED WORK, and the
question is a different one -- how long before we call it abandoned. Wiping a
hold at 72 h would destroy a Friday-evening hold before Monday. One working
week is the answer here: long enough that a person who means to act can, short
enough that a client's records are never sitting a month later. It is a
`SMD_TASKS_HELD_WIPE_HOURS` env away from being something else.

WHY THE QUEUE FILE GOES WITH IT. A hard-stopped seat records a task `held` and
leaves it QUEUED, on purpose, so it runs when the stop clears. Removing the
workdir and leaving the envelope in `queue/` would hand the daemon a task it
can claim and cannot run. Non-terminal wipes take both.

WHAT SURVIVES. The ledger row -- the record of what was asked for and what
happened. Only the working copy goes. A chronology hold's row moves to
``failed``, its reason saying it expired unattended (``close_wiped_hold``),
since a hold with no workdir can never resume and must not read as waiting;
SMD is paged once and the firm is sent nothing. A chronology ending that never
reached the ledger is tried once more and paged before its workdir goes
(``medchron/unrecorded.py``); nothing of it is kept outside the workdir. A resume
request for a wiped task already refuses cleanly and says so (`resume.py`):
the artifacts are gone and the honest answer is the one the ledger gives.
"""

from __future__ import annotations

import logging
import os
import shutil
import stat
import tempfile
import time
from datetime import datetime
from pathlib import Path
from typing import Any

logger = logging.getLogger("tasks.daemon")

HELD_WIPE_HOURS_ENV = "SMD_TASKS_HELD_WIPE_HOURS"
DEFAULT_HELD_WIPE_HOURS = 24 * 7

#: Stopped, waiting for a person. Not terminal, and until 2026-09-24 not wiped.
PARKED = frozenset({"held", "refused"})


def _window_hours(d: Any, state: str, terminal: frozenset[str]) -> float | None:
    if state in terminal:
        return float(d.wipe_hours)
    if state in PARKED:
        return float(getattr(d, "held_wipe_hours", DEFAULT_HELD_WIPE_HOURS))
    return None


#: The folders a kind of work sets refused envelopes aside in, inside its queue: an
#: envelope with no ledger row (``quarantine``) and one whose task had ended
#: (``smd_stop.ENDED_DIR``). Both hold a firm's request text.
SET_ASIDE_DIRS = ("quarantine", "ended")
#: The kind-hold markers set aside with them, under ``kind-holds/``.
HOLDS_SET_ASIDE = "kind-holds/ended"


def mark_set_aside(path: Any) -> None:
    """Stamp a just-set-aside file so its window starts now, not when the
    broker first wrote it (a rename keeps the old mtime)."""
    try:
        os.utime(path)
    except OSError as exc:
        logger.warning("could not stamp %s: %s", path, exc)


def prune_set_aside(d: Any) -> list[str]:
    """Delete set-aside envelopes and holds older than the terminal window
    (``d.wipe_hours``, the 72 h a finished task's workdir is kept). They carry a
    firm's request text and are never read again by any kind of work: gone means gone.
    Never raises; returns the names removed."""
    removed: list[str] = []
    cutoff = d.clock() - float(d.wipe_hours) * 3600
    folders = [(d.queue / name, "") for name in SET_ASIDE_DIRS]
    folders.append((d.run_dir / HOLDS_SET_ASIDE, f"{d.WORK_KIND}-"))
    for folder, prefix in folders:
        try:
            entries = list(folder.glob(f"{prefix}*.json")) if folder.is_dir() else []
            for p in entries:
                if p.stat().st_mtime < cutoff:
                    p.unlink(missing_ok=True)
                    removed.append(p.name)
        except OSError as exc:
            logger.warning("could not prune %s: %s", folder, exc)
    if removed:
        logger.info(
            "%s kind of work: pruned %d set-aside file(s) past %.0f h", d.WORK_KIND, len(removed), float(d.wipe_hours)
        )
    return removed


def wipe_expired(d: Any, terminal: frozenset[str]) -> list[str]:
    """Delete every task workdir past its window. Returns the ids wiped.

    `terminal` is passed in rather than imported so there is exactly one
    definition of it on the daemon side; a second copy here is how the two
    would drift into disagreeing about what "finished" means.
    """
    from . import workspace_write

    wiped: list[str] = []
    wipe_dead_workspace_reads(d)
    if not d.tasks.is_dir():
        return wiped
    now = d.clock()
    for path in list(d.tasks.iterdir()):
        st = d._daemon_state(path.name)
        workspace_write.drop_finished_plan(d, path.name, st)
        state, done = str(st.get("state") or ""), st.get("finished_at")
        hours = _window_hours(d, state, terminal)
        if not done or hours is None or now - float(done) < hours * 3600:
            continue
        past = now - float(done) - hours * 3600
        if (st.get("wake") or {}).get("pending") and not _wake_spent(d, path.name, st, past):
            continue
        last = getattr(d, "before_wipe", None)  # a kind's own last word (medchron: an unrecorded ending)
        if last is not None:
            try:
                last(path.name)
            except Exception:  # the wipe is the promise: a hook's failure never stops it
                logger.exception(
                    "%s kind of work: the before-wipe step for %s failed; wiping it anyway", d.WORK_KIND, path.name
                )
        if state not in terminal:
            # Worth a line: a task nobody cleared for a week is a fact about us,
            # not about the task, and the workdir going is the only trace left.
            logger.warning(
                "wiping %s: %s for %.1f days with nobody clearing it", path.name, state, (now - float(done)) / 86400
            )
            (d.queue / f"{path.name}.json").unlink(missing_ok=True)
        shutil.rmtree(path, ignore_errors=True)
        wiped.append(path.name)
        if state in PARKED:
            close_wiped_hold(d, path.name)
    close_dead_holds(d)
    _wipe_stale_staging(d)
    wipe_stale_plan_checkpoints(d)
    return wiped


#: A plan read's kept reads in its task's dir (negotiation ``plan_budget``, which takes these names from here so
#: retention imports no kind): the folder, its begun stamp, and how long it is kept, whatever the task's state.
PLAN_CHECKPOINT = "plan-checkpoint"
PLAN_CHECKPOINT_STARTED = "started"
PLAN_CHECKPOINT_MAX_AGE_S = 2 * 3600


def wipe_stale_plan_checkpoints(d: Any, now: float | None = None) -> list[str]:
    """Remove every task's plan checkpoint begun more than ``PLAN_CHECKPOINT_MAX_AGE_S`` ago, whatever the task's
    state: it holds document texts and contacts, and a task never ended or given back would otherwise keep them
    (review of #4645). Wall-clock seconds, as the stamp is written. Never raises; returns the task ids."""
    removed: list[str] = []
    tasks = getattr(d, "tasks", None)
    if tasks is None or not Path(tasks).is_dir():
        return removed
    now = time.time() if now is None else now
    for path in list(Path(tasks).iterdir()):
        ck = path / PLAN_CHECKPOINT
        if not ck.is_dir():
            continue
        try:
            began = float((ck / PLAN_CHECKPOINT_STARTED).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            try:
                began = ck.stat().st_mtime
            except OSError:
                continue
        if now - began > PLAN_CHECKPOINT_MAX_AGE_S:
            shutil.rmtree(ck, ignore_errors=True)
            removed.append(path.name)
    if removed:
        logger.info(
            "%s kind of work: removed %d plan checkpoint(s) past %d s",
            d.WORK_KIND,
            len(removed),
            PLAN_CHECKPOINT_MAX_AGE_S,
        )
    return removed


#: What the name of every folder a workspace call works in starts with (``workspace_scratch``), in the kind's run dir.
WORKSPACE_SCRATCH = "ws-"


def workspace_scratch(work_kind: Any, what: str) -> tempfile.TemporaryDirectory[str]:
    """The folder one workspace call puts a matter's documents in, gone when the call ends. A call that is killed
    removes nothing and the run dir is on the volume, so ``wipe_dead_workspace_reads`` removes what it left."""
    return tempfile.TemporaryDirectory(prefix=f"{WORKSPACE_SCRATCH}{what}-", dir=work_kind.run_dir)


def wipe_dead_workspace_reads(d: Any, now: float | None = None) -> list[str]:
    """Remove the folders killed workspace calls left, once older than ``PLAN_CHECKPOINT_MAX_AGE_S`` (no call runs
    that long). Wall-clock seconds, as the folder's own time is. Never raises; returns the names removed."""
    removed: list[str] = []
    now = time.time() if now is None else now
    for path in Path(d.run_dir).glob(f"{WORKSPACE_SCRATCH}*"):
        try:
            if not path.is_dir() or now - path.stat().st_mtime <= PLAN_CHECKPOINT_MAX_AGE_S:
                continue
        except OSError:
            continue
        shutil.rmtree(path, ignore_errors=True)
        removed.append(path.name)
    if removed:
        logger.info("%s kind of work: removed %d folder(s) killed workspace calls left", d.WORK_KIND, len(removed))
    return removed


#: Where a redo's staged copy of a delivered task's work waits for its seed
#: (``medchron/redo_seed.SEED_DIR``; named here so retention imports no kind of work).
REDO_STAGING_DIR = "redo-seed"


def _wipe_stale_staging(d: Any) -> None:
    """A staged redo copy is seeded on its task's first tick, then removed; one
    still here past the terminal window was left by an exit nothing else
    caught, and holds the firm's records: removed like any workdir."""
    root = Path(getattr(d, "run_dir", "")) / REDO_STAGING_DIR
    if not getattr(d, "run_dir", None) or not root.is_dir():
        return
    for path in list(root.iterdir()):
        try:
            age = d.clock() - path.stat().st_mtime
        except OSError:
            continue
        if age < float(d.wipe_hours) * 3600:
            continue
        for p in path.rglob("*"):
            if p.is_file():
                os.chmod(p, stat.S_IRUSR | stat.S_IWUSR)
        shutil.rmtree(path, ignore_errors=True)
        logger.warning("wiped a redo's staged copy %s left %.1f hours", path.name, age / 3600)


#: How long past its window a workdir whose DELIVER wake is still pending is
#: kept (a gateway restarting, a short seat pause), so that wake can still go.
#: Hours, not days: the workdir holds a firm's records and paid page text, and
#: the wipe schedule is the promise; past the grace SMD is paged and the
#: workdir is wiped as before (2026-11-17, the lifecycle matrix and its review).
WAKE_WIPE_GRACE_HOURS = 6.0


def _wake_spent(d: Any, task_id: str, st: dict[str, Any], past: float) -> bool:
    """For a task whose wake is still pending at its wipe time: False (keep it,
    said once) inside the grace; past it, page SMD once and True (wipe it)."""
    wake = st.get("wake") or {}
    why = str(wake.get("outcome") or "the gateway has not taken it") if d.wake_secret else "the seat has no wake secret"
    if past < WAKE_WIPE_GRACE_HOURS * 3600:
        if not st.get("wipe_kept_at"):
            logger.warning("keeping %s past its wipe window for up to %.0f h: its wake is still pending (%s)",
                           task_id, WAKE_WIPE_GRACE_HOURS, why)  # fmt: skip
            d._write_state(task_id, wipe_kept_at=d.clock())
        return False
    from .proof import watch

    logger.error("wiping %s with its wake still pending (%s): the firm was not told", task_id, why)
    watch.alert(d, task_id, "wake_lost", f"the task's message never went ({why}); its workdir was wiped on schedule",
                unit=f"wiped:{task_id}")  # fmt: skip
    return True


#: The kinds of work whose ledger row a wiped hold closes. The chronology's ledger
#: allows ``held -> failed`` and sends the firm nothing for a failed task (it
#: hears only of a delivered one); other kinds' ledgers and notes differ.
CLOSES_WIPED_HOLDS = frozenset({"medchron"})
#: The reason a closed dead hold carries, followed by the hold's own reason.
WIPED_HOLD_REASON = "expired: held past the retention window with nobody clearing it; workdir wiped"
#: How often the kind of work looks for holds wiped before their rows could close.
DEAD_HOLD_SWEEP_SECONDS = 3600


def close_wiped_hold(d: Any, task_id: str, row: dict[str, Any] | None = None) -> bool:
    """Close the ledger row of a hold whose workdir is gone, and page SMD once.

    A wiped hold can never resume (``resume.py`` refuses it), yet its row
    stayed ``held`` for good: a chronology hold on a client seat sat held for
    three weeks until SMD closed it by hand. Only a row the broker still has
    ``held`` moves. The record goes straight to the broker, so no DELIVER turn
    wakes and the firm hears nothing. The page uses the code the hold paged
    under (``proof/holds.classify``), keyed to this close. Returns whether the
    row closed; never raises, the wipe has happened either way."""
    if d.WORK_KIND not in CLOSES_WIPED_HOLDS:
        return False
    from .proof import holds, watch

    if watch.in_proof_run(d):
        return False
    try:
        row = row if row is not None else d.broker.status(task_id)
        if not row or row.get("state") != "held":
            return False
        was = str(row.get("reason") or "no reason recorded")
        from . import run_record

        run = run_record.fields_for(d, "stop", code="expired")
        d.broker.record(task_id, "failed", {"reason": f"{WIPED_HOLD_REASON} (held: {was})"[:500], **run})
    except Exception as exc:  # noqa: BLE001 - a broker error must not stop the wipe loop
        logger.warning("could not close the wiped hold %s: %s", task_id, exc)
        return False
    code = holds.classify(d.WORK_KIND, was)[1] or "gate_held"
    watch.alert(d, task_id, code, f"{WIPED_HOLD_REASON}; row closed failed; nothing was sent", unit=f"wiped:{task_id}")
    return True


def _iso_epoch(value: Any) -> float | None:
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


def close_dead_holds(d: Any) -> list[str]:
    """Close every ``held`` row whose workdir and queue entry are already gone
    and whose hold is older than the parked window: holds wiped before
    ``close_wiped_hold`` existed, or whose close the broker missed. Runs at
    most once an hour per kind of work. Returns the ids closed; never raises."""
    if d.WORK_KIND not in CLOSES_WIPED_HOLDS:
        return []
    now = d.clock()
    if now - float(getattr(d, "_dead_holds_swept_at", 0.0)) < DEAD_HOLD_SWEEP_SECONDS:
        return []
    d._dead_holds_swept_at = now
    from .proof import watch

    try:
        rows = watch._client(d)._request({"action": "medchron_task_list"}).get("jobs") or []
    except Exception as exc:  # noqa: BLE001 - a broker error must not stop the tick
        logger.warning("could not list chronology tasks for dead holds: %s", exc)
        return []
    cutoff = now - float(getattr(d, "held_wipe_hours", DEFAULT_HELD_WIPE_HOURS)) * 3600
    closed: list[str] = []
    for row in rows:
        task_id = str(row.get("id") or "")
        held_at = _iso_epoch(row.get("updated_at"))
        if not task_id or row.get("state") != "held" or held_at is None or held_at >= cutoff:
            continue
        if (d.tasks / task_id).exists() or (d.queue / f"{task_id}.json").exists():
            continue
        if close_wiped_hold(d, task_id, row):
            closed.append(task_id)
    return closed
