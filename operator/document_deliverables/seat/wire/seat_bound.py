"""The one rule for a command sent to a Machine over ``fly ssh console -C`` under a local wait: the Machine
stops the command itself, ``MARGIN_S`` before the caller stops waiting.

WHY: a local wait (``subprocess.run(timeout=...)``, a shell's ``with_timeout``) kills only the local fly
client; the command it started goes on running on the Machine. A negotiation plan read that ran past the
workspace's 900 s wait three times could leave three plan processes on the seat at once (2026-12-13).
coreutils ``timeout`` (in /usr/bin on every Debian image we run) puts the command in its own process group
and signals the whole group, so a child the command started goes too.

STDLIB ONLY, and of this package only the generated seat layout, and only when it is there, so the rule has
this one home: Python tools outside the task runner load this file by its path (bin/lib/seat_bound.py), and a
shell runs it (``python3 -I seat_bound.py prefix <wait>`` prints the ``timeout`` words); loaded that way it
bounds commands and marks none.

    seat_command(argv, wait)     -> the command line for ``-C``, from an empty environment, bounded, naming the
                                    workspace as the writer of any Smokeball write it makes
    bounded(command, wait)       -> an already-built command line, bounded (no environment change)
    probe_env(wait)              -> ``{"SMD_SEAT_TIMEOUT": "--kill-after=K B"}`` for seat-probe.sh
    raise_if_timed_out(done, w)  -> a command the Machine stopped ends as a local timeout did; one the
                                    release drain refused raises ``SeatDraining``
    run_call(argv, wait, ...)    -> ``subprocess.run`` of one call, a call the drain refused waited out and
                                    run again, itself only, then ``raise_if_timed_out``

A CLIENT WORKSPACE'S CALLS ARE MARKED AND DRAINED (2026-12-14). Every release restarts the seat, and a workspace
call in flight at that moment was cut off: one scheduled slot failed three times that day (09:20, 10:21, 12:04
MST) and a revision task was mid-read at the 12:04 restart. The release cannot see the workspace (its tokens reach
seat apps only, ADR 0054), so the workspace's work shows itself on the seat. A call made with a ``mark``
(``seat_calls.RealSeat`` passes ``WORKSPACE_MARK``; a child it starts inherits it through ``CALL_ENV``) runs on
the seat under ``GUARD``, a ``/bin/sh`` whose own argument ``<CALL_TAG>:<mark>:<seconds>`` stays in the process
table for as long as the call runs. The release's busy probe (bin/lib/fleet/remote_busy_probe.py
``workspace_calls``) reads that as a call in flight, and the release waits for it, at most the call's own bound
(the seat's ``timeout`` ends it by then). The guard first reads the release's quiesce marker (the one the seat's
own kinds honour), and refuses the call before anything runs (``DRAINING_RC``, ``DRAINING``) only while that marker
also says ``"workspace": true``, which the release adds only once nothing but workspace calls stands between it
and its restart (bin/lib/fleet/busy.py): no new seat work starts between the release's idle verdict and its
restart, and a release waiting on the seat's own work never holds the workspace back. The refused call is waited
out and run again where it was made (``run_call``), never the task's step around it: a later call of a filing
step refused after its upload went through runs again alone, and the upload is never sent twice. The process is
in the table before it reads the marker, and the release writes the marker before its last probe, so of the two,
one always sees the other.
"""

from __future__ import annotations

import base64
import os
import re
import shlex
import socket
import subprocess
import sys
import time
from collections.abc import Callable
from typing import Any

