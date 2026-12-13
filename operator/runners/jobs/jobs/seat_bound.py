"""The one rule for a command sent to a Machine over ``fly ssh console -C`` under a local wait: the Machine
stops the command itself, ``MARGIN_S`` before the caller stops waiting.

WHY: a local wait (``subprocess.run(timeout=...)``, a shell's ``with_timeout``) kills only the local fly
client; the command it started goes on running on the Machine. A negotiation plan read that ran past the
work runner's 900 s wait three times could leave three plan processes on the seat at once (2026-12-13).
coreutils ``timeout`` (in /usr/bin on every Debian image we run) puts the command in its own process group
and signals the whole group, so a child the command started goes too.

STDLIB ONLY and importing nothing of this package, so the rule has this one home: Python tools outside the
jobs runner load this file by its path (bin/lib/seat_bound.py), and a shell runs it
(``python3 -I seat_bound.py prefix <wait>`` prints the ``timeout`` words).

    seat_command(argv, wait)     -> the command line for ``-C``, from an empty environment, bounded
    bounded(command, wait)       -> an already-built command line, bounded (no environment change)
    probe_env(wait)              -> ``{"SMD_SEAT_TIMEOUT": "--kill-after=K B"}`` for seat-probe.sh
    raise_if_timed_out(done, w)  -> a command the Machine stopped ends as a local timeout did
"""

from __future__ import annotations

import shlex
import subprocess
import sys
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


def timeout_words(wait_s: float) -> list[str]:
    """The ``timeout`` words for a caller that waits ``wait_s`` seconds: the command stopped and, if it has to
    be, killed by the time the wait ends, never after."""
    wait = int(wait_s)
    kill = min(KILL_AFTER_S, max(1, wait // 20))
    bound = wait - min(MARGIN_S, max(kill, wait // 10))
    if bound < 1:
        raise ValueError(f"a wait of {wait_s} s leaves the Machine no time to run the command")
    return ["timeout", f"--kill-after={kill}", str(bound)]


def seat_command(argv: list[str], wait_s: float) -> str:
    """One root command line for ``fly ssh console -C``: from an empty environment, as the hand-work
    runbooks run it, under the Machine's own bound."""
    return "env -i PATH=/usr/bin:/bin " + shlex.join([*timeout_words(wait_s), *argv])


def bounded(command: str, wait_s: float) -> str:
    """A command line already built for ``-C`` (``fly ssh console`` execs it without a shell), bounded."""
    return f"{shlex.join(timeout_words(wait_s))} {command}"


def probe_env(wait_s: float) -> dict[str, str]:
    """What a caller of seat-probe.sh adds to the probe's environment so the probe bounds its command."""
    return {PROBE_ENV: " ".join(timeout_words(wait_s)[1:])}


def raise_if_timed_out(done: subprocess.CompletedProcess[Any], wait_s: float) -> None:
    """A command the Machine stopped at its bound (124), or killed when it ignored the stop (137), raises
    ``TimeoutExpired``, exactly as the local wait did before (a read is asked again on it), never read as an
    answer or as an unreachable seat."""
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
