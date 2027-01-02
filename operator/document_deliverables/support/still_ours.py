"""Whether a handed request row is still the workspace's to work: one answer, asked before money is spent on it.

A row is read once when a step starts, and a step can run a long time: a person may take it over by hand, another
route may deliver it, or it may go back to SMD meanwhile. :class:`Gate` is that question asked again, and the
prepare purse (prepare_reads.Purse) cannot be built without one, so every paid call it gates (each batch and each
direct request, through the doorway's ``before_batch`` and ``before_request``) asks it first, including a paid
call added later. The finish asks the same row read (:func:`read`) before it files or sends anything.

Three answers, and what each does to the run:

* the row is no longer open or no longer the workspace's (another route delivered it, or it went back to SMD):
  :class:`RowClosed`, nothing more is paid and the run ends with the row's own ending (``already_delivered`` /
  ``handover_not_ours``, the codes ``handed_task.run_task`` ends a closed row with);
* a person holds it (:func:`held_by_person`, the test the agents make in document_deliverables/coordinator/thread.py): :class:`RowHeld`,
  nothing is paid on the firm's key and the run ends ``continue``, so it is offered again and carries on by itself
  once the hold is lifted. Hand work runs on the subscription, never on the firm's key;
* the seat cannot be read: prepare_reads.Unreachable, nothing is paid and the run ends ``continue`` (it waits).

A reply in the row's thread since its claim is NOT a reason to stop paying: code cannot judge whether that reply
delivered the work, so the run goes on, the reply is in the thread the agent reads, and the finish's own check
(handover_finish ``answered_since``) holds anything the agent could not have read.

The seat read is made at most once a minute per gate (``EVERY_S``); the person's hold, a look at files on this
machine, is checked on every call.
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

#: The seat's refusals of a row no longer the workspace's to work, and the ending each run ends with.
CLOSED = {"already_delivered": "already_delivered", "not_the_workspaces": "handover_not_ours"}
#: How often a gate reads the seat again, at most.
EVERY_S = 60.0
#: Where the workspace's slug is written on an ops workspace (bin/ops-supervisor ``SLUG``).
SLUG_FILE = Path("/etc/smd-ops-workspace")


class RowClosed(Exception):
    """The row was delivered another way or went back to SMD: nothing more is paid."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


class RowHeld(Exception):
    """A person holds the row: nothing is paid on the firm's key; the run waits for the hold to be lifted."""


def slug() -> str:
    """The workspace's slug, as bin/ops-supervisor reads it."""
    given = os.environ.get("OPS_WORKSPACE_SLUG", "")
    if given:
        return given
    try:
        return SLUG_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def held_by_person(ops_home: Path, row_id: str, workspace: str | None = None) -> bool:
    """An ops-handoff task names the row (``~/inbox/task-*.md`` other than the Supervisor's own ``task-monitor-*``)
    and has not ended, or a seat folder a person made exists (``~/work/<slug>/seat/<row>/``): the same
    test as document_deliverables/coordinator/thread.py. A hand task has ended once its session wrote its outcome to
    ``~/outbox/<the task's name>``
    (bin/ops-start): an ended task holds nothing, or the row waits on a person nobody is (2026-12-17). A hand task
    that cannot be read may name the row, so it is a hold."""
    if not row_id:
        return False
    for task in sorted((ops_home / "inbox").glob("task-*.md")):
        if task.name.startswith("task-monitor-") or (ops_home / "outbox" / task.name).is_file():
            continue
        try:
            if row_id in task.read_text(encoding="utf-8", errors="replace"):
                return True
        except OSError:
            return True
    return (ops_home / "work" / (slug() if workspace is None else workspace) / "seat" / row_id).is_dir()


def refused(error: str) -> str:
    """The one spelling a refused ``handover_row`` read ends with, wherever it is read first: a closed row's
    CLOSED code (``already_delivered``, ``handover_not_ours``), else ``handover_row_<why>``."""
    return CLOSED.get(error, f"handover_row_{error or 'unread'}")


def read(seat: Callable[[str, dict[str, Any]], dict[str, Any]], owed_id: str) -> dict[str, Any] | str:
    """The row from the seat's own read (``handover_row``), or ``handover_row_<why>`` when it is not given."""
    got = seat("handover_row", {"owed_id": owed_id})
    if not isinstance(got, dict) or not got.get("ok") or not isinstance(got.get("row"), dict):
        return f"handover_row_{(got.get('error') if isinstance(got, dict) else '') or 'unread'}"
    return got["row"]


class Gate:
    """Asked before each paid call: returns when the row is still the workspace's, else raises (module doc)."""

    def __init__(self, seat: Any, owed_id: str, ops_home: Path, *, every_s: float | None = None,
                 clock: Callable[[], float] = time.monotonic) -> None:  # fmt: skip
        self.seat, self.owed_id, self.ops_home = seat, owed_id, Path(ops_home)
        self.every_s, self.clock = EVERY_S if every_s is None else every_s, clock
        self._read_at: float | None = None

    def __call__(self) -> None:
        from document_deliverables.support.prepare_reads import Unreachable

        if held_by_person(self.ops_home, self.owed_id):
            raise RowHeld(self.owed_id)
        now = self.clock()
        if self.seat is None or (self._read_at is not None and now - self._read_at < self.every_s):
            return
        try:
            got = read(self.seat, self.owed_id)
        except Exception as exc:
            raise Unreachable("still_ours") from exc
        if isinstance(got, str):
            why = got.removeprefix("handover_row_")
            if why in CLOSED:
                raise RowClosed(CLOSED[why])
            raise Unreachable("still_ours")  # an unread row is no answer: nothing paid, the run waits
        self._read_at = now


def ops_home(row_home: Path) -> Path:
    """The ops user's home a row's home sits under (``~/workrunner/<row>``)."""
    return Path(row_home).resolve().parent.parent


#: still_ours held's exit for "not held": the one code a caller reads as not held.
NOT_HELD = 3
#: still_ours held's exit when the hold cannot be read (the inbox or the seat folders unreadable): a hold.
CANNOT_CHECK = 2


def main(argv: list[str] | None = None) -> int:
    """``held <row> --home <ops home>``: exit 0 when a person holds the row, NOT_HELD (3) when not, and
    CANNOT_CHECK (2) when the hold cannot be read. 3 is a code Python never exits with by itself (a crash or a
    missing module is 1), so a caller reads 3 alone as not held and anything else, a broken check included, as
    held. bin/ops-supervisor was that caller until 2026-12-24; none is left in this repository."""
    import argparse

    ap = argparse.ArgumentParser(prog="python -m document_deliverables.support.still_ours")
    sub = ap.add_subparsers(dest="cmd", required=True)
    held = sub.add_parser("held")
    held.add_argument("row")
    held.add_argument("--home", default=str(Path.home()))
    args = ap.parse_args(argv)
    try:
        held_now = held_by_person(Path(args.home), args.row)
    except OSError:
        return CANNOT_CHECK
    return 0 if held_now else NOT_HELD


if __name__ == "__main__":
    raise SystemExit(main())


__all__ = [
    "CLOSED",
    "EVERY_S",
    "Gate",
    "RowClosed",
    "RowHeld",
    "held_by_person",
    "NOT_HELD",
    "main",
    "ops_home",
    "read",
    "slug",
]
