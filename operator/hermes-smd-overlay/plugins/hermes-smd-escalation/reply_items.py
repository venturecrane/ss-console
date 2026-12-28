"""Plain-word replies to a deadline digest: "got it on 1" acks item 1.

THE CHANGE. A digest used to ask the reader to type an ``ACK-XXXXXX`` code per
item. Staff do not do that, and a great case manager would never ask them to.
The digest now numbers its items, and the reader answers in words. What this
module guarantees is that the words resolve to ledger rows DETERMINISTICALLY:

* the digest a reply answers is found by THREAD, never by what the reply says.
  The broker stamped each raise row with the ``thread_ref`` of the message that
  carried it (``shared/digest_reply_ref.py`` is the send-side half), and the
  reply's verified origin carries the same thread id;
* the numbers are read by :func:`parse_reply_items`, a pure function over the
  reader's OWN words (``InboundOrigin.reply_text``, quoted history removed by
  the provider). A reply of "thanks" above a quoted list parses to nothing;
* each number maps to the raise rows the send stamped with it, in code. A group
  number (a per-matter band) maps to every row in the group.

THE MODEL SUPPLIES NOTHING. The tool schema is an empty object. The session,
the sender, the thread, the text, the numbers and the rows all come from the
verified inbound origin and the ledger. The 2026-07-31 incident is why: keying
acks on model-composed identity silenced nothing (86 fired events, 83 distinct
keys). The model's whole job is to call the tool when a rostered person replies
to a deadline email, and to send back ``confirmation_text`` verbatim.

ALL OR NOTHING. A reply naming a number the digest does not carry writes
nothing and asks. So does a reply the parser cannot read, and a thread holding
more than one digest. "All except 2" acks every item but 2 (the parser reads
holds: ``parse_reply_verdicts``). Ambiguity is asked, never guessed: a wrong ack silences a
real deadline, and a question costs one more email.

WHAT AN ACK DOES is unchanged: it quiets an item until the snooze lapses. The
acked row goes through the broker's existing ``escalation_event_append`` verb
exactly as the legacy ``ack_token`` path writes it (which stays, so codes
already in inboxes keep working), with ``acked_by`` from the same
verified-sender resolution (ss#2152).

WHAT A COMPLETION DOES (2026-10-01): "done with 1", "1 is done", "close 1"
closes the task in Smokeball, in the same turn, when the digest's send raised
that line as closable (a casework ``proposed complete`` row on the thread).
:mod:`.digest_reply` decides per number what closes, what quiets, and what is
asked about; the words come from :func:`parse_reply_verdicts`'s ``complete`` and
``uncertain`` sets, clause-level and conservative (a completion word beside a
hold or future word closes nothing).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

from shared import escalation_ledger, inbound, sent_lines
from shared.digest_reply_ref import RAISE_EVENTS, valid_digest_number, valid_snooze_days

from .reply_parse import parse_reply_items, parse_reply_verdicts, selection

logger = logging.getLogger(__name__)

STATUS_ACKED = "acked"
NO_VERIFIED_REPLY = "no_verified_reply"
AUTO_REPLY = "auto_reply"
NOT_ROSTERED = "not_rostered"
NOT_A_DIGEST_REPLY = "not_a_digest_reply"
AMBIGUOUS_THREAD = "ambiguous_thread"
NOTHING_PARSED = "nothing_parsed"
UNKNOWN_NUMBERS = "unknown_numbers"
NOT_RECORDED = "not_recorded"
#: The reader said none of the lines, or only which to leave: nothing is written or asked.
LEFT_AS_IS = "left_as_is"
LEFT_EVERYTHING = "Got it. Leaving everything as it is."

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}

DESCRIPTION = (
    "Record a person's plain-word reply to a deadline email (for example 'got it "
    "on 1', '1 and 3', 'all'). Takes NO arguments: the reply, its sender, the "
    "email it answers and the numbered items are all read from the verified "
    "inbound message and the ledger, and the numbers are matched to items in "
    "code. Call it once when a rostered person replies to a [Deadlines] email "
    "without an ACK- code, then send the returned confirmation_text back to them "
    "verbatim (send nothing when it is empty). Nothing is recorded unless every "
    "number in the reply is on that email's list."
)

# ---------------------------------------------------------------------------
# Rendering the reply (code, never the model)
# ---------------------------------------------------------------------------


def _join(numbers: list[int], conjunction: str = "and") -> str:
    parts = [str(n) for n in numbers]
    if len(parts) <= 1:
        return "".join(parts)
    return f"{', '.join(parts[:-1])} {conjunction} {parts[-1]}"


def _span(numbers: list[int]) -> str:
    if len(numbers) == 1:
        return f"The only number was {numbers[0]}."
    if numbers == list(range(numbers[0], numbers[-1] + 1)):
        return f"The numbers were {numbers[0]} to {numbers[-1]}."
    return f"The numbers were {_join(numbers)}."


def render_confirmation(
    status: str,
    *,
    acked: list[int] | None = None,
    still_open: list[int] | None = None,
    failed: list[int] | None = None,
    unknown: list[int] | None = None,
    valid: list[int] | None = None,
    all_selected: bool = False,
    snooze_days: int | None = None,
    names: dict[int, str] | None = None,
    left: list[int] | None = None,
) -> str:
    """The sentence the seat sends back. Empty means send nothing: an auto-reply,
    an unverified sender and a sender off the roster get no answer at all.
    ``snooze_days`` comes off the raise rows (the skill's own interval); without
    one the sentence says "for now" rather than invent a number.

    ``names`` maps a number to the label its line carried in the digest the
    reply answers (:mod:`shared.sent_lines`), so the sentence says what went
    quiet: "Got it: 1 (2026-PI-101 Chen: Send preservation letter, Mon Sep 21,
    2026) is quiet for 7 days." A number with no label renders bare."""
    acked = acked or []
    still_open = still_open or []
    names = names or {}
    if status == STATUS_ACKED:
        if valid_snooze_days(snooze_days):
            period = f"for {snooze_days} day" + ("" if snooze_days == 1 else "s")
        else:
            period = "for now"
        named = any(n in names for n in acked)
        if all_selected and len(acked) > 1 and not failed and not named:
            text = f"Got it: all {len(acked)} are quiet {period}."
        else:
            verb = "is" if len(acked) == 1 else "are"
            text = f"Got it: {sent_lines.name_numbers(acked, names)} {verb} quiet {period}."
        if still_open:
            text += f" Still open: {sent_lines.name_numbers(still_open, names)}."
        if failed:
            pronoun = "it" if len(failed) == 1 else "them"
            text += (
                f" I couldn't record {sent_lines.name_numbers(failed, names)} just now; "
                f"please send {pronoun} again."
            )
        return text
    if status == LEFT_AS_IS:
        if not left:
            return LEFT_EVERYTHING
        tail = "as it is" if len(left) == 1 else "as they are"
        return f"Got it. Leaving {sent_lines.name_numbers(left, names)} {tail}."
    if status == NOTHING_PARSED:
        return "I couldn't tell which of the numbered lines you have, so nothing has changed yet."
    if status == UNKNOWN_NUMBERS:
        return f"I don't see {_join(unknown or [], 'or')} on that list. {_span(valid or [])}"
    if status == NOT_A_DIGEST_REPLY:
        return "I couldn't tell which list you're answering. Reply directly to the deadline email."
    if status == AMBIGUOUS_THREAD:
        return (
            "I couldn't tell which list you're answering. Reply directly to the most "
            "recent deadline email."
        )
    if status == NOT_RECORDED:
        return (
            "I couldn't record that just now, so nothing was marked. Please send the numbers again."
        )
    return ""


