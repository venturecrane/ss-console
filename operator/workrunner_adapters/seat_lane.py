"""Which of a command's calls to the seat wait for one of the workspace's two reads at once (jobs/seat_slots.py, which
holds the rule), and which go straight through.

A read op's calls wait. Every other op's go through: a filing, a reply, a take, and whatever each reads to prove itself.
A command whose whole work is to file or reply (``files_or_replies``) never waits at all, its reads included. One the
lead runs under a limit of its own ends its wait before that limit does (``waits_at_most``).
"""

from __future__ import annotations

import contextlib
import fcntl
import functools
import hashlib
import json
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any, ParamSpec, TypeVar

P = ParamSpec("P")
R = TypeVar("R")

#: How long a lead's command waits for a slot, all its calls together. Its shell stops a command at ten minutes, and a
#: whole-case listing has taken 214 s: the wait and the longest read both fit, and a wait that does not end says so.
LEAD_WAIT_S = 240.0


def _slots() -> Any:
    from jobs import seat_slots  # the jobs runner: on the path of every seat call, never at load

    return seat_slots


def lane(reads: bool) -> Any:
    return _slots().lane(_slots().READ if reads else _slots().WRITE)


def slot_for(slug: str, mark: str | None) -> Any:
    return _slots().slot_for(slug, mark)


def waited() -> float:
    return float(_slots().waited())


def files_or_replies(main: Callable[P, R]) -> Callable[P, R]:
    """A command that files, replies or ends a row: nothing it asks the seat waits behind reads."""

    @functools.wraps(main)
    def run(*args: P.args, **kw: P.kwargs) -> R:
        with lane(reads=False):
            return main(*args, **kw)

    return run


def waits_at_most(seconds: float) -> Any:
    """Inside, the calls to the seat wait at most ``seconds`` for their slots, all together."""
    return _slots().patience(seconds)


@contextlib.contextmanager
def alone(home: Path, what: list[str]) -> Iterator[bool]:
    """Whether this is the only run of this very command for the row. One its caller gave up on may still be waiting or
    reading (a shell that moves a slow command to the background): asked again it is told so, never run beside it."""
    key = hashlib.sha256(json.dumps([str(home), *what]).encode()).hexdigest()[:16]
    try:
        at = _slots().folder("commands")
        at.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd = os.open(at / f"{key}.lock", os.O_RDWR | os.O_CREAT | os.O_CLOEXEC, 0o600)
    except OSError:  # no lock can be made: the command runs, as it always did
        yield True
        return
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            mine = True
        except BlockingIOError:
            mine = False
        yield mine
    finally:
        os.close(fd)


__all__ = ["LEAD_WAIT_S", "alone", "files_or_replies", "lane", "slot_for", "waited", "waits_at_most"]
