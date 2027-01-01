"""One task child, run so that a Machine stop drains it instead of killing it.

Every kind of work that spawns a runner (chronology, demand, drafting, litigation,
negotiation) runs it through :func:`run_child`. Three things it holds:

* **Its own session.** ``start_new_session=True``: the child leads its own
  process group, so the Machine's stop signal (tini ``-g`` signals the
  entrypoint's process group) never reaches it. Before this, the child shared
  the daemon's group and died the instant the Machine stopped, mid-stage.
* **A drain, not a kill.** When the daemon's stop flag rises, the child's task
  dir gets ``.stop-request`` (``stop_request.py``); a chronology or drafting
  child checkpoints at its next safe point and exits 76. A child still running
  :func:`drain_seconds` after the request is terminated (SIGTERM to its group,
  then SIGKILL after :data:`TERM_GRACE_SECONDS`); its stages' own state files
  make the next boot resume it (``resume.cut_short_by_stop`` keeps it claimed).
* **A heartbeat while it runs.** The kind's ``_beat`` thread rewrites the kind of work
  heartbeat every ``heartbeat_seconds`` (30 s), so a chronology that runs for
  hours never reads as a stale kind of work to the boot smoke or the fleet busy gate.

The drain deadline is one budget for the whole Machine stop: the entrypoint's
supervisor waits 240 s for the daemon, which leaves 220 s for children plus the
terminate grace plus the daemon's own wind-down.
"""

from __future__ import annotations

import logging
import os
import signal
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Callable

from . import release_drain, seat_layout, smd_stop, stop_request

logger = logging.getLogger("tasks.daemon")

DRAIN_ENV = "SMD_DRAIN_SECONDS"
RUNNER_BIN = seat_layout.TASKS_BIN
CHILD_UID_NAME = "tasks"


def as_account(uid: str) -> list[str]:
    """What a root process puts before a command to run it as ``uid``, for good."""
    return ["setpriv", f"--reuid={uid}", f"--regid={uid}", "--init-groups", "--no-new-privs"]


def as_the_child(verb: str) -> list[str]:
    """The runner's ``verb``, run as the task account and never as root."""
    return [*as_account(CHILD_UID_NAME), "nice", "-n", "10", RUNNER_BIN, verb]


def live(pidfile: Path) -> bool:
    """True while the pid a kind's child pid file names is a live process (a
    pid owned by another uid counts); no file, or a pid gone, is False."""
    try:
        pid = int(pidfile.read_text().strip())
    except (OSError, ValueError):
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


DEFAULT_DRAIN_SECONDS = 220.0
TERM_GRACE_SECONDS = 10.0
#: Past the terminate grace, the time a kind of work gets to record what its child left.
JOIN_SLACK_SECONDS = 5.0
#: How often the wait wakes to look at the stop flag.
POLL_SECONDS = 1.0


def drain_seconds() -> float:
    try:
        return max(0.0, float(os.environ.get(DRAIN_ENV) or DEFAULT_DRAIN_SECONDS))
    except ValueError:
        return DEFAULT_DRAIN_SECONDS


def request_stop(task_dir: Path, chown: Callable[[Path], None] | None = None) -> None:
    """Drop the checkpoint request into a running task's dir (root writes it,
    the child reads it: 0644 in the child's own 0700 dir)."""
    p = task_dir / stop_request.NAME
    try:
        p.write_text(f"{time.time():.0f}\n", encoding="utf-8")
        os.chmod(p, 0o644)
    except OSError as exc:  # the deadline still terminates it; resume covers it
        logger.error("could not write %s: %s", p, exc)


def _terminate(proc: subprocess.Popen[str], grace: float) -> None:
    for sig in (signal.SIGTERM, signal.SIGKILL):
        try:
            os.killpg(proc.pid, sig)
        except (ProcessLookupError, PermissionError):
            return
        try:
            proc.wait(timeout=grace)
            return
        except subprocess.TimeoutExpired:
            continue