def _result(
    status: str, *, acked=None, still_open=None, session_id: str = "", **render: Any
) -> str:
    acked = sorted(acked or [])
    still_open = sorted(still_open or [])
    text = render_confirmation(status, acked=acked, still_open=still_open, **render)
    sent_lines.seed_provenance(session_id, text, render.get("names") or {})
    return json.dumps(
        {
            "status": status,
            "acked": acked,
            "still_open": still_open,
            "confirmation_text": text,
        },
        ensure_ascii=False,
    )


# ---------------------------------------------------------------------------
# The digest a thread carries (ledger read)
# ---------------------------------------------------------------------------


def _digest_rows(events: list[dict], thread_ref: str) -> dict[int, dict[str, dict]]:
    """``{n: {item_key: raise_row}}`` for the numbered raises on this thread."""
    rows: dict[int, dict[str, dict]] = {}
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
            rows.setdefault(number, {})[key] = event
    return rows


def _dispatch_refs(events: list[dict], thread_ref: str) -> set[object]:
    return {
        event.get("dispatch_ref")
        for event in events
        if event.get("event") in RAISE_EVENTS
        and event.get("thread_ref") == thread_ref
        and valid_digest_number(event.get("n"))
    }


def render_unknown(unknown: list[int], valid: list[int]) -> str:
    """The refusal for a number the digest does not carry (nothing written)."""
    return _result(UNKNOWN_NUMBERS, unknown=unknown, valid=valid)


