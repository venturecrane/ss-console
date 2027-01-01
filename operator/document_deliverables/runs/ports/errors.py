"""Exceptions that cross between the runner, its ports and a plug-in.

The three signals that end a step attempt derive from BaseException on purpose:
a plug-in's ``except Exception`` must not swallow them, because each one means
the runner, not the step, decides what happens next.
"""

from __future__ import annotations


class CostLimitReached(BaseException):
    """A paid call could not be reserved under the task's cap or the allowance."""


class StopRequested(BaseException):
    """A person asked for the task to stop; the step must not go on."""


class WorkDeferred(BaseException):
    """A work run did no work for a reason outside its task (every account at its usage limit, or no
    time left to start one). The runner puts the task back in the queue at the same step; not an attempt."""


class LeaseLost(BaseException):
    """The task's lease epoch moved under this writer; nothing it writes may land."""


class NotSupported(Exception):
    """The receiver cannot do this (a receiver with no lookup, for one)."""


class ReceiverError(Exception):
    """The receiver raised while performing; whether it applied is not known yet."""


class LibraryUnavailable(Exception):
    """The library could not be looked at. Never confused with "it holds nothing"."""
