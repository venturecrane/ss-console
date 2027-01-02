"""The numbered list a verified reply answers, and what the person said to each line.

Shared by the two list replies (:mod:`.digest_reply`, :mod:`.casework_reply`).

* The list is found by THREAD, never by what the reply says: the broker stamped each
  raise row with the ``thread_ref`` of the message that carried it
  (``shared/digest_reply_ref.py`` is the send-side half), and the reply's verified
  origin carries the same id. Each number maps to its raise rows in code.
* What the person meant is read by :mod:`shared.reply_reader`, once for the message:
  the verified inbound is what is read, and the lines asked about are the ones kept
  when the list was sent (:mod:`shared.sent_lines`).
* THE MODEL OF THE TURN SUPPLIES NOTHING. Both tools take no arguments. Acks keyed on
  what it typed silenced nothing on 2026-07-31 (86 fired events, 83 distinct keys).
"""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Callable, Iterable
from typing import Any

from core.gatekeeper import inbound_bodies

from shared import escalation_ledger, reply_reader
from shared.digest_reply_ref import RAISE_EVENTS, valid_digest_number, valid_snooze_days

logger = logging.getLogger(__name__)

NO_VERIFIED_REPLY = "no_verified_reply"
AUTO_REPLY = "auto_reply"
NOT_ROSTERED = "not_rostered"

APPROVE = "approve"
DONE = "done"
HOLD = "hold"
IN_HAND = "in_hand"


def refusal(origin: Any, load_config: Callable[[], Any]) -> str:
    """Why this turn's sender gets no answer at all, or ``""`` when they may answer a list."""
    if not getattr(origin, "sender_address", ""):
        return NO_VERIFIED_REPLY
    if getattr(origin, "auto_submitted", False) is True:
        return AUTO_REPLY
    try:
        rostered = bool(load_config().sender_on_roster(origin.sender_address))
    except Exception:  # noqa: BLE001 — an unreadable roster authorizes nobody
        logger.warning("hermes-smd-escalation: roster unreadable for a list reply")
        rostered = False
    return "" if rostered else NOT_ROSTERED


def message_ref(origin: Any) -> str:
    """The answering message, as its verdict row names it: a repeat of it is not a new answer."""
    return hashlib.sha256(origin.message_id.encode("utf-8")).hexdigest()


def body_of(origin: Any) -> str:
    """The verified message, quoted history included; their own words when that is gone."""
    return inbound_bodies.body_for(origin.message_id) or origin.reply_text


def read_lines(
    origin: Any,
    numbers: Iterable[int],
    names: dict[int, str],
    answers: tuple[str, ...],
    does: dict[int, str] | None = None,
) -> dict[str, list[int]] | None:
    """The numbers under each answer the person gave, or None when the reply could not be read.

    Each line is asked about in the words it was sent in (``names``); ``does`` says what a
    yes to it does, where the line itself may not."""
    lines = sorted(numbers)
    allowed = [*answers, reply_reader.UNCLEAR, reply_reader.NOT_AN_ANSWER]
    asked = [
        {
            "id": str(n),
            "kind": "list_line",
            "text": f"{n}. {names.get(n, f'line {n} of the list')}",
            "allowed": allowed,
            **({"does": does[n]} if does and does.get(n) else {}),
        }
        for n in lines
    ]
    reading = reply_reader.read(asked, body_of(origin), message_id=origin.message_id)
    if reading.unread:
        return None
    return {a: [n for n in lines if reading.answer(str(n)) == a] for a in allowed}


# ---------------------------------------------------------------------------
# The digest a thread carries (ledger read)
# ---------------------------------------------------------------------------


def digests(events: list[dict], thread_ref: str) -> dict[object, dict[int, dict[str, dict]]]:
    """``{dispatch_ref: {n: {item_key: raise_row}}}``: each send's numbered raises on this
    thread, apart, because the same number is another item in another send."""
    found: dict[object, dict[int, dict[str, dict]]] = {}
    for event in events:
        if event.get("event") not in RAISE_EVENTS:
            continue
        if event.get("thread_ref") != thread_ref:
            continue
        number = event.get("n")
        if not valid_digest_number(number):
            continue
        if escalation_ledger.is_pre_identity_epoch(event):
            continue
        key = str(event.get("item_key") or "")
        if key:
            rows = found.setdefault(event.get("dispatch_ref"), {})
            rows.setdefault(number, {})[key] = event
    return found


def one_snooze(digest: dict[int, dict[str, dict]], numbers: list[int]) -> int | None:
    """The ack snooze every quieted row agrees on, or ``None``. Rows that carry
    none, or disagree, get "for now": the sentence never states a period one of
    the items does not have."""
    values = {row.get("snooze_days") for n in numbers for row in digest[n].values()}
    if len(values) != 1:
        return None
    value = values.pop()
    return value if valid_snooze_days(value) else None


def thread_has_digest(ledger_path: str, thread_ref: str) -> bool:
    """Whether a thread carries a numbered deadline digest (``fired``/``chased``
    rows). ``reply_verdicts`` asks this BEFORE reading the casework ledger: a
    digest thread also holds casework raises (the lines a person may say are
    done), and "got it" on one must quiet, never close."""
    if not thread_ref:
        return False
    try:
        return bool(digests(escalation_ledger.read_ledger(ledger_path), thread_ref))
    except Exception:  # noqa: BLE001 — an unreadable ledger is not a digest
        return False


def ack_numbers(
    digest: dict[int, dict[str, dict]],
    numbers: list[int],
    *,
    session_id: str,
    acker: dict[str, str] | None,
    broker_request: Callable[[dict], dict],
) -> tuple[list[int], list[int]]:
    """Write one ``acked`` row per raise row behind each number. Returns
    ``(acked, failed)``; a number is acked only when every row behind it was."""
    acked: list[int] = []
    failed: list[int] = []
    for number in numbers:
        ok = True
        for key, row in digest[number].items():
            event = {
                "v": escalation_ledger.SCHEMA_VERSION,
                "ts": None,  # the broker stamps ts/id; nobody here can backdate
                "skill": str(row.get("skill") or ""),
                "matter_id": row.get("matter_id"),
                "item_key": key,
                "event": "acked",
                "attempt": int(row.get("attempt") or 0),
                "token": row.get("token"),
                "session_id": session_id,
            }
            if acker is not None:
                event["acked_by"] = acker
            try:
                response = broker_request({"action": "escalation_event_append", "event": event})
            except Exception as exc:  # noqa: BLE001 — one failed row must not lose the rest
                logger.warning("hermes-smd-escalation: reply ack append failed (%s)", exc)
                response = None
            if not (isinstance(response, dict) and response.get("ok")):
                logger.warning("hermes-smd-escalation: reply ack refused (%s)", response)
                ok = False
        (acked if ok else failed).append(number)
    return acked, failed


__all__ = [
    "ack_numbers",
    "body_of",
    "digests",
    "message_ref",
    "one_snooze",
    "read_lines",
    "refusal",
    "thread_has_digest",
]