def one_snooze(digest: dict[int, dict[str, dict]], numbers: list[int]) -> int | None:
    return _one_snooze(digest, numbers)


def _one_snooze(digest: dict[int, dict[str, dict]], numbers: list[int]) -> int | None:
    """The ack snooze every acked row agrees on, or ``None``. Rows that carry
    none, or disagree, get "for now": the sentence never states a period one of
    the acked items does not have."""
    values = {row.get("snooze_days") for n in numbers for row in digest[n].values()}
    if len(values) != 1:
        return None
    value = values.pop()
    return value if valid_snooze_days(value) else None


def _quiet(state: escalation_ledger.ItemState | None) -> bool:
    return state is not None and (state.acked or state.resolved or state.handed_off)


# ---------------------------------------------------------------------------
# The tool
# ---------------------------------------------------------------------------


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


def parse_of(origin: Any, valid: list[int], *, asked_done: bool = False) -> dict[str, Any]:
    """:func:`parse_reply_verdicts` of a verified reply to a list carrying ``valid``."""
    text, sender = getattr(origin, "reply_text", ""), getattr(origin, "sender_address", "")
    return parse_reply_verdicts(text, valid=valid, sender=sender, asked_done=asked_done)


def _left(
    verdicts: dict, valid: list[int], open_now: list[int], dispatch_ref: Any, session_id: str
) -> str:
    """The answer when no line was chosen: what is left alone, or the question. Writes nothing."""
    left = [] if verdicts["conflict"] else sorted(verdicts["hold"] | verdicts["doubted"])
    if set(left) - set(valid):
        return _result(UNKNOWN_NUMBERS, unknown=sorted(set(left) - set(valid)), valid=valid)
    if not left and not verdicts["none"]:
        return _result(NOTHING_PARSED, still_open=open_now)
    names = sent_lines.labels(dispatch_ref)
    return _result(LEFT_AS_IS, still_open=open_now, left=left, names=names, session_id=session_id)


def thread_has_digest(ledger_path: str, thread_ref: str) -> bool:
    """Whether a thread carries a numbered deadline digest (``fired``/``chased``
    rows). ``reply_verdicts`` asks this BEFORE reading the casework ledger: a
    digest thread now also holds casework raises (the lines a person may say
    are done), and a bare "1" on it must quiet, never close."""
    if not thread_ref:
        return False
    try:
        return bool(_digest_rows(escalation_ledger.read_ledger(ledger_path), thread_ref))
    except Exception:  # noqa: BLE001 — an unreadable ledger is not a digest
        return False


