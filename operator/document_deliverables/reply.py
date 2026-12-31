"""The one reply to a request, and the two endings that say nothing of the work.
Never two: the record is on the disk before the seat has it, every later try gives that one, and a row gets one reply."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from document_deliverables.plumbing import Row, Seat, ops, thread
from document_deliverables.save import SENT, Stop, asked, keep, load

#: An act that waits, in the Operator's note: its tag, by which the go-ahead is matched, and what it is.
ACT = re.compile(rf"^\s*(?:[-*•]|\d+[.)])?\s*{thread.NOT_DONE}(.*?)(\[act [^\]]+\])(.*)$", re.M)


def with_acts(message: str, row: Row, done: object = None) -> str:
    """The reply with the line of each act that waits, once, where its tag is not in it already. ``done``: the tags of
    those the Worker saw done."""
    for before, tag, after in ACT.findall(thread._notes(row)):
        if tag not in f"{message}{done}":
            message += f"\n\n{tag}{after}" if after.strip() else f"\n\n{before.strip()} {tag}"
    return message


def deliver(home: Path, seat: Seat, record: dict[str, Any]) -> None:
    """The row closed and its reply sent. The seat looks at every file named before it closes the row."""
    if not (held := load(home / SENT)):
        keep(home / SENT, record)
    record = held or record
    if record.get("attach"):  # a seat put back to older code would send the words without the papers
        row = ops.handover_row(seat, owed_id=record["owed_id"])
        if not row["ok"] and row["error"] != "already_delivered":
            asked(row)
        if row["ok"] and "attach" not in (row.get("supports") or []):
            raise Stop("the_seat_takes_no_papers")
    _close(seat, record)


def quiet(seat: Seat, owed_id: str, answered_by: str = "") -> None:
    """The row closed, sending at most the sentence the seat owes on a standing rule; ``answered_by``: our reply."""
    record = {"owed_id": owed_id, "form": "already_answered" if answered_by else "nothing_asked"}
    _close(seat, record | ({"answered_by": answered_by} if answered_by else {}), "none")


def _close(seat: Seat, record: dict[str, Any], *fine: str) -> None:
    """A reply that did not go yet is asked for again later (``reply_<why>``); one the seat will never send is SMD's."""
    said = asked(ops.handover_deliver(seat, record=record)).get("reply") or "none"
    if said not in ("sent", "already_sent", *fine):
        raise Stop(f"reply_{said}" if said in ("failed", "unknown") else f"the_reply_was_{said}")