#: The most the Machine stops the command before the caller gives up (a tenth of the wait, never less than the
#: kill grace), and the most it waits after its TERM before killing a command that has not stopped (a
#: twentieth of the wait, at least a second). A 900 s wait: stopped at 870 s, killed by 880 s.
MARGIN_S = 30
KILL_AFTER_S = 10
#: coreutils ``timeout``'s exit when it stopped the command (its TERM obeyed).
TIMED_OUT = 124
#: Its exit when the command ignored the TERM and was killed after ``--kill-after`` (128 + SIGKILL).
KILLED = 137
#: The variable seat-probe.sh reads: the words after ``timeout`` (it applies them, it never works them out).
PROBE_ENV = "SMD_SEAT_TIMEOUT"
#: The variable the seat's Smokeball client reads to name who makes a write (connectors/smokeball/
#: smokeball_connector/write_record.py ``ACTOR_ENV``): a root process that names nobody has every write
#: refused before anything is sent. A negotiation watch's offer was refused this way on 2026-12-15 and the firm
#: was told "not entered" (task 01M9VGD1, the first workspace delivery with an offer to enter).
ACTOR_ENV = "SMD_DIRECT_WRITE_ACTOR"


def actor() -> str:
    """Who every command sent here writes as: the firm's workspace, by this Machine's name, in the
    characters seat-probe.sh keeps for its own (``seat-probe:<who>@<host>``)."""
    raw = f"workspace:workrunner@{socket.gethostname().split('.')[0] or 'unknown'}"
    return re.sub(r"[^A-Za-z0-9@._:+-]", "", raw)[:120]


#: The environment variable that carries a workspace call's mark into a child process (one the caller starts,
#: such as the litigation kind's task runner), and the mark a client workspace's calls carry.
CALL_ENV = "SMD_SEAT_CALL_MARK"
WORKSPACE_MARK = "workspace"
MARK_RE = re.compile(r"^[a-z][a-z0-9-]{0,39}$")
#: The first word of the guard's own argument, which the release's busy probe looks for (remote_busy_probe.py).
CALL_TAG = "smd-workspace-call"
#: What the guard prints (on both streams: a caller may send the output to a file), and its exit, when the
#: release's drain refused the call before it ran.
DRAINING = "@@SMD-SEAT-DRAINING@@"
DRAINING_RC = 75
#: A refused call is asked again DRAIN_PAUSE_S apart for at most DRAIN_WAIT_S: longer than the release's own wait
#: for its workspace calls (its busy gate, at most 1800 s, bin/lib/fleet/rollout.py ``max_idle_wait``), its deploy
#: and its read-back of the seat, after which the marker is cleared.
DRAIN_PAUSE_S = 30.0
DRAIN_WAIT_S = 2700.0
#: The task's own deadline (seconds since the epoch: its wall less its delivery margin), set by the task's driver
#: (``set_call_deadline``) and inherited by a child it starts. A refused call never waits past it: the task ends
#: as an out-of-reach seat its claim runs again, never killed at its wall in the middle of a send.
CALL_DEADLINE_ENV = "SMD_SEAT_CALL_DEADLINE"
#: The variables seat-probe.sh reads for a marked call: the guard's argument and the guard itself (base64), which
#: it puts in front of ``timeout`` (it applies them, it never works them out).
PROBE_CALL_ENV = "SMD_SEAT_CALL"
PROBE_GUARD_ENV = "SMD_SEAT_GUARD_B64"


#: The seat's tasks run dir, from the generated seat layout (operator/contracts/seat-layout.yaml). None where this file was
#: loaded by its path (bin/lib/seat_bound.py), whether or not ``tasks`` could be found there: those tools only bound
#: commands and never mark a call, so they have no guard (``guard_words`` refuses there).
_TASKS_RUN: str | None = None
if __package__:
    from tasks import seat_layout as _layout

    _TASKS_RUN = _layout.TASKS_RUN


#: Where the guard reads the release's marker: the run dir's ``quiesce``, as the seat's kinds do. A seat on an
#: image before ADR 0103 R2 has no such file: there the guard refuses nothing (the release still waits for every
#: call in flight).
QUIESCE_MARKER = f"{_TASKS_RUN}/quiesce" if _TASKS_RUN else ""
#: The guard, POSIX sh on the seat, as root (``fly ssh``) or as the agent user (seat-probe.sh): the release's
#: marker (``QUIESCE_MARKER``) with an ``until`` still ahead
#: refuses the call; otherwise the call runs as this shell's child, so the shell, and its argument, last as long
#: as the call does. Never ``exec``: the argument is what the release sees.
GUARD = (
    f"m={QUIESCE_MARKER}; "
    'u=$(sed -n \'s/.*"until": *\\([0-9][0-9]*\\).*/\\1/p\' "$m" 2>/dev/null | head -n 1); '
    'if [ -n "$u" ] && [ "$u" -gt "$(date +%s)" ] && grep -q \'"workspace": true\' "$m" 2>/dev/null; '
    f"then echo {DRAINING}; echo {DRAINING} >&2; exit {DRAINING_RC}; fi; "
    '"$@"'
)


