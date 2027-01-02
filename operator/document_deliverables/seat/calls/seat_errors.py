"""How a failed call to the seat is told apart and named, for both of its doors (``seat/door.py`` and seat_calls.py):
whether a second read could succeed, and the code it ends with, which carries its cause and never a client's words.
"""

from __future__ import annotations

import re
import subprocess
import time
from dataclasses import dataclass
from collections.abc import Callable
from pathlib import Path
from typing import Any

from records_contract import progress_lines as progress_vocab

# The one rule for a command the workspace sends under a local wait (the Machine stops it first) is ``seat/wire``'s
# ``seat_bound``. It is imported inside each function, never when this module loads: no module of this folder or of
# ``support/`` imports ``tasks``, or ``seat/wire``, which does, at load: the walled worker loads them with the operator tree
# alone on its path (tests/test_walled_subscription.py; tests/test_seat_command_bound.py holds the rule). The
# functions run only on a seat call, where the task runner is on the path (bin/ops-coordinator-run).


def _rule() -> Any:
    from document_deliverables.seat.wire import seat_bound  # it takes the task runner, so never at load

    return seat_bound


def seat_command(argv: list[str], wait_s: float, mark: str | None = None) -> str:
    """One root command line for ``fly ssh console -C``, bounded on the Machine, and with ``mark`` (a client
    workspace's call) under the release guard (``seat_bound``)."""
    return str(_rule().seat_command(argv, wait_s, mark))


def probe_env(wait_s: float, mark: str | None = None) -> dict[str, str]:
    """What a caller of seat-probe.sh adds to the probe's environment (``seat_bound``)."""
    return {str(k): str(v) for k, v in _rule().probe_env(wait_s, mark).items()}


def run_call(argv: list[str], wait_s: float, **kw: Any) -> subprocess.CompletedProcess[Any]:
    """One bounded seat call, a call the release drain refused waited out and run again, itself only
    (``seat_bound.run_call``)."""
    return _rule().run_call(argv, wait_s, **kw)  # type: ignore[no-any-return]


def set_call_deadline(monotonic_deadline: float) -> None:
    """A task driver's deadline, which a refused seat call never waits past (``seat_bound.set_call_deadline``)."""
    _rule().set_call_deadline(monotonic_deadline)


def call_seconds_left() -> float | None:
    """How long until the task's own deadline for its seat calls (``set_call_deadline``); None when it set none."""
    until = _rule().call_deadline()
    return None if until is None else until - time.time()


def extend_call_deadline(seconds: float) -> None:
    """That deadline moved on by time the task did not work; nothing where none was set."""
    if (left := call_seconds_left()) is not None:
        set_call_deadline(time.monotonic() + left + seconds)


def case_turns() -> Any:
    """The whole-case listings' turns (``seat/wire/case_turn.py``)."""
    from document_deliverables.seat.wire import case_turn  # as ``_rule``: never at load

    return case_turn


def workspace_mark() -> str:
    """The mark a client workspace's seat calls carry (``seat_bound.WORKSPACE_MARK``)."""
    return str(_rule().WORKSPACE_MARK)


def progress_lines(stderr: bytes | str | None) -> list[str]:
    """The last lines of ``stderr`` that are exactly progress lines of the listed phases and fields
    (records_contract/progress_lines.py, the vocabulary the seat prints them in): the only words of a seat
    command's stderr the workspace logs, so no name, title or word of a document ever is."""
    return progress_vocab.kept(stderr)


def log_progress(log: Callable[[str], None], stderr: bytes | str | None) -> None:
    """A seat command's progress lines (``progress_lines``) logged, on an answer and on a timeout alike
    (seat_calls ``_root``): a slow read shows where its time went."""
    for line in progress_lines(stderr):
        log(f"seat progress: {line}")


def logged_run(log: Callable[[str], None]) -> Callable[..., subprocess.CompletedProcess[Any]]:
    """``subprocess.run`` that logs each try's progress lines (``log_progress``), on an answer, a bound stop
    and a local wait alike: passed as ``run_call``'s ``run`` so every retried try is seen (#4645)."""

    def run(*args: Any, **kw: Any) -> subprocess.CompletedProcess[Any]:
        try:
            done = subprocess.run(*args, **kw)  # noqa: S603 - argv is fly and a fixed, quoted command line
        except subprocess.TimeoutExpired as exc:
            log_progress(log, exc.stderr)
            raise
        log_progress(log, done.stderr)
        return done

    return run


#: The mark a seat command prints before its one JSON answer (tasks.handed_seat and the scripts seat_calls runs).
SENTINEL = "@@SEAT@@"


