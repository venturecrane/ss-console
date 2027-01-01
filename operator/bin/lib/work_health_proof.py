"""Work-health items from delivery proof (PR #3152): a task the seat refused
to call delivered, or whose reply was not seen to reach the requester, is
open work until it is proven, answered, or said by the task's own line.

Split from ``work_health_sources`` (2026-11-16) when one task, one line and
the review-release binding took it past the module-size ceiling.

Pure: rows and a clock in, items out.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timedelta
from typing import NamedTuple, Optional

from bin.lib.seat_names import kept_code
from bin.lib.work_health import Config, Item, hhmm, item, meta, parse_ts, reason_token, stamped, task_entry


_PROOF_WORDS = {
    "proof_missing": "no proof of delivery was recorded",
    "readback_unproven": "the delivered files could not be read back",
    "readback_mismatch": "the files on the matter differ from what was built",
    "review_missing": "the pre-delivery review never ran",
    "review_held": "the pre-delivery review held it",
    "dry_run_reported": "a dry run was reported as delivered",
    "wake_lost": "the delivery wake was lost",
    "reply_unproven": "the requester's reply is not in Sent Items",
    "reply_not_in_sent_items": "the requester's reply is not in Sent Items",
    "gate_held": "a gate or our own seed data held it; the firm was told SMD is finishing it",
    "update_held": "the update into the delivered chronology could not go on",
    "upload_held": "filing or retiring the document on the matter did not finish",
    "stage_refused": "a stage refused its own input",
    "redo_held": "a redo SMD asked to hold before filing is rendered and reviewed and waits on SMD, not a failure; the firm was told nothing",
    "limit_held": "a cost cap, budget or page allowance held it",
    "identity_held": "a record in the file names another person; the firm was asked",
    "task_stopped": "it held, failed or is waiting on its kind's proof; the requester was told nothing, by design",
    "library_edit_refused": "the firm's own save of its library file was not used or not accepted; the firm was told nothing",
    "layout_rule_unplaced": "a layout rule could not be placed against the firm's own edit of its library file, so it stood; the firm was told nothing",
    "spend_unrecorded": "its usage shows spend while its record shows $0, so the firm's allowance and SMD's cost read low; the firm was told nothing",
    "drafting_limit_unread": "the firm's drafting cost limit or its costs cannot be read, so no drafting waits until it is fixed",
    "drafting_email_failed": "an email to the firm about its drafting cost did not go, or may have gone and is never repeated",
}


def _found_reply_task(row: dict) -> str:
    """The task a sent reply answered, when the mailbox found it in Sent Items:
    a CONFIRM_SEND_DISPATCHED row with outcome sent, a lookup that succeeded,
    and a binding key shaped ``<kind>:<job id>:<attempt>:<state>``. "" otherwise."""
    if row.get("action_type") != "CONFIRM_SEND_DISPATCHED":
        return ""
    md = meta(row)
    if md.get("outcome") != "sent" or not str(md.get("lookup") or "").startswith("ok"):
        return ""
    parts = str(md.get("reply_binding") or "").split(":")
    return parts[1] if len(parts) == 4 else ""


#: Proof codes that mean "the requester's reply was not seen to go": a reply
#: bound to the task and later found in Sent Items answers each of them. A
#: ``wake_lost`` stayed listed 72 hours after its task's reply was found five
#: minutes later (triage, 2026-11-04).
_ANSWERED_BY_REPLY = frozenset({"reply_unproven", "reply_not_in_sent_items", "wake_lost"})
#: A task's own bad ending and its proof notice written together: the retention
#: cleanup records the failure, then sends the notice (``close_wiped_hold``), so
#: one close listed twice (triage, 2026-11-06).
_SAME_CLOSE = timedelta(seconds=60)
#: The REPLY_HELD reason the reply plugin writes when SMD rejects a held reply
#: in review (overlay ``hermes-smd-reply`` ``_review_one``; ``shared/heartbeat.py``
#: MATTER_FILES_REVIEW_REJECTED).
REVIEW_REJECTED = "matter_files_review_rejected"


class TaskHold(NamedTuple):
    """A hold of a task's reply (or SMD's review rejecting it), and that task."""

    row_id: str
    at: datetime
    task: str


def _held_wake_tasks(rows: list[dict]) -> tuple[dict[str, str], dict[str, list[tuple[datetime, str, str]]]]:
    """From the seat's REPLY_HELD rows that name their wake's task (overlay
    ``_held``: ``wake_job_id``): review id -> task, and session id ->
    [(held at, recipient, task)]."""
    by_review: dict[str, str] = {}
    by_session: dict[str, list[tuple[datetime, str, str]]] = {}
    for ts, row in stamped(rows):
        if row.get("action_type") != "REPLY_HELD":
            continue
        md = meta(row)
        task = str(md.get("wake_task_id") or "")
        if not task:
            continue
        if md.get("review_id"):
            by_review[str(md["review_id"])] = task
        session = str(md.get("session_id") or "")
        if session:
            by_session.setdefault(session, []).append((ts, str(md.get("recipient") or "").strip().lower(), task))
    return by_review, by_session


def review_rejections(rows: list[dict]) -> list[TaskHold]:
    """Each REPLY_HELD SMD's review rejection wrote, with the task its reply
    answered: by the review id the hold that queued it carried. A rejection whose task cannot
    be named is left out: it stays its own line."""
    by_review, _sessions = _held_wake_tasks(rows)
    out: list[TaskHold] = []
    for ts, row in stamped(rows):
        md = meta(row)
        if row.get("action_type") != "REPLY_HELD" or reason_token(md.get("reason")) != REVIEW_REJECTED:
            continue
        task = by_review.get(str(md.get("review_id") or ""), "")
        if task:
            out.append(TaskHold(str(row.get("id") or ""), ts, task))
    return out


def task_holds(rows: list[dict]) -> list[TaskHold]:
    """Every hold of a task's reply: a REPLY_HELD or REPLY_FAILED its wake turn
    wrote (``wake_job_id``), and each review rejection with its task."""
    out = list(review_rejections(rows))
    for ts, row in stamped(rows):
        if row.get("action_type") in ("REPLY_HELD", "REPLY_FAILED"):
            task = str(meta(row).get("wake_task_id") or "")
            if task:
                out.append(TaskHold(str(row.get("id") or ""), ts, task))
    return out


def released_reply_tasks(rows: list[dict]) -> dict[str, datetime]:
    """task id -> when a held reply that answered it was released from SMD's
    review and sent.

    The release (overlay ``_review_one``) writes ``REPLY_SENT`` with
    ``released_from_review`` but no task, so the "reply is not in Sent Items"
    line stayed 72 hours after the requester had the reply (triage,
    2026-11-05). The task is the one the SAME session's ``REPLY_HELD`` named
    (``wake_job_id``) for the SAME recipient, held before the send; a release
    that names its task itself (``wake_job_id`` on the REPLY_SENT) wins."""
    _by_review, by_session = _held_wake_tasks(rows)
    out: dict[str, datetime] = {}
    for ts, row in stamped(rows):
        md = meta(row)
        if row.get("action_type") != "REPLY_SENT" or not md.get("released_from_review"):
            continue
        named = str(md.get("wake_task_id") or "")
        if named:
            out[named] = ts
            continue
        recipient = str(md.get("recipient") or "").strip().lower()
        for held_at, held_for, task in by_session.get(str(md.get("session_id") or ""), []):
            if held_at <= ts and recipient and held_for == recipient:
                out[task] = ts
    return out


_USAGE_CENTS = re.compile(r"\busage (\d{1,9}) cents\b")


def _spend_item(seat: str, task_id: str, work_kind: str, md: dict, ts: datetime) -> Item:
    """A ``spend_unrecorded`` row (the seat's hourly sweep, ``tasks/spend.py``):
    the task ended with usage that prices above $0 and a row that records $0, so
    the firm's allowance and SMD's cost read low. It is about money, not
    delivery, so it is worded as such."""
    m = _USAGE_CENTS.search(str(md.get("detail") or ""))
    spent = f"${int(m.group(1)) / 100:.2f}" if m else "spend"
    return item(
        seat,
        "job_failed",
        f"proof:{task_id}:spend_unrecorded",
        ts,
        f"The {work_kind} task's record shows $0 while its usage shows {spent} ({hhmm(ts)}, ref {task_id[-8:]}); "
        "the firm's allowance and SMD's cost read low.",
        "Correct the task's recorded spend from its usage ledger before the month's figures are used.",
        task=task_id,
    )


class _ProofLedger(NamedTuple):
    """What one pass over the ledger knows about each task's delivery proof."""

    proven: dict[str, datetime]
    replied: dict[str, datetime]
    failures: dict[str, tuple[datetime, dict]]
    ended_bad: dict[str, datetime]
    rejected: dict[str, datetime]
    #: ``ending_unrecorded`` pages, kept apart: it is not a proof failure.
    unrecorded: dict[str, tuple[datetime, dict]]
    #: The newest ending record (delivered, held or failed) per task.
    ended: dict[str, datetime]
    #: ``served_owed`` pages, kept apart so a later failure of the same task never replaces them.
    owed: dict[str, tuple[datetime, dict]] = {}
    #: What a delivered negotiation run left off a tab (``_LEFT_OFF``), kept apart the same way.
    left_off: dict[str, tuple[datetime, str]] = {}
    #: The new emails it says no run has looked at (``_WAITING``): (which, how many checks).
    waiting: dict[str, tuple[datetime, str, str]] = {}


#: A delivered run's own count of the events it did not enter and their matters
#: (``tasks/negotiation/offer_check.left_off``). SMD hears of them here and nowhere else, once per event.
_LEFT_OFF = re.compile(r"delivered, and its lane raised review_held: (?:.+; )?(\d+ events? left off; matters? .+)$")
#: In the same page, before it: the new emails no run has looked at yet (``offer_check.waiting``). No offer is held.
_WAITING = re.compile(
    r"delivered, and its lane raised review_held: (\d+ new emails? on \d+ matters?) left waiting (\d+) checks"
)

#: The code of a chronology ending the broker did not take (``tasks/medchron/unrecorded.py``).
UNRECORDED = "ending_unrecorded"
#: How the page of a task wiped with its ending unrecorded begins.
_WIPED = "true ending "


def _proof_ledger(rows: list[dict]) -> _ProofLedger:
    proven: dict[str, datetime] = {}
    replied: dict[str, datetime] = dict(released_reply_tasks(rows))
    failures: dict[str, tuple[datetime, dict]] = {}
    unrecorded: dict[str, tuple[datetime, dict]] = {}
    owed: dict[str, tuple[datetime, dict]] = {}
    left_off: dict[str, tuple[datetime, str]] = {}
    waiting: dict[str, tuple[datetime, str, str]] = {}
    ended_bad: dict[str, datetime] = {}
    ended: dict[str, datetime] = {}
    for ts, row in stamped(rows):
        answered = _found_reply_task(row)
        if answered:
            replied[answered] = max(ts, replied.get(answered, ts))
        md = meta(row)
        task_id = str(md.get("task_id") or "")
        if not task_id:
            continue
        if row.get("action_type") == "DELIVERY_PROVEN":
            proven[task_id] = ts
        elif row.get("action_type") == "DELIVERY_PROOF_FAILED":
            code = reason_token(md.get("code"))
            late, said = (p.search(str(md.get("detail") or "")) for p in (_WAITING, _LEFT_OFF))
            if late:
                waiting[task_id] = (ts, late.group(1), late.group(2))
            if said:
                left_off[task_id] = (ts, said.group(1))
            if late or said:
                continue
            (unrecorded if code == UNRECORDED else owed if code == OWED else failures)[task_id] = (ts, md)
        elif (entry := task_entry(row)) and entry[1] in ("FAILED", "HELD", "DELIVERED"):
            ended[task_id] = ts
            if entry[1] != "DELIVERED":
                ended_bad[task_id] = ts
    rejected = {r.task: r.at for r in review_rejections(rows)}
    return _ProofLedger(proven, replied, failures, ended_bad, rejected, unrecorded, ended, owed, left_off, waiting)


def _unrecorded_items(seat: str, cfg: Config, now: datetime, led: _ProofLedger, closed: Optional[set]) -> list[Item]:
    """An ending the broker did not take is open until an ending record for the
    task lands after its newest page: the kind's retry while the workdir lives,
    or SMD's hand correction after the wipe, when nothing retries it. Its
    sentence is the page's own, which the kind of work composed from the task's facts:
    which ending, whether a wake was owed, and whether it went. The action
    follows the page: a wipe's page begins ``true ending <state>;``
    (``tasks/medchron/unrecorded.detail``)."""
    out: list[Item] = []
    for task_id, (ts, md) in led.unrecorded.items():
        if now - ts > timedelta(hours=cfg.ended_task_hours) or (closed and (seat, task_id) in closed):
            continue
        if task_id in led.ended and led.ended[task_id] >= ts:
            continue
        work_kind = (
            cfg.work_kinds[md["work_kind"]].label
            if md.get("work_kind") in cfg.work_kinds
            else str(md.get("work_kind") or "a")
        )
        said = str(md.get("detail") or "the page gave no detail").rstrip(".")
        if said.startswith(_WIPED):
            true = said.removeprefix(_WIPED).split(";", 1)[0].strip()
            todo = (
                f"Nothing retries it: correct the ledger row by hand to {true}; "
                "a same-work request is refused as already running until then."
            )
        else:
            todo = "Fix what the broker answered (named above); the kind of work keeps trying the record."
        out.append(
            item(
                seat,
                "job_failed",
                f"proof:{task_id}:{UNRECORDED}",
                ts,
                f"The {work_kind} task's ending is not in its record ({hhmm(ts)}, ref {task_id[-8:]}): {said}.",
                todo,
                task=task_id,
            )
        )
    return out


#: A response task delivered with sets SMD still owes (``tasks/drafting/served.py``).
OWED = "served_owed"


def _owed_item(seat: str, task_id: str, ts: datetime, md: dict, led: _ProofLedger) -> Optional[Item]:
    """The sets SMD owes on a delivered response task, until a record of them
    lands: ``deliver_by_smd --set`` writes a new delivery proof, and pages
    again for any set still owed."""
    if task_id in led.proven and led.proven[task_id] > ts:
        return None
    said = str(md.get("detail") or "").rstrip(".")
    return item(
        seat,
        "job_hand_step",
        f"proof:{task_id}:{OWED}",
        ts,
        f"The drafting task delivered its drafts at {hhmm(ts)} (ref {task_id[-8:]}), and the firm was told SMD is "
        f"preparing the rest: {said}.",
        "Draft each set, file it on the matter, and record it with "
        f"python -m tasks.drafting.deliver_by_smd {task_id} <record.json> --set '<set>'.",
        task=task_id,
    )


def _left_off_items(seat: str, cfg: Config, now: datetime, led: _ProofLedger, closed: Optional[set]) -> list[Item]:
    """A run that delivered and left an event off a tab. Its delivery does not close it: nothing enters the
    event later, so it stays until SMD closes the task (``work-health-closed.yaml``) or it ages out."""
    return [
        item(
            seat,
            "job_hand_step",
            f"proof:{task_id}:left_off",
            ts,
            f"A negotiation run delivered at {hhmm(ts)} (ref {task_id[-8:]}) with {said}.",
            "Read the offer documents on each matter named, new and earlier, and enter what belongs on its Negotiation Details.",
            task=task_id,
        )
        for task_id, (ts, said) in led.left_off.items()
        if now - ts <= timedelta(hours=cfg.ended_task_hours) and not (closed and (seat, task_id) in closed)
    ]


def _waiting_items(seat: str, cfg: Config, now: datetime, led: _ProofLedger, closed: Optional[set]) -> list[Item]:
    """New emails a negotiation run says no run has looked at yet. It says so once for each email."""
    return [
        item(
            seat,
            "job_hand_step",
            f"proof:{task_id}:waiting",
            ts,
            f"{which[0].upper()}{which[1:]} waited {checks} negotiation checks without being looked at ({hhmm(ts)}, "
            f"ref {task_id[-8:]}). They are waiting emails, not held offers.",
            "Find why the checks do not reach them: the day's look money is used up, or more emails come than a check asks about.",
            task=task_id,
        )
        for task_id, (ts, which, checks) in led.waiting.items()
        if now - ts <= timedelta(hours=cfg.ended_task_hours) and not (closed and (seat, task_id) in closed)
    ]


def _served_sets(task: dict) -> list[dict]:
    try:
        delivery = json.loads(task.get("delivery_json") or "{}") or {}
    except (TypeError, ValueError):
        return []
    return [r for r in delivery.get("served_sets") or [] if isinstance(r, dict) and str(r.get("set") or "").strip()]


def _told(task: dict, row: dict, rows: list[dict]) -> bool:
    """The attorney heard that an SMD-filed set is filed: staff said so
    (``deliver_by_smd --set ... --told``), or a reply went out in his request's
    thread after the set was recorded."""
    if row.get("told") is True:
        return True
    ref, after = str(task.get("message_ref") or ""), parse_ts(row.get("recorded_at"))
    if not ref or after is None:
        return False
    for ts, r in stamped(rows):
        if r.get("action_type") == "REPLY_SENT" and ts > after and str(meta(r).get("in_reply_to") or "") == ref:
            return True
    return False


def served_owed_items(
    seat: str, tasks: list[dict], rows: list[dict], now: datetime, closed: Optional[set[tuple[str, str]]] = None
) -> list[Item]:
    """Each served set SMD owes on a delivered response task, from the task's own
    ledger row (``delivery_json.served_sets``), with no lookback: a set still
    being prepared by us, then a set SMD filed whose attorney has not been told.
    One line per set, until it is filed and told."""
    out: list[Item] = []
    for task in tasks:
        task_id = str(task.get("id") or "")
        if not task_id or task.get("state") != "delivered" or (closed and (seat, task_id) in closed):
            continue
        matter = str(task.get("matter_number") or "")[:40]
        on = parse_ts(task.get("updated_at")) or now
        for r in _served_sets(task):
            label = str(r["set"])
            if r.get("status") != "filed":
                out.append(
                    item(
                        seat,
                        "job_hand_step",
                        f"proof:{task_id}:{OWED}:{label}",
                        on,
                        f"SMD owes {label} on matter {matter} (ref {task_id[-8:]}); the attorney was told it is being "
                        "prepared by us.",
                        "Draft it, file it on the matter, and record it with "
                        f"python -m tasks.drafting.deliver_by_smd {task_id} <record.json> --set '{label}'.",
                        task=task_id,
                    )
                )
            elif r.get("drafted_by") == "smd" and not _told(task, r, rows):  # an Operator set's reply told him
                doc = str(r.get("document") or "the filed document")
                out.append(
                    item(
                        seat,
                        "job_hand_step",
                        f"proof:{task_id}:{OWED}:{label}:told",
                        parse_ts(r.get("recorded_at")) or on,
                        f"{label} on matter {matter} is filed (ref {task_id[-8:]}), and the attorney has not been told.",
                        f'Tell the attorney: {label}: filed as "{doc}". Send it as an SMD note in his request\'s '
                        f"thread, then mark it: python -m tasks.drafting.deliver_by_smd {task_id} --set '{label}' --told.",
                        task=task_id,
                    )
                )
    return out


def _proof_closed(task_id: str, ts: datetime, md: dict, led: _ProofLedger) -> bool:
    """Whether a proof failure is answered or already said by another line."""
    if task_id in led.proven and led.proven[task_id] >= ts:
        return True
    if reason_token(md.get("code")) in _ANSWERED_BY_REPLY and task_id in led.replied and led.replied[task_id] >= ts:
        return True
    if task_id in led.ended_bad and led.ended_bad[task_id] >= ts - _SAME_CLOSE:
        # The task's own FAILED/HELD line already says it did not deliver
        # (job_items): one landing AFTER the proof failure, or just before it in
        # the same close (the retention cleanup writes the failure, then the
        # notice). A hold well BEFORE it is not: a task held, then released and
        # delivered, then failing its proof, is reported by nothing else
        # (job_items sees it delivered; review DB1, 2026-10-17).
        return True
    # The task DELIVERED; the kind of work carried an alert of its own. Saying "NOT proven
    # delivered" here was false, and it was six of the 33 lines in the 2026-10-16
    # email. What a negotiation run left off a tab is its own line (_left_off_items).
    return "delivered, and its lane raised" in str(md.get("detail") or "")


def delivery_proof_items(
    seat: str,
    rows: list[dict],
    cfg: Config,
    now: datetime,
    closed: Optional[set[tuple[str, str]]] = None,
    owed_tasks: Optional[list[dict]] = None,
) -> list[Item]:
    """A DELIVERY_PROOF_FAILED row (the seat refused to call a task delivered,
    or its requester reply never reached Sent Items) is open work until a
    DELIVERY_PROVEN row for the same task lands after it. A reply-not-seen code
    (``_ANSWERED_BY_REPLY``) also closes when the reply went after all: the
    seat's watch stops looking at its 20 minute deadline, so a reply at minute
    21 reached the requester and the alarm stayed listed for 72 hours (triage
    reported it 10-20 and again 11-02). A task SMD closed
    (``work-health-closed.yaml``) is not listed here either (triage, 2026-11-06)."""
    led = _proof_ledger(rows)
    out: list[Item] = _unrecorded_items(seat, cfg, now, led, closed) + _left_off_items(seat, cfg, now, led, closed)
    out += _waiting_items(seat, cfg, now, led, closed)
    # Served sets SMD owes: from the delivered ledger rows when the caller reads
    # them (no lookback, ``owed_tasks``), else from the served_owed pages.
    if owed_tasks is not None:
        out += served_owed_items(seat, owed_tasks, rows, now, closed)
    else:
        for task_id, (ts, md) in led.owed.items():
            owed = None if closed and (seat, task_id) in closed else _owed_item(seat, task_id, ts, md, led)
            out += [owed] if owed is not None else []
    for task_id, (ts, md) in led.failures.items():
        if closed and (seat, task_id) in closed:
            continue
        if reason_token(md.get("code")) == "smd_owed":
            continue  # work SMD owes a person, listed by work_health_sources.smd_owed_items
        if now - ts > timedelta(hours=cfg.ended_task_hours):
            continue
        if _proof_closed(task_id, ts, md, led):
            continue
        code = reason_token(md.get("code")) or "unknown"
        work_kind = (
            cfg.work_kinds[md["work_kind"]].label
            if md.get("work_kind") in cfg.work_kinds
            else str(md.get("work_kind") or "a")
        )
        if code == "spend_unrecorded":
            out.append(_spend_item(seat, task_id, work_kind, md, ts))
            continue
        why, todo = (
            _PROOF_WORDS.get(code, code),
            "Check what the requester actually received before anyone says it was delivered.",
        )
        if task_id in led.rejected:
            # One task, one line, naming the real cause (triage, 2026-11-04):
            # "not in Sent Items" and "nobody was told" both pointed away from it.
            why = f"SMD rejected its reply in review {hhmm(led.rejected[task_id])}, so nothing reached the requester"
            todo = (
                "Rewrite and send the reply SMD's review stopped, or tell the requester why; they have heard nothing."
            )
        out.append(
            item(
                seat,
                "job_failed",
                f"proof:{task_id}:{kept_code(code)}",
                ts,
                f"The {work_kind} task is NOT proven delivered: {why} ({hhmm(ts)}, ref {task_id[-8:]}).",
                todo,
                task=task_id,
            )
        )
    return out
