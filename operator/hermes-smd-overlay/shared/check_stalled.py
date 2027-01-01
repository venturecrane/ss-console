"""A pre-tool check that did not finish: how long it may wait, and how it is told apart.

The trust plugin's pre-tool hook decides every tool call. Hermes gives a hook 30
seconds; past that it refuses the call and every other call for the next 60 seconds
(``hermes_cli/plugins_dispatch.py``). So the hook must answer well inside that, and
an answer it could not reach is not a rule that said no: nothing was decided, nothing
ran, and the same call may be made again.

Two endings are a stall:

* the hook gave up waiting on the broker (:data:`WAIT_SECONDS`) and refused the call
  itself, recorded under :data:`CODE`;
* Hermes gave up on a hook. That reaches us only as the text of the refusal, so it is
  matched on the start of Hermes' own sentence (:func:`hermes_gave_up`).
"""

from __future__ import annotations

import functools
import json
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any

from shared.trust_decision import TrustDecision

#: How long one pre-tool check may wait on the broker, all its round trips together.
#: A healthy broker answers in milliseconds. The check's other bounded waits are the
#: two sqlite reads (5 s each) and one agreed-act claim (15 s per socket step, left
#: alone because a claim that timed out may have been taken). 5 s keeps an ordinary
#: check well under Hermes' 30 s; all of those running out on one call can still reach it.
WAIT_SECONDS = 5.0
#: A row still has to be handed to the broker after the wait is spent; its answer is
#: not waited for beyond this.
_LEAST_SECONDS = 0.1

#: The code a stalled check is recorded under, as the prefix of the decision's reason
#: (the shape ``shared.heartbeat`` reads every gate's code from).
CODE = "CHECK_STALLED"

#: What the Operator Agent is told, in the words the other refusals use.
MESSAGE = (
    "Refused: the check on this call could not be completed in time, so the call was "
    "not run and nothing was changed. No rule refused it. Make the same call again."
)

#: Hermes' block when a pre-tool hook timed out or was skipped after a timeout: one
#: form names the plugin, one does not. A hook that RAISED also starts "pre_tool_call
#: plugin callback", followed by its name, so the words are matched in place.
_HERMES_GAVE_UP = re.compile(r"pre_tool_call plugin (?:callback|'[^']*') timed out\b")

#: Seconds this check may still wait; None outside a pre-tool check.
_left: ContextVar[list[float] | None] = ContextVar("smd_pre_tool_wait_left", default=None)


def bounded(hook: Callable[..., Any]) -> Callable[..., Any]:
    """``hook`` with :data:`WAIT_SECONDS` to spend on the broker per call."""

    @functools.wraps(hook)
    def run(**kwargs: Any) -> Any:
        token = _left.set([WAIT_SECONDS])
        try:
            return hook(**kwargs)
        finally:
            _left.reset(token)

    return run


@contextmanager
def waiting(own_limit: float) -> Iterator[float]:
    """The seconds the wait inside may take: ``own_limit``, or what is left of the
    check's shared wait when that is less. The time taken is charged to the check."""
    left = _left.get()
    if left is None:
        yield own_limit
        return
    started = time.monotonic()
    try:
        yield min(own_limit, max(left[0], _LEAST_SECONDS))
    finally:
        left[0] -= time.monotonic() - started


def gave_up_waiting(exc: BaseException | None) -> bool:
    """Whether ``exc`` is, or was raised from, a wait that ran out. ``BlockingIOError``
    is a unix socket whose queue of callers is full: the broker is behind, not gone."""
    while exc is not None:
        if isinstance(exc, TimeoutError | BlockingIOError):
            return True
        exc = exc.__cause__
    return False


def stalled(result: object, decision: TrustDecision | None) -> bool:
    """Whether a blocked call was blocked because its check never finished.

    ``decision`` is what the trust hook recorded for the call. A rule's refusal
    recorded there stays a refusal, even if Hermes had stopped waiting for it. So
    does another plugin's: Hermes delivers the first block of several, so the text
    delivered must itself be a stall's, whatever the trust hook recorded."""
    if decision is not None and not decision.allowed:
        if not decision.reason.startswith(f"{CODE}:"):
            return False
        if _delivered(result) == MESSAGE:
            return True
    return hermes_gave_up(result)


def hermes_gave_up(result: object) -> bool:
    """Whether a blocked call's ``result`` is Hermes saying a hook did not answer."""
    return _HERMES_GAVE_UP.match(_delivered(result)) is not None


def _delivered(result: object) -> str:
    """The refusal's own words, out of the ``{"error": ...}`` Hermes wraps them in."""
    if not isinstance(result, str):
        return ""
    try:
        body = json.loads(result)
    except ValueError:
        return result
    text = body.get("error") if isinstance(body, dict) else body
    return text if isinstance(text, str) else ""


__all__ = [
    "CODE",
    "MESSAGE",
    "WAIT_SECONDS",
    "bounded",
    "gave_up_waiting",
    "hermes_gave_up",
    "stalled",
    "waiting",
]