def escalation_reply_ack(
    *,
    session_id: str,
    load_config: Callable[[], Any],
    verified_acker: Callable[[str], dict[str, str] | None],
    broker_request: Callable[[dict], dict],
    ledger_path: str,
    casework_ledger_path: str | None = None,
    casework_append: Callable[[dict], Any] | None = None,
    acts: Any = None,
) -> str:
    """Resolve this turn's verified reply to its digest and act on what it says.

    Every input is injected by the plugin; nothing comes from the model.
    An acknowledgement ("got it on 1", a bare number) quiets the item for the
    snooze window. A completion ("done with 1") closes the task in Smokeball
    when the digest raised that line as closable (``digest_reply``). Returns
    ``{status, acked, still_open, confirmation_text}`` as JSON, or the
    ``writes_queued`` shape while queued task writes run."""
    from . import digest_reply

    second = digest_reply.second_call(session_id, acts) if session_id else None
    if second is not None:
        return second
    origin = inbound.SESSION_INBOUND_ORIGIN.get(session_id) if session_id else None
    if origin is None or not getattr(origin, "sender_address", ""):
        return _result(NO_VERIFIED_REPLY)
    if getattr(origin, "auto_submitted", False) is True:
        return _result(AUTO_REPLY)
    try:
        rostered = bool(load_config().sender_on_roster(origin.sender_address))
    except Exception:  # noqa: BLE001 — an unreadable roster authorizes nobody
        logger.warning("hermes-smd-escalation: roster unreadable for a digest reply")
        rostered = False
    if not rostered:
        return _result(NOT_ROSTERED)

    thread_ref = getattr(origin, "conversation_id", "") or ""
    events = escalation_ledger.read_ledger(ledger_path) if thread_ref else []
    digest = _digest_rows(events, thread_ref) if thread_ref else {}
    if not digest:
        return _result(NOT_A_DIGEST_REPLY)
    if len(_dispatch_refs(events, thread_ref)) > 1:
        return _result(AMBIGUOUS_THREAD)

    states = escalation_ledger.derive_state(events)
    valid = sorted(digest)
    open_now = [n for n in valid if not all(_quiet(states.get(k)) for k in digest[n])]
    asked_done = digest_reply.asked_which_are_done(origin)
    verdicts = parse_of(origin, valid, asked_done=asked_done)
    # The one dispatch this thread's rows carry (two were refused above).
    dispatch_ref = next(iter(_dispatch_refs(events, thread_ref)), None)
    if (
        verdicts["complete"]
        or verdicts["uncertain"]
        or verdicts["all_complete"]
        or verdicts["bare_complete"]
    ):
        # The person said something is finished: the completion path decides
        # per number what closes, what quiets, and what is asked about.
        return digest_reply.handle(
            session_id=session_id,
            verdicts=verdicts,
            digest=digest,
            states=states,
            valid=valid,
            open_now=open_now,
            thread_ref=thread_ref,
            dispatch_ref=dispatch_ref,
            acker=verified_acker(session_id),
            broker_request=broker_request,
            casework_ledger_path=casework_ledger_path,
            casework_append=casework_append,
            acts=acts,
        )
    parsed = selection(verdicts)
    held = parsed.get("except", [])
    selected = [n for n in valid if n not in held] if parsed["all"] else parsed["numbers"]
    unknown = [n for n in [*selected, *held] if n not in digest]
    if not selected and not unknown:
        return _left(verdicts, valid, open_now, dispatch_ref, session_id)
    if unknown:
        # All or nothing: one number off the list writes no row at all.
        return _result(UNKNOWN_NUMBERS, still_open=open_now, unknown=unknown, valid=valid)

    acker = verified_acker(session_id)
    acked, failed = ack_numbers(
        digest, selected, session_id=session_id, acker=acker, broker_request=broker_request
    )
    if not acked:
        return _result(NOT_RECORDED, still_open=open_now)
    still_open = sorted({n for n in open_now if n not in acked} | set(failed))
    return _result(
        STATUS_ACKED,
        acked=acked,
        still_open=still_open,
        failed=failed,
        all_selected=parsed["all"],
        snooze_days=_one_snooze(digest, acked),
        names=sent_lines.labels(dispatch_ref),
        session_id=session_id,
    )


__all__ = [
    "DESCRIPTION",
    "SCHEMA",
    "ack_numbers",
    "escalation_reply_ack",
    "parse_reply_items",
    "parse_reply_verdicts",
    "render_confirmation",
    "thread_has_digest",
]