class SeatUnreachable(RuntimeError):
    """A read whose answer never came back (no sentinel in the output): the connection, not the seat."""


#: What a seat command that crashed prints on its stderr: the seat's own failure, never the connection.
CRASHED = b"Traceback (most recent call last)"


#: The exits a command gives on the seat when it cannot be run there (POSIX: found but not executable, not found;
#: ``env`` and ``timeout`` give the same).
NOT_RUNNABLE = (126, 127)


def unanswered_call(done: subprocess.CompletedProcess[bytes], mark: bytes) -> bool:
    """A seat command whose answer never came back: not ``done`` cleanly, no ``mark`` it prints on every answer,
    and no crash on its stderr (:data:`CRASHED`). The ssh connection failing, as while a release restarts the
    Machine (2026-12-22: a quiet close read as ``record_not_placed``, then ``no_payload``, and resumed a lead
    twice): the seat out of reach, asked again later, never the seat saying no. An exit of :data:`NOT_RUNNABLE`
    is the seat's own: the command was found missing or not runnable there, which waiting never clears."""
    ran_there = done.returncode in NOT_RUNNABLE or CRASHED in (done.stderr or b"")
    return done.returncode != 0 and mark not in done.stdout and not ran_there


#: The module of ``SeatError``, which is known by name here: loading it takes the task runner.
SEAT_ERROR_AT = "document_deliverables.seat.wire.seat"


#: A read whose connection failed is asked this many times, this far apart, whatever else is so.
READ_TRIES, READ_PAUSE_S = 3, 10.0
RESTART_PAUSES, RESTART_S = (10.0, 20.0, 30.0, 60.0, 60.0, 60.0, 60.0), 330.0


def transient(exc: BaseException) -> bool:
    """A failure of the connection, which a second read can clear: the task runner's ssh seat finding no
    payload (``seat/wire/seat.py`` ``SeatError``, matched by name: that module needs the tasks venv), an ssh or https
    timeout, a dropped connection, or a read whose answer never came back. Not a ValueError, KeyError or
    a refusal: those are the data or the seat saying no, and say it again."""
    if isinstance(exc, SeatUnreachable | subprocess.TimeoutExpired | ConnectionError | TimeoutError):
        return True
    return _seat_error(exc)


def _seat_error(exc: BaseException) -> bool:
    return any(c.__name__ == "SeatError" and c.__module__ == SEAT_ERROR_AT for c in type(exc).__mro__)


def reached_nothing(exc: BaseException) -> bool:
    """A call that never reached the seat: no answer came back at all (``SeatUnreachable``; the task runner's
    ssh seat finding no payload, ``SeatError``) or the connection was refused or dropped (``ConnectionError``),
    as while a release restarts the Machine. Never a timeout (the command may be running there), a refusal or
    bad data."""
    return transient(exc) and not isinstance(exc, subprocess.TimeoutExpired | TimeoutError)


@dataclass
class Restart:
    """One call's wait while a release restarts the seat, out of reach for a minute or two. It opens when a try
    reached nothing, at that try's start; a timeout joins one already open (a read in flight when the seat went
    down). A turn a whole-case listing stood in line for is no part of it. :data:`RESTART_PAUSES`, and no try begun
    past :data:`RESTART_S` after it opened."""

    since: float | None = None
    taken: int = 0

    def pause(self, exc: BaseException, tried_at: float, queued: float, floor: float | None) -> float | None:
        """The seconds before the next try, or ``floor`` when this failure is no restart's or the wait is spent."""
        if self.since is not None:
            self.since += queued
        elif reached_nothing(exc):
            self.since = tried_at + queued
        if self.since is None or not transient(exc) or self.taken == len(RESTART_PAUSES):
            return floor
        longer = RESTART_PAUSES[self.taken]
        if time.monotonic() + longer - self.since >= RESTART_S:
            return floor
        self.taken += 1
        return longer


#: The codes ``error_code`` gives a call ``reached_nothing`` names, and only those: what a sitting reads as the
#: seat out of reach (sitting_end ``read_ending``, sitting ``not_written``), never as the seat or the data saying
#: no, and never a timeout, which may have run there.
UNREACHABLE = frozenset(
    {"seat_unreachable", "seat_error", "seat_draining", "connection_error", "broken_pipe_error"}
    | {f"connection_{how}_error" for how in ("refused", "reset", "aborted")}
)


def unreachable(code: object) -> bool:
    """Whether an op's error code says the call never reached the seat (``UNREACHABLE``, its cause dropped)."""
    return str(code or "").split(":", 1)[0] in UNREACHABLE


