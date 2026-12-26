"""The one reply to a request, and the two endings that send none.

Never two replies: the record is on the disk before it is given to the seat, every later try gives that same record, and
the seat sends one reply a row. So a try that got no answer is simply asked again."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from eight.plumbing import Seat, ops
from eight.save import SENT, Stop, asked, keep, load


def deliver(home: Path, seat: Seat, record: dict[str, Any]) -> None:
    """The row closed and its reply sent. A reply that did not go yet is asked for again later (``reply_<why>``); one the
    seat will never send is SMD's. The seat looks at every file named before it closes the row."""
    if not (held := load(home / SENT)):
        keep(home / SENT, record)
    record = held or record
    if record.get("attach"):  # a seat put back to older code would send the words without the papers
        row = ops.handover_row(seat, owed_id=record["owed_id"])
        if not row["ok"] and row["error"] != "already_delivered":
            asked(row)
        if row["ok"] and "attach" not in (row.get("supports") or []):
            raise Stop("the_seat_takes_no_papers")
    said = asked(ops.handover_deliver(seat, record=record))["reply"]
    if said in ("failed", "unknown"):
        raise Stop(f"reply_{said}")
    if said not in ("sent", "already_sent"):
        raise Stop(f"the_reply_was_{said}")


def quiet(seat: Seat, owed_id: str, answered_by: str = "") -> None:
    """The row closed with no reply: its email asks for nothing, or ``answered_by``, a sent message of ours, answered it."""
    record = {"owed_id": owed_id, "form": "already_answered" if answered_by else "nothing_asked"}
    asked(ops.handover_deliver(seat, record=record | ({"answered_by": answered_by} if answered_by else {})))
