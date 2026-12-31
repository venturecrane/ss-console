"""The one reply to a request, and the two endings that say nothing of the work.
Never two: the record is on the disk before the seat has it, every later try gives that one, and a row gets one reply."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

from eight import strip
from eight.asks import ending
from eight.plumbing import LISTING, Row, Seat, files, ops, thread
from eight.record import Record
from eight.save import SENT, Stop, asked, keep, load

#: The papers the matter got after an agent last listed it; the code that asks for the step; the step.
SINCE, PAPERS_SINCE, LAST_LOOK = "saves/since.json", "papers_since_the_work", "last look"

#: An act that waits, in the Operator's note: its tag, by which the go-ahead is matched, and what it is.
ACT = re.compile(rf"^\s*(?:[-*•]|\d+[.)])?\s*{thread.NOT_DONE}(.*?)(\[act [^\]]+\])(.*)$", re.M)


def with_acts(message: str, row: Row, done: object = None) -> str:
    """The reply with the line of each act that waits, once, where its tag is not in it already. ``done``: the tags of
    those the Worker saw done."""
    for before, tag, after in ACT.findall(thread._notes(row)):
        if tag not in f"{message}{done}":
            message += f"\n\n{tag}{after}" if after.strip() else f"\n\n{before.strip()} {tag}"
    return message


def true_now(rec: Record, seat: Seat, row: Row, record: dict[str, Any]) -> dict[str, Any]:
    """The record, its reply true of the matter once the work is saved: listed once more, and where anyone else's paper is
    new or changed since an agent last listed it, the Worker goes over the reply, once. A list that cannot be had never
    holds a finished reply: ``last_look`` in the request's state says so."""
    if not (rec.home / SINCE).exists():
        files._own(rec.home, row)  # the list of a matter the request was on before says nothing of this one
        last = thread.read_json(rec.home / LISTING, None)  # none: no agent listed it, so nothing tells a new paper
        got = ops.matter_listing(seat, matter_id=row.matter_id) if last is not None else {}
        if got.get("error"):
            rec.save(last_look=f"not_taken:{got['error']}")
        was, ours = {f["id"]: f for f in last or []}, {f["file_id"] for f in record["files"]}
        if not (new := [f for f in got.get("files", []) if f["id"] not in ours and f != was.get(f["id"])]):
            return record
        keep(rec.home / SINCE, {"files": new})
        thread.whole(rec.home / LISTING, json.dumps(got["files"], indent=1))  # `fetch` names a file by it
    if LAST_LOOK not in rec.state["said"]:
        raise Stop(PAPERS_SINCE)
    if (end := ending(rec.state["said"][LAST_LOOK], "REPLY:")).startswith("AS IT IS"):
        return record
    text = thread.text_of(rec.work / "corrected-reply.txt").strip()
    if not end.startswith("CORRECTED") or not text or strip.has_ssn(text):
        raise Stop("last_look_not_settled")
    return record | {"message": with_acts(text, row, rec.result().get("acts_done"))}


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
