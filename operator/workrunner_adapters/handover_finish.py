"""THE FINISH of a staged hand-over (handover_staged.py): reached only through finish_from.py ``finish``, lane
``handover``, after a person has checked the staged result.

1. Refused, touching nothing, while the work runner's claim on the row is open, or when the staged outputs are
   not the bytes the run left (finish_from ``check_outputs``), or, for a firm's job request, code's check
   (``check.json``) did not pass exactly those files, or the row is no longer open and the workspace's, or names another matter, or a
   delivered file a new version replaces changed since (``before_filing``: no finish is begun, so the worker
   can be sent back).
2. NOTHING IS FILED BESIDE A REPLY THE WORK NEVER SAW. Before anything is filed or sent the seat is asked whether a
   reply went out in the row's thread after its claim (``handover_answered``: a person answering by hand while
   the job runner's agent worked). When one did, nothing is filed or sent: the claim moves to now, the request
   and its thread are laid out again with that reply in it, and the finish ends ``finish_answered_since``, the
   agent's to read again and say what is left. A second such reply ends the row could-not
   (``work_not_finished``), paged. A seat that cannot answer, or does not know the verb (an Operator not yet
   released with it), holds the finish (``handover_row_answered_unread``): nothing is filed or sent, and it is
   tried again on the next tick.
3. THE REPLY NAMES ONLY WHAT IS PROVEN. Before anything is filed, every document the record names must be either
   a filing the manifest holds (filed now, below) or already on the matter at that sha256 (read back by id, now).
   A held filing the record does not name, or a named document that is neither, is refused and the row ends
   could-not (``work_not_finished``), paged: nothing is filed and nothing is sent.
4. Each held document filed once, its intent written before it is sent and read back by sha256 (finish_from
   ``file_all``, receipts in ``<home>/finish/``), and the record's held ids replaced by the real ones.
5. THE THREAD IS READ AGAIN AFTER FILING AND BEFORE THE FIRST REPLY (the seat sends the first recorded reply on
   any retry): a new email from the firm in the conversation since the reply was staged (row_tools
   ``new_from_firm``) ends ``filed_new_firm_email_before_reply``, nothing sent, ``finish/awaiting-message``
   written. The lead is resumed with it; its next reply (handover_from_worker, a message only, ``message.json``)
   covers both, the files stay filed once, and the finish asks for that reply. A seat that does not take the
   lead's own reply (``handover_row`` ``supports`` without ``message``) files nothing: ``finish_seat_older``.
6. The record the finish sends is kept (``<home>/finish/record-sent.json``) before the seat's delivery is asked,
   once, which records it, closes the row and sends the Operator's one reply. A reply that did not go leaves the
   row closed and the record kept: run the finish again and it asks the seat once more with that same record.
   The seat's delivery of a row already delivered asks for the reply again (jobs/handover_seat.py ``_deliver``),
   and the reply is sent once per row (``handover_deliveries.reply_sent_at``), so it can never go twice.
7. Delivered: the row's home is marked delivered and its waiting task set aside.
"""

from __future__ import annotations

import contextlib
import fcntl
import importlib
import json
import time
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from workrunner_adapters import finish_from, hand_closed, handover_route
from workrunner_adapters.handover_staged import FINISH_HOME, OUT, STAGED_JSON, inbox_dir, named_filings
from workrunner_adapters.lead_seat import MESSAGE, SEAT_OLDER, supports
from workrunner_adapters.seat_calls import SeatCall
from workrunner_adapters.seat_home import keep_as_delivered, write_whole

#: The seat's reply outcomes that mean the firm was told (seat ``job_note_send``).
REPLY_WENT = ("sent", "already_sent")
SENT = "record-sent.json"
_KEYS = ("file_id", "name", "bytes", "sha256")


#: The finish held, nothing filed or sent from here on: a person took the row over while it was set up.
HELD = "finish_held_by_person"