def unreached_delivery(end: str) -> str:
    """A sitting's ending: one whose delivery never reached the seat (``deliver_<code>`` with an ``unreachable``
    code, seat_take ``unanswered``) ends ``seat_unreachable:deliver``, which bin/ops-coordinator-take's RERUN runs
    again as the next attempt when nothing was filed (the same staged record, the writer's own dry run first,
    so what landed is found and nothing is written twice); every other ending as it is."""
    code = end.removeprefix("deliver_")
    return "seat_unreachable:deliver" if code != end and unreachable(code) else end


#: What a seat call (seat_calls ``RealSeat.__call__``) catches and answers as ``{"ok": False, "error":
#: error_code(exc)}``: the call failed on its way, never the seat saying no.
CAUGHT: tuple[type[BaseException], ...] = (OSError, ValueError, RuntimeError, subprocess.SubprocessError)
#: A seat command whose output held no answer (seat_calls ``_payload``): nothing came back.
NO_PAYLOAD = "no_payload"


def type_code(kind: type[BaseException]) -> str:
    """An exception type's name as a code, as :func:`error_code` writes it: ``TimeoutExpired`` -> ``timeout_expired``."""
    return re.sub(r"(?<!^)(?=[A-Z])", "_", kind.__name__).lower()


def transport_codes() -> frozenset[str]:
    """Every code a seat call gives when the call itself failed on its way (:data:`CAUGHT`, by :func:`type_code`,
    each loaded subclass included), a broker not up, or no answer back: never the seat or the data saying no. Read
    when a code is said, so the type that was raised is loaded."""
    seen: set[type[BaseException]] = set()
    todo = list(CAUGHT)
    while todo:
        kind = todo.pop()
        if kind not in seen:
            seen.add(kind)
            todo += kind.__subclasses__()
    return frozenset({type_code(k) for k in seen} | UNREACHABLE | {BROKER_NOT_UP, NO_PAYLOAD})


def error_code(exc: BaseException) -> str:
    """The failure as a code with its cause: the exception's type and, for the seat's own failures whose
    words this code or the task runner wrote (SeatError, SeatUnreachable), the message's leading words up
    to its first colon. What follows that colon (a probe's stderr, a path) is never kept, and no other
    message is: a timeout's or an OS error's text carries the command line or a path, which may name a
    client's file."""
    kind = type_code(type(exc))
    if not (_seat_error(exc) or isinstance(exc, SeatUnreachable)):
        return kind
    head = str(exc).split(":", 1)[0].lower()
    cause = re.sub(r"[^a-z0-9]+", "_", head).strip("_")[:60]
    return f"{kind}:{cause}" if cause else kind


#: Why a file put (seat_calls ``_placed``) raised: it never reached the seat, before any command that uses the file
#: ran. Its code, :data:`NOTHING_PLACED`, is out of reach (``unreachable``) and nothing was sent (seat_doorway
#: ``NOTHING_SENT``): the filing is made again, never read as one that may be on the matter. A seat that dropped
#: AFTER the connector ran ends with another cause and stays unproven.
PUT_UNANSWERED = "nothing placed"
NOTHING_PLACED = error_code(SeatUnreachable(PUT_UNANSWERED))
#: A seat command's answer that its broker took nothing: nothing listened on its socket (tasks.handed_seat, as in
#: the minute after a restart when ssh answers before the broker does). Out of reach, asked again later
#: (seat_handover ``_handover``; stock_keeper ``NOT_NOW``).
BROKER_NOT_UP = "broker_unreachable"


def shown_name(row: dict[str, Any]) -> str:
    """A pulled row's file name with its extension, as the matter shows it."""
    name = Path(str(row.get("name") or row["id"])).name
    ext = str(row.get("ext") or "").lstrip(".")
    return f"{name}.{ext}" if ext and not name.lower().endswith("." + ext.lower()) else name


def why_not_read(row: dict[str, Any]) -> str:
    """A failed pull row's reason, as a code (tasks/matter/pull.py records the status and the error)."""
    error, status = str(row.get("error") or ""), row.get("http_status")
    if "No space left" in error or "Errno 28" in error:
        return "no_space"
    if "File too large" in error:  # over what one program may write (ops-machine/run)
        return "too_large"
    if status == 403 or "HTTP 403" in error:
        return "refused"
    if status == 404 or "HTTP 404" in error:
        return "not_held"
    if "size mismatch" in error:
        return "changed_while_read"
    if "no url" in error:
        return "not_served"
    return "not_downloaded"