class SeatDraining(ConnectionRefusedError):
    """A release is about to restart the seat and refused the call before it ran: nothing of it happened there,
    so any call, a write too, is safe to ask again once the release is over."""


def call_mark(mark: str | None = None) -> str | None:
    """The call's mark: the one given, else a parent's (``CALL_ENV``), else None (an unmarked call). A mark
    that is not a short lowercase word is no mark: it is never put on a command line."""
    got = mark if mark is not None else os.environ.get(CALL_ENV)
    return got if got and MARK_RE.match(got) else None


def guard_words(mark: str, wait_s: float) -> list[str]:
    """The words before ``timeout`` for a marked call: the guard and its argument, which names the mark and the
    most the call can run on the seat (its bound and its kill grace), so the release never waits past it."""
    if not QUIESCE_MARKER:
        raise RuntimeError("the release guard needs the seat layout (the runner's package)")
    words = timeout_words(wait_s)
    most = int(words[2]) + int(words[1].split("=", 1)[1])
    return ["/bin/sh", "-c", GUARD, f"{CALL_TAG}:{mark}:{most}"]


def timeout_words(wait_s: float) -> list[str]:
    """The ``timeout`` words for a caller that waits ``wait_s`` seconds: the command stopped and, if it has to
    be, killed by the time the wait ends, never after."""
    wait = int(wait_s)
    kill = min(KILL_AFTER_S, max(1, wait // 20))
    bound = wait - min(MARGIN_S, max(kill, wait // 10))
    if bound < 1:
        raise ValueError(f"a wait of {wait_s} s leaves the Machine no time to run the command")
    return ["timeout", f"--kill-after={kill}", str(bound)]


def seat_command(argv: list[str], wait_s: float, mark: str | None = None) -> str:
    """One root command line for ``fly ssh console -C``: from an empty environment, as the hand-work
    runbooks run it, under the Machine's own bound; a marked call (``call_mark``) under the release guard;
    naming the workspace as the writer (``actor``) as those runbooks do, so a seat writer's Smokeball write is
    recorded and sent, never refused for want of a name."""
    got = call_mark(mark)
    guard = guard_words(got, wait_s) if got else []
    named = ["env", f"{ACTOR_ENV}={actor()}"]
    return "env -i PATH=/usr/bin:/bin " + shlex.join([*guard, *timeout_words(wait_s), *named, *argv])


def bounded(command: str, wait_s: float) -> str:
    """A command line already built for ``-C`` (``fly ssh console`` execs it without a shell), bounded."""
    return f"{shlex.join(timeout_words(wait_s))} {command}"


def probe_env(wait_s: float, mark: str | None = None) -> dict[str, str]:
    """What a caller of seat-probe.sh adds to the probe's environment so the probe bounds its command, and,
    for a marked call (``call_mark``), runs it under the release guard."""
    env = {PROBE_ENV: " ".join(timeout_words(wait_s)[1:])}
    got = call_mark(mark)
    if got:
        env[PROBE_CALL_ENV] = guard_words(got, wait_s)[3]
        env[PROBE_GUARD_ENV] = base64.b64encode(GUARD.encode()).decode()
    return env


def drained(done: subprocess.CompletedProcess[Any]) -> bool:
    """Whether the release guard refused the call before it ran: its exit and its line, both, on either stream
    (a call whose output goes to a file still has its errors in hand)."""
    if done.returncode != DRAINING_RC:
        return False
    for out in (done.stdout, done.stderr):
        if isinstance(out, bytes) and DRAINING.encode() in out:
            return True
        if isinstance(out, str) and DRAINING in out:
            return True
    return False


def run_call(
    argv: list[str],
    wait_s: float,
    *,
    run: Callable[..., subprocess.CompletedProcess[Any]] = subprocess.run,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    deadline: float | None = None,
    wall: Callable[[], float] | None = None,
    **kw: Any,
) -> subprocess.CompletedProcess[Any]:
    """One bounded call: ``run(argv, timeout=wait_s, check=False, **kw)``. While the release guard refuses it
    (``drained``: it did nothing on the seat), it is asked again, itself only, DRAIN_PAUSE_S apart, for at most
    DRAIN_WAIT_S, and never past the task's ``deadline`` (seconds since the epoch; else ``call_deadline()``,
    else none); past either it raises ``SeatDraining`` at once. A file it writes its output to is emptied before
    each new try. Then ``raise_if_timed_out``. Callers pass their own ``run``, ``sleep`` and ``clock``."""
    began = clock()
    until = deadline if deadline is not None else call_deadline()
    wall = wall or time.time
    while True:
        done = run(argv, timeout=wait_s, check=False, **kw)
        if not drained(done) or clock() - began + DRAIN_PAUSE_S > DRAIN_WAIT_S:
            break
        if until is not None and wall() + DRAIN_PAUSE_S > until:
            break  # the task's own time is up: it ends out of reach and runs again, never at its wall
        sleep(DRAIN_PAUSE_S)
        out: Any = kw.get("stdout")
        if out is not None and hasattr(out, "truncate") and hasattr(out, "seek"):
            out.seek(0)
            out.truncate()
    raise_if_timed_out(done, wait_s)
    return done


def call_deadline() -> float | None:
    """The task's deadline its driver set (``CALL_DEADLINE_ENV``), or None (no task: the drain wait alone)."""
    try:
        return float(os.environ[CALL_DEADLINE_ENV])
    except (KeyError, ValueError):
        return None


def set_call_deadline(monotonic_deadline: float) -> None:
    """For a task's driver: its deadline (a ``time.monotonic`` time) as every seat call it and its children
    make reads it. Once, at the start of the task."""
    os.environ[CALL_DEADLINE_ENV] = repr(time.time() + monotonic_deadline - time.monotonic())


def raise_if_timed_out(done: subprocess.CompletedProcess[Any], wait_s: float) -> None:
    """A command the Machine stopped at its bound (124), or killed when it ignored the stop (137), raises
    ``TimeoutExpired``, exactly as the local wait did before (a read is asked again on it), never read as an
    answer or as an unreachable seat. One the release guard refused before it ran raises ``SeatDraining``."""
    if drained(done):
        raise SeatDraining("a release is restarting the seat")
    if done.returncode in (TIMED_OUT, KILLED):
        raise subprocess.TimeoutExpired("bounded command", wait_s)


def main(argv: list[str]) -> int:
    """``prefix <wait>``: the ``timeout`` words for a shell caller that waits ``<wait>`` seconds."""
    if len(argv) != 2 or argv[0] != "prefix":
        print("usage: seat_bound.py prefix <wait seconds>", file=sys.stderr)
        return 2
    print(shlex.join(timeout_words(float(argv[1]))))
    return 0


__all__ = [
    "CALL_ENV",
    "CALL_TAG",
    "DRAINING",
    "DRAINING_RC",
    "GUARD",
    "WORKSPACE_MARK",
    "SeatDraining",
    "call_mark",
    "drained",
    "run_call",
    "call_deadline",
    "set_call_deadline",
    "CALL_DEADLINE_ENV",
    "DRAIN_PAUSE_S",
    "DRAIN_WAIT_S",
    "guard_words",
    "KILL_AFTER_S",
    "MARGIN_S",
    "PROBE_ENV",
    "TIMED_OUT",
    "bounded",
    "probe_env",
    "raise_if_timed_out",
    "seat_command",
    "timeout_words",
]


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