def finish_handover(
    owed_id: str, *, out: Path, home: Path, seat: SeatCall, claims: Path | None = None,
    held: Callable[[], bool] | None = None,
) -> str:  # fmt: skip
    """A checked staged hand-over filed and replied to for real, once; the ending code. ``held`` (bin/ops-monitor's
    finish, ``--unless-held``) is asked right before the first filing and right before the reply; a person's own
    finish, run from their task, passes none."""
    if claim_state := finish_from.claim_open(owed_id, claims):
        return f"finish_claim_open:{claim_state}"
    sent = home / FINISH_HOME / SENT
    if sent.exists():  # filed and asked before: only the reply is left to ask for, with the same record
        if held and held():
            return HELD
        return _deliver(seat, home, owed_id, out, json.loads(sent.read_text(encoding="utf-8")))
    with _stage_lock(home) as locked:
        if not locked:
            return "finish_stage_running"  # a stage of this row is writing its result: never read half of it
        m = finish_from.check_outputs(owed_id, out)
        begun = m if isinstance(m, str) else _begin(seat, home, owed_id, out, m, held)
    if isinstance(m, str):
        return m
    if isinstance(begun, str):
        return begun
    record, first, row = begun
    receipts = finish_from.file_all(
        seat, home / FINISH_HOME, out, m, lambda f: str(f.get("folder_name") or ""), first_folder=first
    )
    if isinstance(receipts, str):
        return receipts
    by_held = {str(r["dry_file_id"]): r for r in receipts}
    record["files"] = [
        {**f, **{k: by_held[str(f["file_id"])][k] for k in _KEYS}} if str(f.get("file_id")) in by_held else f
        for f in record.get("files") or []
    ]
    record = with_restaged_message(home, record)
    # The seat sends the FIRST recorded reply on any retry, so the thread is read again here, after filing and
    # before the first delivery: a new email from the firm sends the lead back with the files kept filed once.
    if late := new_email_since(seat, home, row):
        return late
    (home / FINISH_HOME / AWAITING).unlink(missing_ok=True)
    write_whole(sent, json.dumps(record, indent=1, sort_keys=True))
    if held and held():
        return HELD  # filed: only the reply is left, asked once the hold lifts
    return _deliver(seat, home, owed_id, out, record)


#: The lock a stage holds across writing its result (handover_from_worker ``stage_result``) and the finish holds
#: from reading the row and check.json through making finish/, so the two never interleave.
STAGE_LOCK = ".stage.lock"


