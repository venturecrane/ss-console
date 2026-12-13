"""How a failed call to the seat is told apart and named (seat_calls.py): whether a second read could
succeed, and the code it ends with, which carries its cause and never a client's words.
"""

from __future__ import annotations

import re
import shlex
import subprocess
from pathlib import Path
from typing import Any


#: How long before the workspace gives up on a root command the seat kills it itself (``seat_command``), and
#: how long after its TERM a command that has not stopped is killed outright.
SEAT_MARGIN_S = 30
KILL_AFTER_S = 10
#: coreutils ``timeout``'s exit when it stopped the command (its TERM obeyed).
TIMED_OUT = 124


def seat_command(argv: list[str], local_timeout_s: int) -> str:
    """One root command line for ``fly ssh console -C``, from an empty environment, under the seat's own
    ``timeout``: the seat stops it ``SEAT_MARGIN_S`` before the workspace's ``local_timeout_s`` ends.

    WHY: a local timeout kills only the workspace's fly client, and the command it started goes on running on
    the seat. A negotiation plan read that ran past 900 s three times left up to three plan processes on the
    seat at once (2026-12-13). ``timeout`` runs the command in its own process group and signals the whole
    group, so a Python child it started goes too."""
    bound = int(local_timeout_s) - SEAT_MARGIN_S
    if bound <= KILL_AFTER_S:
        raise ValueError(f"a seat command needs more than {SEAT_MARGIN_S + KILL_AFTER_S} s, not {local_timeout_s}")
    return f"env -i PATH=/usr/bin:/bin timeout --kill-after={KILL_AFTER_S} {bound} " + shlex.join(argv)


def raise_if_timed_out(done: subprocess.CompletedProcess[Any], local_timeout_s: int) -> None:
    """A command the seat stopped at its bound ends as a local timeout did before (``TimeoutExpired``, which
    ``transient`` reads as a connection failure a second read can clear), never as an answer."""
    if done.returncode == TIMED_OUT:
        raise subprocess.TimeoutExpired("seat command", local_timeout_s)


class SeatUnreachable(RuntimeError):
    """A read whose answer never came back (no sentinel in the output): the connection, not the seat."""


def transient(exc: BaseException) -> bool:
    """A failure of the connection, which a second read can clear: the jobs runner's ssh seat finding no
    payload (``jobs.seat.SeatError``, matched by name: that module needs the jobs venv), an ssh or https
    timeout, a dropped connection, or a read whose answer never came back. Not a ValueError, KeyError or
    a refusal: those are the data or the seat saying no, and say it again."""
    if isinstance(exc, SeatUnreachable | subprocess.TimeoutExpired | ConnectionError | TimeoutError):
        return True
    return any(c.__name__ == "SeatError" and c.__module__ == "jobs.seat" for c in type(exc).__mro__)


def error_code(exc: BaseException) -> str:
    """The failure as a code with its cause: the exception's type and, for the seat's own failures whose
    words this code or the jobs runner wrote (SeatError, SeatUnreachable), the message's leading words up
    to its first colon. What follows that colon (a probe's stderr, a path) is never kept, and no other
    message is: a timeout's or an OS error's text carries the command line or a path, which may name a
    client's file."""
    kind = re.sub(r"(?<!^)(?=[A-Z])", "_", type(exc).__name__).lower()
    if type(exc).__name__ not in ("SeatError", "SeatUnreachable"):
        return kind
    head = str(exc).split(":", 1)[0].lower()
    cause = re.sub(r"[^a-z0-9]+", "_", head).strip("_")[:60]
    return f"{kind}:{cause}" if cause else kind


def shown_name(row: dict[str, Any]) -> str:
    """A pulled row's file name with its extension, as the matter shows it."""
    name = Path(str(row.get("name") or row["id"])).name
    ext = str(row.get("ext") or "").lstrip(".")
    return f"{name}.{ext}" if ext and not name.lower().endswith("." + ext.lower()) else name


def why_not_read(row: dict[str, Any]) -> str:
    """A failed pull row's reason, as a code (jobs/matter/pull.py records the status and the error)."""
    error, status = str(row.get("error") or ""), row.get("http_status")
    if "No space left" in error or "Errno 28" in error:
        return "no_space"
    if status == 403 or "HTTP 403" in error:
        return "refused"
    if status == 404 or "HTTP 404" in error:
        return "not_held"
    if "size mismatch" in error:
        return "changed_while_read"
    if "no url" in error:
        return "not_served"
    return "not_downloaded"
