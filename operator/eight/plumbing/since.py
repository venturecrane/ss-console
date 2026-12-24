"""Whether the request is still ours to answer, and whether anything was written since the work on it began.

What the work was made from is one mark, written with the reading itself (:func:`lay`) and only for a Lead's step: any
agent may lay the conversation out again at any time, and going by the newest reading, or by the one there is when
somebody comes to ask, would close the request over an email that nobody worked on.
"""

from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

from eight.plumbing import REQUEST_DIR, SAVES, Row, Seat, ops, save, thread
from eight.plumbing.save import Stop, keep, load, sha, stop_for

MARK, TOLD, ANSWERED = f"{SAVES}/worked-from.json", f"{SAVES}/told.json", f"{SAVES}/answered.json"
#: How often one and the same new email is told before SMD is: a caller killed in between is told again, and one that
#: never has the conversation read does not go round for ever.
MOST_TOLD = 3
#: In a Lead's environment and no other agent's: the name of its step.
STEP = "EIGHT_LEAD_STEP"


def lay(seat: Seat, home: Path, row: Row, say: thread.Say, step: str = "") -> bool:
    """The conversation laid out; for a Lead's ``step``, that reading is what the work is made from. One act, so there
    is no moment to choose. False: not laid out whole, and the mark is as it was."""
    whole = thread.lay(seat, home, row, say)
    if whole and step:
        keep(home / MARK, {"by": step, "read_to": thread.read_to(home), "note": _note(home)})
    return whole


def _note(home: Path) -> str:
    """The Operator's own note as it is laid out now, by its sha256."""
    path = home / REQUEST_DIR / thread.NOTE
    return sha(path.read_bytes()) if path.is_file() else ""


def _reading(held: dict[str, Any]) -> tuple[Any, Any]:
    """What was read, whoever read it: a Lead's new step over the same reading has read nothing new."""
    return held.get("read_to"), held.get("note")


def mark(home: Path) -> dict[str, Any]:
    if not (held := load(home / MARK)):  # nobody knows what the work was written from
        raise Stop("not_yet:thread_unread")
    return held


def ours(seat: Seat, home: Path) -> Row:
    row = thread.still_ours(seat, home)
    if isinstance(row, Row):
        return row
    known = {"held_by_person": f"not_yet:{row}", "already_delivered": row, "not_here": f"elsewhere:{row}"}
    raise Stop(known.get(row) or stop_for(row).code)


def unchanged(seat: Seat, home: Path, *, quiet: bool = False) -> Row:
    """The row, still ours, with nobody's answer and nothing new since the work was made. Asked before anything is
    saved, and again before every try at the reply: saving can take half an hour, and a reply can wait for hours.
    ``quiet``: an ending that sends nothing, where an answer already there may be the very reason for it."""
    held, row = mark(home), ours(seat, home)
    if not quiet:
        _nobody_answered(seat, home, held)
    _nothing_new(seat, home, row, held)
    if thread.held_by_person(home):  # last: a person can take it while the reads above run
        raise Stop("not_yet:held_by_person")
    return row


def _nobody_answered(seat: Seat, home: Path, held: dict[str, Any]) -> None:
    """A reply that went out after the claim stops ours. The claim is then moved to now, so the seat's next answer is
    about later replies only, and a mark on disk keeps saying ``answered_meanwhile`` until the thread was read again:
    without it a death right after the move would let the old reply go out as if nobody had written."""
    got, was = ops.handover_answered(seat, owed_id=home.name), load(home / ANSWERED)
    if not got["ok"]:
        raise stop_for(got["error"])
    if got["answered"]:
        if was.get("claimed_at"):
            raise Stop("for_smd:answered_twice")
        keep(home / ANSWERED, {"claimed_at": ""})
        moved = ops.handover_answered(seat, owed_id=home.name, reclaim=True)
        if not moved["ok"]:
            raise stop_for(moved["error"])
        was = {"claimed_at": moved["claimed_at"]}
        keep(home / ANSWERED, was)
    elif was and not was["claimed_at"]:  # the claim was moved and its answer lost: the row has the new time
        was = {"claimed_at": ours(seat, home).claimed_at}
        keep(home / ANSWERED, was)
    if was and datetime.fromisoformat(held["read_to"]) < datetime.fromisoformat(was["claimed_at"]):
        raise _again(home, held, "answered_meanwhile")


def _nothing_new(seat: Seat, home: Path, row: Row, held: dict[str, Any]) -> None:
    """No email of the client's, and no note of the Operator's own on what it did, that the work was made without."""
    new = thread.new_mail(seat, row, held["read_to"])
    if isinstance(new, str):
        raise stop_for(new)
    if new or thread.note_unread(home, row) or held["note"] != _note(home):
        raise _again(home, held, "new_email")


def _again(home: Path, held: dict[str, Any], code: str) -> Stop:
    """The conversation is to be read again. Once files are saved, one new email is answered by a new message alone;
    after a second, or when nobody reads it, a person is needed: the files answer the first request only."""
    was, saved = load(home / TOLD), save.began(home)
    same = _reading(was.get("mark") or {}) == _reading(held)
    times = was["times"] + 1 if same else 1
    late = was.get("late") or ({} if not saved or code != "new_email" else held)
    if times > MOST_TOLD or (code == "new_email" and late and _reading(late) != _reading(held)):
        return Stop(f"for_smd:{code}_again")
    keep(home / TOLD, {"mark": held, "times": times, "late": late})
    return Stop(code + (":saved" if saved else ""))