@contextlib.contextmanager
def _stage_lock(home: Path) -> Iterator[bool]:
    """The row's stage lock, taken without waiting; yields whether it was taken."""
    home.mkdir(parents=True, exist_ok=True)
    with open(home / STAGE_LOCK, "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            fcntl.flock(fh, fcntl.LOCK_UN)


def _begin(
    seat: SeatCall, home: Path, owed_id: str, out: Path, m: dict[str, Any], held: Callable[[], bool] | None = None
) -> tuple[dict[str, Any], str, dict[str, Any]] | str:
    """Under the stage lock: the row and code's check read, nothing stopping the first filing, and finish/ made;
    (the record, the first folder, the row), or the ending code. A seat that does not take the lead's own reply
    (``supports`` without ``message``) files nothing: the row waits for the Operator's release."""
    row = seat("handover_row", {"owed_id": owed_id})
    if not row.get("ok"):
        return f"handover_row_{row.get('error') or 'unread'}"  # delivered another way, or no longer ours
    if MESSAGE not in supports(row):
        return SEAT_OLDER  # an Operator not yet released with the lead's own reply: nothing filed, next tick
    if since := answered_since(seat, home, row["row"]):
        return since  # a reply went out in the thread after the claim: nothing is filed or sent
    if handover_route.four_step(home, str(row["row"].get("reason") or "")) and not checked(home, m):
        return "finish_not_checked"  # code's check did not pass these very files: nothing is filed
    if str(row["row"].get("matter_id") or "") != str(m["matter_id"]):
        return "finish_other_matter"
    record = json.loads((out / "record.json").read_text(encoding="utf-8"))
    unproven = _unproven(seat, record, m)
    if unproven:
        got = seat("handover_end", {"owed_id": owed_id, "code": "work_not_finished"})
        return f"finish_refused:{unproven}" + ("" if got.get("ok") else ":not_paged")
    first = next((str(f["folder_id"]) for f in m["filings"] if f.get("folder_id")), "")
    # The finish's folder is made only once nothing stops the first filing: a refusal here (a delivered file the
    # firm changed since) leaves no finish begun, so the worker can be sent back and its result staged again.
    before = finish_from.before_filing(seat, home / FINISH_HOME, m)
    if before:
        return before
    if held and held():
        return HELD  # a person took the row while the finish was set up: nothing filed, no finish begun
    (home / FINISH_HOME).mkdir(parents=True, exist_ok=True)
    return record, first, row["row"]


#: A row on the four-step route (handover_route.py: every row since 2026-12-15) has its result checked by code
#: before it is staged. A row still on the walled route it started on stages through handover_staged.stage.
#: What code's check of the staged result wrote (workrunner_adapters/result_check.py): ``ok`` and the sorted
#: sha256s of the files it checked.
CHECK_JSON = "check.json"


def checked(home: Path, m: dict[str, Any]) -> bool:
    """Whether code's check passed and names exactly the files staged for filing (their sha256s)."""
    try:
        got = json.loads((home / CHECK_JSON).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    staged = sorted(str(f["sha256"]) for f in m["filings"])
    return isinstance(got, dict) and got.get("ok") is True and sorted(map(str, got.get("sha256") or [])) == staged


#: The row's home's mark that a reply after its claim sent the work back once (``pending`` until the claim moved
#: and the thread was laid out again, then ``laid``).
REQUEUED = "answered-since"
PENDING, LAID = "pending", "laid"
#: The finish held, nothing filed or sent: the seat could not say whether a reply went out after the claim.
UNREAD = "handover_row_answered_unread"
ANSWERED = "finish_answered_since"


def answered_since(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    """ "" when no reply went out in ``row``'s thread after its claim; else the ending, nothing filed or sent."""
    mark = home / REQUEUED
    state = mark.read_text(encoding="utf-8").strip() if mark.is_file() else ""
    owed = str(row.get("id") or "")
    if state != PENDING:
        got = seat("handover_answered", {"owed_id": owed})
        if not got.get("ok") or not isinstance(got.get("answered"), bool):
            return UNREAD  # unknown verb, a refusal or no answer: fail closed
        if not got["answered"]:
            return ""
        if state == LAID:  # sent back once already: a second reply meanwhile is a person's
            end = seat("handover_end", {"owed_id": owed, "code": "work_not_finished"})
            return "finish_refused:answered_again" + ("" if end.get("ok") else ":not_paged")
        write_whole(mark, PENDING + "\n")
    if not seat("handover_answered", {"owed_id": owed, "reclaim": True}).get("ok"):
        return UNREAD
    relay = importlib.import_module("workrunner_adapters.handover_job").lay_out_request_again
    if not relay(seat, row, home / "inputs" / "request"):
        return UNREAD
    write_whole(mark, LAID + "\n")
    return ANSWERED


#: In ``finish/``: the documents are filed and a new firm email came before the reply; the lead's next reply, staged
#: as ``<home>/message.json`` (handover_from_worker), covers both. Removed when the reply is asked for.
AWAITING = "awaiting-message"
MESSAGE_JSON = "message.json"
#: The ending that sends the lead back: filed once, nothing sent, a new email from the firm to answer as well.
NEW_EMAIL = "filed_new_firm_email_before_reply"


def staged_at(home: Path) -> float | None:
    """When the reply the finish would send was staged: the lead's restaged message, else the staged result."""
    for path in (home / MESSAGE_JSON, home / OUT / STAGED_JSON):
        try:
            return float(json.loads(path.read_text(encoding="utf-8"))["at"])
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def with_restaged_message(home: Path, record: dict[str, Any]) -> dict[str, Any]:
    """The record with the lead's message restaged after a new email, when there is one."""
    try:
        said = str(json.loads((home / MESSAGE_JSON).read_text(encoding="utf-8"))[MESSAGE])
    except (OSError, ValueError, KeyError, TypeError):
        return record
    return {**record, MESSAGE: said} if said.strip() else record


def new_email_since(seat: SeatCall, home: Path, row: dict[str, Any]) -> str:
    """ "" when no new email from the firm arrived in the row's conversation since the reply was staged; else the
    ending, with ``finish/awaiting-message`` written. A thread that cannot be read waits (a seat error)."""
    from workrunner_adapters.row_tools import new_from_firm

    at = staged_at(home)
    since = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(at)) if at is not None else str(row.get("claimed_at") or "")
    if not since:
        return ""  # a staged result with no time and a row with no claim: nothing to read the thread from
    got = new_from_firm(seat, row, since)
    if isinstance(got, str):
        return f"seat_error_{got}"
    if got == 0:
        return ""
    write_whole(home / FINISH_HOME / AWAITING, f"{time.time()}\n")
    return NEW_EMAIL


def _unproven(seat: SeatCall, record: dict[str, Any], m: dict[str, Any]) -> str:
    """Why the reply could name a document this finish does not file and cannot prove on the matter; "" if none."""
    held, unheld = named_filings(record, m["filings"])
    if unheld or len(held) != len(m["filings"]):
        return "record_and_held_differ"
    ids = {str(f["dry_file_id"]) for f in m["filings"]}
    for f in record.get("files") or []:
        if str(f.get("file_id")) in ids:
            continue
        back = seat("read_sha", {"matter_id": m["matter_id"], "file_id": str(f.get("file_id"))})
        if not back.get("ok") or back.get("sha256") != f.get("sha256"):
            return "named_not_on_matter"
    return ""


def _deliver(seat: SeatCall, home: Path, owed_id: str, out: Path, record: dict[str, Any]) -> str:
    got = seat("handover_deliver", {"record": record})
    if not got.get("ok"):
        return f"deliver_{got.get('error') or 'refused'}"
    if got.get("reply") not in REPLY_WENT:
        return f"reply_{got.get('reply') or 'unknown'}"  # delivered and kept: run again to ask for the reply once more
    keep_as_delivered(home)
    write_whole(home / "delivered.json", json.dumps({"owed_id": owed_id, "at": time.time(), "from": str(out)}))
    hand_closed.set_aside_tasks(inbox_dir(), owed_id)
    return "delivered" if got.get("reply") == "sent" else "already_delivered"


__all__ = [
    "ANSWERED",
    "AWAITING",
    "MESSAGE_JSON",
    "NEW_EMAIL",
    "CHECK_JSON",
    "REQUEUED",
    "STAGE_LOCK",
    "REPLY_WENT",
    "UNREAD",
    "answered_since",
    "checked",
    "HELD",
    "finish_handover",
]
