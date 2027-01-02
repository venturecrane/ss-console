"""The one reply to a request, and the two endings that say nothing of the work.
Never two: the record is on the disk before the seat has it, every later try gives that one, and a row gets one reply."""

from __future__ import annotations

import json
import re
from contextlib import suppress
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from records_contract import first_copy

from document_deliverables.coordinator.asks import ending
from document_deliverables.matter_file import files, strip
from document_deliverables.plumbing import LISTING, WORKED_FROM, Row, Seat
from document_deliverables.coordinator import thread
from document_deliverables.seat import ops
from document_deliverables.coordinator.record import Record
from document_deliverables.delivery.save import PLAN, SENT, Stop, asked, keep, load

#: The papers the matter got after an agent last listed it; the code that asks for the step; the step; what it writes.
SINCE, PAPERS_SINCE, LAST_LOOK = "saves/since.json", "papers_since_the_work", "last look"
CORRECTED = "corrected-reply.txt"
MOST_PAPERS = 10  # more at once is a whole set filed: to read that is the work again, and no last look
#: Characters a correction may add, room for five documents now wrong: what adds more is a reply nobody has checked.
MOST_ADDED = 2000
#: How long after it is made a paper's first save can still stamp it: measured 0.8 to 0.9 seconds between the two stamps.
#: Within it the paper was not saved again since. That says nothing of its bytes: a copy fetched is trusted by its hash alone.
FIRST_SAVE = timedelta(seconds=5)
SAVED = dict.fromkeys(("size", "modified", "updated"))  # all of a list's row that this save changes
LIST_S = 300.0  # for the one more listing, asked once: the longest measured took 214

#: An act that waits, in the Operator's note: its tag, by which the go-ahead is matched, and what it is.
ACT = re.compile(rf"^\s*(?:[-*•]|\d+[.)])?\s*{thread.NOT_DONE}(.*?)(\[act [^\]]+\])(.*)$", re.M)


def with_acts(message: str, row: Row, done: object = None) -> str:
    """The reply with the line of each act that waits, once, where its tag is not in it already. ``done``: the tags of
    those the Worker saw done."""
    for before, tag, after in ACT.findall(thread.notes(row)):
        if tag not in f"{message}{done}":
            message += f"\n\n{tag}{after}" if after.strip() else f"\n\n{before.strip()} {tag}"
    return message


def as_checked(rec: Record, key: str) -> Any:
    """What the Worker's result said as it was checked; a plan kept by a release before this one has not got it."""
    plan = load(rec.home / PLAN)
    return plan[key] if key in plan else rec.result().get(key)


def _held(rec: Record, f: dict[str, Any], was: dict[str, Any]) -> str | None:
    """None, and in doubt: ``f`` is news, ``was`` its row in the Worker's list. "": none, though a list can show for minutes
    what a paper was before. A sha256: none if that is what is there now, the copy that came of it."""
    if was and all(f.get(k) == was.get(k) for k in ("size", "modified")):
        return ""
    with suppress(KeyError, TypeError, ValueError, OverflowError, OSError):  # no time to go by, or no record
        made, changed = datetime.fromisoformat(f["created"]), datetime.fromisoformat(f["modified"])
        first = made < datetime.fromtimestamp(rec.state["opened"], UTC) and made <= changed <= made + FIRST_SAVE
        if first and f | SAVED == was | SAVED and f["modified"] != was["modified"]:  # its size alone: no such save
            if first_copy.asked(rec.home, f["id"]):
                return first_copy.whole(rec.home, f["id"]) or None
            return ""
    return None


def true_now(rec: Record, seat: Seat, row: Row, record: dict[str, Any]) -> dict[str, Any]:
    """The record, its reply true of the matter once the work is saved: listed once more, and where anyone else's paper is
    new or changed since the Worker's list, the Worker goes over the reply, once. A look that cannot be had or used
    never holds the reply: it goes as written, and ``last_look`` in the request's state says why."""
    if not (rec.home / SINCE).exists():
        files._own(rec.home, row)  # the list of a matter the request was on before says nothing of this one
        last = thread.read_json(rec.home / WORKED_FROM, thread.read_json(rec.home / LISTING, None))
        got = {} if last is None else ops.matter_listing(seat, matter_id=row.matter_id, within=LIST_S)
        listed, ours = {f["id"]: f for f in last or []}, {f["file_id"] for f in record["files"]}
        held = [(f, _held(rec, f, listed.get(f["id"], {}))) for f in got.get("files", []) if f["id"] not in ours]
        new, at = [(f, sha) for f, sha in held if sha != ""], {"matter_id": row.matter_id}
        if len(new) <= MOST_PAPERS:  # counted before any is read
            new = [(f, h) for f, h in new if not h or ops.read_sha(seat, **at, file_id=f["id"]).get("sha256") != h]
        why = got.get("error") or ("too_many_papers" if len(new) > MOST_PAPERS else "")
        rec.save(last_look=why and f"not_taken:{why}")
        if why or not new:
            return record
        keep(rec.home / SINCE, {"files": [f for f, _sha in new]})
        thread.whole(rec.home / LISTING, json.dumps(got["files"], indent=1))  # `fetch` names a file by it
    if LAST_LOOK not in rec.state["said"]:
        raise Stop(PAPERS_SINCE)
    end, text = ending(rec.state["said"][LAST_LOOK], "REPLY:"), thread.text_of(rec.work / CORRECTED).strip()
    if end.startswith("AS IT IS"):
        return record
    unfit = {"no_ending": not end.startswith("CORRECTED"), "empty": not text, "ssn": strip.has_ssn(text),
             "too_long": len(text) > len(record["message"]) + MOST_ADDED}  # fmt: skip
    if why := rec.state["last_look"] or next((f"not_taken:{w}" for w, no in unfit.items() if no), ""):
        rec.save(last_look=why)
        return record
    return record | {"message": with_acts(text, row, as_checked(rec, "acts_done"))}


def deliver(home: Path, seat: Seat, record: dict[str, Any]) -> None:
    """The row closed and its reply sent. The seat looks at every file named before it closes the row."""
    if not (held := load(home / SENT)):
        keep(home / SENT, record)
    record = held or record
    if record.get("attach"):  # a seat put back to older code would send the words without the papers
        row = ops.handed_row(seat, owed_id=record["owed_id"])
        if row.get("error") != "already_delivered" and "attach" not in (asked(row).get("supports") or []):
            raise Stop("the_seat_takes_no_papers")
    _close(seat, record)


def quiet(seat: Seat, owed_id: str, answered_by: str = "") -> None:
    """The row closed, sending at most the sentence the seat owes on a standing rule; ``answered_by``: our reply."""
    record = {"owed_id": owed_id, "form": "already_answered" if answered_by else "nothing_asked"}
    _close(seat, record | ({"answered_by": answered_by} if answered_by else {}), "none")


def _close(seat: Seat, record: dict[str, Any], *fine: str) -> None:
    """A reply that did not go yet is asked for again later (``reply_<why>``); one the seat will never send is SMD's."""
    said = asked(ops.handed_deliver(seat, record=record)).get("reply") or "none"
    if said not in ("sent", "already_sent", *fine):
        raise Stop(f"reply_{said}" if said in ("failed", "unknown") else f"the_reply_was_{said}")
