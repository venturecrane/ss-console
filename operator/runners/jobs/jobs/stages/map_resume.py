"""A resume of a held map never silently re-buys a job's entries (2026-12-05).

A map that held keeps every answer it paid for (``saved_answers``, the chunk
outputs), and a resume reuses them: the same request text reads the same
saved answer at $0. A code change that alters a request's text (a prompt, a
packet, the rows a write is sent) misses every saved answer behind it and pays
for them all again; on one real job such a change would have re-bought 24
requests. So when the map held before (its holds file is on disk), the stage:

* counts first, at $0 (``compose_facts.count_unpaid`` and the chunks already
  composed from the same bytes): the saved answers it will reuse and the new
  requests it will pay, and logs both before any request;
* holds before paying anything when that count is over the firm's lever
  ``resume_new_paid_max`` (default 5), as a limit hold that names the lever;
* else pays through a doorway that counts every paid call (a retry is a paid
  call), so a request the $0 count could not see (one behind an unsaved
  answer) still stops at the lever, never past it.

A map that did not hold before (a first run, or a resume after a failure) is
not touched: it has its entries to buy.
"""

from __future__ import annotations

import copy
import dataclasses
from pathlib import Path
from typing import Any

from ..limits import LimitHold
from ..medchron.visits import record as R

LEVER = "resume_new_paid_max"
DEFAULT_MAX = 5


def limit(sr: Any) -> int:
    got = sr.cfg.get("levers", LEVER)
    return DEFAULT_MAX if got is None else int(got)


def hold(new: int, most: int, reused: int, when: str) -> LimitHold:
    return LimitHold(
        LEVER,
        f"limit: {LEVER}: a resume of a held map {when} {new} new paid request(s), over the {most} this "
        f"lever allows ({reused} saved answer(s) reused); held before paying more. A change to a request's "
        f"text re-buys the answers behind it: read the change first, then raise the lever for this job",
    )


class Counted:
    """The doorway, paying at most `most` calls; every other attribute is the doorway's own."""

    def __init__(self, door: Any, most: int, reused: int, log: Any) -> None:
        self._door, self.most, self.reused, self.log, self.paid = door, most, reused, log, 0

    def __getattr__(self, name: str) -> Any:
        return getattr(self._door, name)

    def _take(self, n: int) -> None:
        if self.paid + n > self.most:
            raise hold(self.paid + n, self.most, self.reused, "reached")
        self.paid += n
        self.log(f"map resume: paying new request {self.paid} of at most {self.most}")

    def call(self, stage: str, **kw: Any) -> Any:
        self._take(1)
        return self._door.call(stage, **kw)

    def batch_call(self, stage: str, items: Any, *a: Any, **kw: Any) -> Any:
        self._take(len(items))
        return self._door.batch_call(stage, items, *a, **kw)


def _pending(d: Path, rows: list[dict[str, Any]]) -> int:
    """Rows of the old writer's path (windows, prose) not yet composed from the same bytes; a later part
    counts while it has no output (its text holds the entry so far)."""
    from . import compose as C

    n = 0
    for r in rows:
        i = int(r["i"])
        same = int(r["part"]) > 1 or C.recorded_sha(d, i) == C.sha(R.packet_text(d, r))
        n += not (C.produced(d, i) and same)
    return n


def _with(sr: Any, door: Any) -> Any:
    if dataclasses.is_dataclass(sr) and not isinstance(sr, type):
        return dataclasses.replace(sr, _doorway=door)
    out: Any = copy.copy(sr)  # a test's namespace, whose doorway is a plain attribute
    out.doorway = door
    return out


def guard(sr: Any, d: Path, rows: list[dict[str, Any]], facts: bool) -> Any:
    """`sr` for a resume of a held map: counted at $0 and logged, held over the lever, else paying through
    a counted doorway. `facts`: the unit's writer is the fact list (``compose_facts``)."""
    from . import compose_facts as CF

    most = limit(sr)
    visits = [r for r in rows if r["kind"] == R.VISIT]
    others = [r for r in rows if r["kind"] != R.VISIT] if facts else rows
    reused, new = CF.count_unpaid(sr, d, visits) if facts else (0, 0)
    old = _pending(d, others) + (_pending(d, CF.prose_rows(d, rows)) if facts else 0)
    reused += len(others) - _pending(d, others)
    new += old
    sr.log(f"map resume of a held map: {reused} saved answer(s) reused, {new} new request(s) to pay "
           f"(at most {most}, {LEVER})")  # fmt: skip
    if new > most:
        raise hold(new, most, reused, "would pay")
    return _with(sr, Counted(sr.doorway, most, reused, sr.log))