def run_child(
    work_kind: Any,
    task_id: str,
    argv: list[str],
    *,
    cwd: Path,
    env: dict[str, str],
    log: Any,
    pidfile: Path,
    preexec: Callable[[], None] | None,
) -> tuple[int, str]:
    """Run one task child to its end (or the drain's) and return (returncode, stdout).

    SMD's task stop (``smd_stop.py``) is watched here too, apart from the
    Machine's: a task whose dir carries it is never started (a seat restart
    before the kind of work recorded the stop must not run it again), and a child
    still running ``smd_stop.grace_seconds()`` after it appeared is
    terminated. Either way the kind's ``resume.cut_short_by_stop`` records it."""
    kind = work_kind.WORK_KIND
    if smd_stop.read(cwd) is not None:
        logger.warning("%s task %s: stopped by SMD; not started", kind, task_id)
        return stop_request.STOP_EXIT, ""
    proc = subprocess.Popen(  # noqa: S603 - argv is the kind's configured runner command plus the task dir, no shell; env filtered
        argv,
        cwd=str(cwd),
        env=env,
        stdout=subprocess.PIPE,
        stderr=log,
        text=True,
        preexec_fn=preexec,
        start_new_session=True,
    )
    pidfile.write_text(str(proc.pid))
    beat_stop = threading.Event()
    beat = threading.Thread(target=work_kind._beat, args=(task_id, beat_stop), name=f"{kind}-heartbeat", daemon=True)
    beat.start()
    requested_at: float | None = None
    # A release's pause request, kept apart from the Machine stop's: it starts
    # no terminate timer, and a Machine stop after it times from its own moment.
    drain_asked = False
    smd_at: float | None = None
    out = ""
    try:
        while True:
            try:
                out, _ = proc.communicate(timeout=POLL_SECONDS)
                break
            except subprocess.TimeoutExpired:
                pass
            work_kind.poll_requests()
            smd_stop.take_unclaimed(work_kind, running=task_id)
            if smd_at is None and smd_stop.read(cwd) is not None:
                smd_at = time.monotonic()
                logger.warning("%s task %s: stopped by SMD; the child stops at its next model call", kind, task_id)
            if smd_at is not None and time.monotonic() - smd_at >= smd_stop.grace_seconds():
                logger.error(
                    "%s task %s still running %.0fs after SMD's stop; terminating it",
                    kind,
                    task_id,
                    time.monotonic() - smd_at,
                )
                _terminate(proc, TERM_GRACE_SECONDS)
                continue
            drain_asked = watch_release(work_kind, task_id, cwd, drain_asked, machine=requested_at is not None)
            if not work_kind.stopping():
                continue
            now = time.monotonic()
            if requested_at is None:
                requested_at = now
                logger.warning("%s task %s: Machine stopping; asked it to checkpoint", kind, task_id)
                request_stop(cwd)
            elif now - requested_at >= work_kind.drain_seconds:
                logger.error(
                    "%s task %s still running %.0fs after the stop request; terminating it (resume covers it)",
                    kind,
                    task_id,
                    now - requested_at,
                )
                _terminate(proc, TERM_GRACE_SECONDS)
    finally:
        beat_stop.set()
        beat.join(timeout=5)
        pidfile.unlink(missing_ok=True)
    return int(proc.returncode if proc.returncode is not None else -signal.SIGKILL), out or ""


def watch_release(work_kind: Any, task_id: str, cwd: Path, asked: bool, *, machine: bool) -> bool:
    """One look at the release's pause request (``release_drain.py``); returns
    whether it now stands. Asked once while it stands; withdrawn when it goes
    before the child took it, unless the Machine's stop has asked too."""
    fp = release_drain.wanted(work_kind)
    if fp is not None:
        if not asked:
            release_drain.note(work_kind, task_id, fp)
            logger.warning(
                "%s task %s: a release is waiting; asked it to pause at its next checkpoint",
                work_kind.WORK_KIND,
                task_id,
            )
            request_stop(cwd)
        return True
    if not asked:
        return False
    # Forgotten either way: a stop the child takes now is the Machine's, never a pause.
    release_drain.forget(work_kind, task_id)
    if not machine:
        try:
            (cwd / stop_request.NAME).unlink(missing_ok=True)
        except OSError as exc:  # never let it orphan the running child
            logger.warning(
                "%s task %s: the pause request could not be withdrawn: %s", work_kind.WORK_KIND, task_id, exc
            )
        else:
            logger.warning(
                "%s task %s: the release no longer waits; the pause request is withdrawn", work_kind.WORK_KIND, task_id
            )
    return False


def join_work_kinds(threads: list[threading.Thread], *, since: float | None, budget: float) -> list[str]:
    """Wait for every kind thread to wind down, measured from the stop itself
    (``since``, a monotonic stamp), so the whole Machine stop fits the
    supervisor's window however long the chronology's own drain took. Returns
    the names of kinds of work still running at the deadline (logged; the process then
    exits and the next boot resumes their claimed tasks)."""
    end = (since if since is not None else time.monotonic()) + budget + TERM_GRACE_SECONDS + JOIN_SLACK_SECONDS
    for t in threads:
        t.join(timeout=max(0.0, end - time.monotonic()))
    late = [t.name for t in threads if t.is_alive()]
    if late:
        logger.error("kinds of work still running at the drain deadline: %s", ", ".join(late))
    return late


__all__ = [
    "DEFAULT_DRAIN_SECONDS",
    "DRAIN_ENV",
    "TERM_GRACE_SECONDS",
    "as_account",
    "drain_seconds",
    "join_work_kinds",
    "request_stop",
    "run_child",
    "watch_release",
]
