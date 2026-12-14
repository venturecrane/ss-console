"""How a failed call to the seat is told apart and named (seat_calls.py): whether a second read could
succeed, and the code it ends with, which carries its cause and never a client's words.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

# The one rule for a command the workspace sends under a local wait (the Machine stops it first) is the jobs
# runner's ``seat_bound``. It is imported inside each function, never when this module loads: no module of
# this package imports ``jobs`` at load, because the walled worker loads this package with the operator tree
# alone on its path (tests/test_walled_subscription.py; tests/test_seat_command_bound.py holds the rule). The
# functions run only on a seat call, where the jobs runner is on the path (bin/ops-workrunner-run).


def _rule() -> Any:
    from jobs import seat_bound  # the jobs runner: on the path of every seat call, never at load

    return seat_bound


def seat_command(argv: list[str], wait_s: float) -> str:
    """One root command line for ``fly ssh console -C``, bounded on the Machine (``seat_bound``)."""
    return str(_rule().seat_command(argv, wait_s))


def probe_env(wait_s: float) -> dict[str, str]:
    """What a caller of seat-probe.sh adds to the probe's environment (``seat_bound``)."""
    return {str(k): str(v) for k, v in _rule().probe_env(wait_s).items()}


def raise_if_timed_out(done: subprocess.CompletedProcess[Any], wait_s: float) -> None:
    """A command the Machine stopped or killed at its bound raises ``TimeoutExpired`` (``seat_bound``)."""
    _rule().raise_if_timed_out(done, wait_s)


#: A seat command's progress line, the only words of its stderr the workspace logs: ``progress``, a phase, then
#: counts and seconds (``name=number``). Nothing else can match, so no name, title or word of a document is
#: ever logged (runners/jobs/jobs/negotiation/plan_budget.py ``Pace.line`` prints them).
PROGRESS_LINE = re.compile(r"\Aprogress [a-z_]{1,24}( [a-z_]{1,24}=[0-9]{1,10}(\.[0-9])?)*\Z")
#: The most progress lines kept from one command: its last ones.
PROGRESS_TAIL = 16


def progress_lines(stderr: bytes | str | None) -> list[str]:
    """The last ``PROGRESS_TAIL`` lines of ``stderr`` that are exactly progress lines (``PROGRESS_LINE``)."""
    if not stderr:
        return []
    text = stderr.decode("utf-8", "replace") if isinstance(stderr, bytes) else str(stderr)
    return [ln.strip() for ln in text.splitlines() if PROGRESS_LINE.match(ln.strip())][-PROGRESS_TAIL:]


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


def reached_nothing(exc: BaseException) -> bool:
    """A call that never reached the seat: no answer came back at all (``SeatUnreachable``; the jobs runner's
    ssh seat finding no payload, ``SeatError``) or the connection was refused or dropped (``ConnectionError``),
    as while a release restarts the Machine. Never a timeout (the command may be running there), a refusal or
    bad data."""
    return transient(exc) and not isinstance(exc, subprocess.TimeoutExpired | TimeoutError)


#: The codes ``error_code`` gives a call ``reached_nothing`` names, and only those: what a sitting reads as the
#: seat out of reach (sitting_end ``read_ending``, sitting ``not_written``), never as the seat or the data saying
#: no, and never a timeout, which may have run there.
UNREACHABLE = frozenset(
    {"seat_unreachable", "seat_error", "connection_error", "broken_pipe_error"}
    | {f"connection_{how}_error" for how in ("refused", "reset", "aborted")}
)


def unreachable(code: object) -> bool:
    """Whether an op's error code says the call never reached the seat (``UNREACHABLE``, its cause dropped)."""
    return str(code or "").split(":", 1)[0] in UNREACHABLE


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
