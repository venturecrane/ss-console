"""Record work SMD owes a firm person, through the broker (owner's ruling, 2026-11-19).

A question left out of a reply (the help guide's ``not_in_guide``) is answered only
if SMD is certain to learn of it. The broker writes the record in its own database in the
same call (``workspace_broker/smd_owed.py``, verb ``smd_owed_record``), and the
hourly triage lists it until SMD closes it. :func:`record` is True only when the
broker said it was written; on False the caller has the whole email
handed over (``shared.silence.HAND_OVER``).

Never raises.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any

from shared import act_broker, broker_socket

logger = logging.getLogger(__name__)

_SOCKET_ENV = act_broker.SOCKET_ENV  # the overlay's one home for the name
_TIMEOUT_SECONDS = 10
VERB = "smd_owed_record"
KIND_HELP = "help_question"
KIND_RULE = "rule_stated"  # rules_by_hand, the stopgap of 2026-11-20
#: A confirmed own rule the seat could not record (rule confirmation by reply).
KIND_NOT_RECORDED = "rule_not_recorded"
#: A stated rule the seat could not record as stated (rules_by_hand, 2026-12-08). It pages SMD.
KIND_RULE_UNRECORDED = "rule_stated_unrecorded"
#: What leads the ``request_ref`` of a stated rule said in a chat, which has no email: the chat's session follows
#: (``workspace_broker/email_ref.py`` ``CHAT_REF``).
CHAT_REF = "session:"
#: A reply that did not give the person what they asked (stamped ``could_not``).
KIND_NOT_FULFILLED = "reply_not_fulfilled"
#: Codes of a ``KIND_NOT_FULFILLED`` item: an act agreed to and not done, and one that may or may not have been.
ACT_NOT_DONE = "act_not_done"
ACT_OUTCOME_UNKNOWN = "act_outcome_unknown"
#: A request with no reply and no job at the no-reply alarm, handed to the firm's workspace.
KIND_NO_REPLY = "request_no_reply"
#: An email its turn left to someone else (``hand_over_email``): the broker's row is the one holder of its reply.
KIND_HANDED = "email_handed"
#: The seat's own turn's closing text on an email the workspace has (``shared.whole_email``).
KIND_SEAT_NOTE = "seat_note"
#: The seat holds an email for the workspace: its row marks the seat's turn open (``seat_turn_open``).
KIND_SEAT_TURN = "seat_turn"
#: The seat answered an email the bound offered (``seat_answered``): the row the bound opened is closed.
KIND_SEAT_ANSWERED = "seat_answered"
#: A no-reply hand-over asked by a turn still reading (``workspace_broker/smd_owed.py`` ``record_verb``).
AT_READ_BOUND = "read_bound"


#: An RFC 5322 id, with or without its brackets (the broker's own rule, ``workspace_broker/email_ref.py``).
_MESSAGE_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")


def email_ref(rfc: Any, transport: Any = "") -> str:
    """The one id an email has on the broker's rows: its RFC id in its brackets, or the transport's own id only when
    there is none. Pinned to the broker's by the tests."""
    for given in (rfc, transport):
        bare = str(given or "").strip().strip("<>").strip()
        if _MESSAGE_ID.match(bare):
            return f"<{bare}>"
    return str(transport or "").strip() or str(rfc or "").strip()


def _ids(rfc: Any, transport: Any) -> dict[str, str]:
    """The payload's ids of one email: the one it is keyed on, and the mailbox's own beside it."""
    beside = str(transport or "").strip()
    return {
        "request_ref": email_ref(rfc, beside),
        **({"request_graph_id": beside} if beside else {}),
    }


def _request(payload: dict[str, Any]) -> dict[str, Any]:
    socket_path = os.environ.get(_SOCKET_ENV, "")
    if not socket_path:
        return {"ok": True, "smd_told": False}  # no broker: nothing could be recorded
    raw = broker_socket.request(socket_path, payload, timeout=_TIMEOUT_SECONDS)
    parsed = json.loads(raw.decode("utf-8"))
    return parsed if isinstance(parsed, dict) else {}


def record(
    kind: str, request_ref: Any, detail: str = "", send: Any = None, *, code: str = ""
) -> bool:
    """True only when the broker recorded it. ``send`` replaces the call (tests). ``code``: what the broker keeps of
    a ``KIND_NOT_FULFILLED`` item in place of ``detail``; the ones here are never handed to the workspace."""
    ref = email_ref(request_ref)
    if not ref:
        logger.warning("smd_owed: %s has no request email id, not recorded", kind)
        return False
    try:
        answer = (send or _request)(
            {
                "action": VERB,
                "kind": kind,
                "request_ref": ref,
                "detail": str(detail or "")[:300],
                **({"code": code} if code else {}),
            }
        )
    except Exception:  # noqa: BLE001 - unrecorded means say nothing, never a crash
        logger.warning("smd_owed: %s for %s not recorded", kind, ref[-16:], exc_info=True)
        return False
    told = isinstance(answer, dict) and answer.get("ok") is True and answer.get("smd_told") is True
    if not told:
        logger.warning("smd_owed: the broker did not record %s for %s", kind, ref[-16:])
    return told


def _matter(matter: Any) -> dict[str, Any]:
    """The payload's ``matter`` for a hand-over row: the one matter the Operator's own turn
    settled (``matter_gate.matter_ref_for``, a connector id), or nothing. Never a guess:
    anything but a non-empty id string is no matter. The number is the broker's to leave
    empty: the seat holds the id, and the workspace reads the matter by it."""
    found = matter.strip() if isinstance(matter, str) else ""
    return {"matter": {"id": found, "number": ""}} if found else {}


def owe_reply(
    action_type: str, metadata: Any, send: Any = None, matter: Any = None, rfc: str = ""
) -> bool:
    """A sent reply (``action_type`` ``REPLY_SENT``; any other row owes nothing) that told a firm person the Operator could not do what they
    asked, or that it would look into it
    (``reply_could_not``'s ``could_not`` stamp on the REPLY_SENT row): SMD owes
    the answer, so the broker records it as owed work in the same step, once per
    email (2026-11-25: such a reply wrote no owed item, reached team@ only as a
    request card, and sat 19 hours). The hourly triage lists it, and reminds the
    Captain at two hours, until SMD closes it. True only when the broker said it
    is recorded; False for a reply that owes nothing. ``matter``: the one matter
    the turn settled, carried onto the hand-over row (None when unclear). ``rfc``: the answered email's RFC id,
    which the row is keyed on. Never raises."""
    if action_type != "REPLY_SENT" or not isinstance(metadata, dict):
        return False
    code, ref = metadata.get("could_not"), str(metadata.get("in_reply_to") or "").strip()
    if not isinstance(code, str) or not code or not ref:
        return False
    try:
        from shared.smd_addresses import owed_to

        if not owed_to(metadata.get("recipient")):
            return False  # SMD writing in to the seat is not a firm person waiting (the broker reads the same rule)
        answer = (send or _request)(
            {
                "action": VERB,
                "kind": KIND_NOT_FULFILLED,
                **_ids(rfc, ref),
                "code": code,
                "detail": f"reply stamped {code}",
                **_matter(matter),
            }
        )
    except Exception:  # noqa: BLE001 - the reply is already out; a failed record is logged, never raised
        logger.warning(
            "smd_owed: the waiting reply to %s was not recorded", ref[-16:], exc_info=True
        )
        return False
    told = isinstance(answer, dict) and answer.get("ok") is True and answer.get("smd_told") is True
    if not told:
        logger.warning("smd_owed: the broker did not record the waiting reply to %s", ref[-16:])
    return told


def hand_over_no_reply(
    request_ref: Any,
    send: Any = None,
    matter: Any = None,
    *,
    at_bound: bool = False,
    graph_id: str = "",
) -> bool:
    """Ask the broker to hand a request nothing answered to the firm's workspace
    (``workspace_broker/handover.py``, reason ``no_reply``). True only when the
    broker says its hand-over row is open; anything else (no broker, the reason
    off on this seat, a refusal, a raise) is False, and the caller sends SMD the
    no-reply alarm as before. ``matter``: the one matter the thread's own replies
    named (``request_answers.thread_matters``), or None. ``at_bound``: asked by a
    turn still reading past the whole-email bound (:func:`offer_at_bound`). ``graph_id``: the email's id in the
    mailbox, kept beside the one the row is keyed on. Never raises."""
    return (
        offer_at_bound(request_ref, send, matter) is True
        if at_bound
        else _hand_over(request_ref, send, matter, {}, graph_id) is True
    )


def offer_at_bound(request_ref: Any, send: Any = None, matter: Any = None) -> bool | None:
    """The whole-email bound's offer (``shared.whole_email``), which the broker opens only on a seat whose switch
    is on, marking the email's seat turn open: True handed, False refused, None when the answer was lost (the
    broker may have opened the row: the seat's turn end says how the email ended, ``seat_answered``)."""
    return _hand_over(request_ref, send, matter, {"at": AT_READ_BOUND})


def hand_over_email(
    request_ref: Any, note: str, send: Any = None, matter: Any = None, graph_id: str = ""
) -> bool:
    """This email is someone else's to finish and to answer: its row, with ``note`` on it, whatever other items it has
    (``workspace_broker/email_handed.py``). True only when the broker has both. Never raises."""
    ids = _ids(request_ref, graph_id)
    if not ids["request_ref"]:
        return False
    try:
        answer = (send or _request)(
            {"action": VERB, "kind": KIND_HANDED, **ids, "text": str(note), **_matter(matter)}
        )
    except Exception:  # noqa: BLE001 - asked again at the turn's end, and by the no-reply check
        logger.warning("smd_owed: %s was not handed over", ids["request_ref"][-16:], exc_info=True)
        return False
    return isinstance(answer, dict) and answer.get("ok") is True and answer.get("smd_told") is True


def _hand_over(
    request_ref: Any, send: Any, matter: Any, bound: dict[str, Any], graph_id: str = ""
) -> bool | None:
    ref = email_ref(request_ref)
    if not ref:
        return False
    try:
        answer = (send or _request)(
            {
                "action": VERB,
                "kind": KIND_NO_REPLY,
                **_ids(ref, graph_id),
                **_matter(matter),
                **bound,
            }
        )
    except Exception:  # noqa: BLE001 - not handed over means SMD's alarm goes out, never a crash
        logger.warning(
            "smd_owed: the no-reply request %s was not handed over", ref[-16:], exc_info=True
        )
        return None
    return isinstance(answer, dict) and answer.get("ok") is True and answer.get("handed") is True


def seat_note(request_ref: Any, text: str, send: Any = None) -> bool:
    """The seat's turn on an email the workspace has is over: its closing text, if any, goes on that email's open
    hand-over row (``envelope.seat_notes``, a later text after the first) for the workspace lead's one reply, and
    the row stops waiting on the turn. True only when the broker says the row has it. Never raises."""
    return _seat(KIND_SEAT_NOTE, request_ref, "noted", send, text=str(text))


def seat_turn_open(request_ref: Any, send: Any = None) -> bool:
    """The seat holds email ``request_ref`` for the workspace (a lane's handed answer, ``shared.whole_email``): the
    email's row marks the seat's turn open, so the lead's reply waits for its note. The only way a lane's hand-over
    is marked: the broker never marks one on its own guess. True only when the broker marked it. Never raises."""
    return _seat(KIND_SEAT_TURN, request_ref, "open", send)


def seat_answered(request_ref: Any, send: Any = None) -> bool:
    """The seat answered email ``request_ref`` itself after the bound offered it (the offer refused, unanswered or
    its answer lost): the broker closes the row the bound opened for it, if any, and clears its mark, so the lead
    never sends a second reply. True only when the broker took it. Never raises."""
    return _seat(KIND_SEAT_ANSWERED, request_ref, "ok", send)


def _seat(kind: str, request_ref: Any, key: str, send: Any, **extra: Any) -> bool:
    ref = email_ref(request_ref)
    if not ref:
        return False
    try:
        answer = (send or _request)({"action": VERB, "kind": kind, "request_ref": ref, **extra})
    except Exception:  # noqa: BLE001 - logged, never raised
        logger.warning("smd_owed: %s for %s was not taken", kind, ref[-16:], exc_info=True)
        return False
    return isinstance(answer, dict) and answer.get("ok") is True and answer.get(key) is True


def open_page(send: Any = None) -> dict[str, Any]:
    """The seat's ``smd_owed`` runtime read: every open owed item, every
    delivered drafting job with a served set still owed, with no lookback, and
    each email whose hand-over lately ended, and when (``finished``)
    (broker ``smd_owed_open``). ``unavailable`` when the broker could not be
    read, so the triage never takes "could not look" for "nothing owed"."""
    empty: dict[str, Any] = {"entries": [], "owed_tasks": [], "cursor": None}
    if send is None and not os.environ.get(_SOCKET_ENV, ""):
        return {**empty, "unavailable": True}
    try:
        answer = (send or _request)({"action": "smd_owed_open"})
    except Exception:  # noqa: BLE001 - an unread broker is reported, never empty
        logger.warning("smd_owed: the open read failed", exc_info=True)
        return {**empty, "unavailable": True}
    if not isinstance(answer, dict) or answer.get("ok") is not True:
        return {**empty, "unavailable": True}
    return {
        "entries": [r for r in answer.get("owed") or [] if isinstance(r, dict)],
        "owed_tasks": [r for r in answer.get("owed_tasks") or [] if isinstance(r, dict)],
        "finished": dict(answer.get("finished") or {}),
        "cursor": None,
    }


__all__ = [
    "ACT_NOT_DONE",
    "ACT_OUTCOME_UNKNOWN",
    "CHAT_REF",
    "KIND_HANDED",
    "KIND_HELP",
    "KIND_NOT_FULFILLED",
    "KIND_NO_REPLY",
    "KIND_NOT_RECORDED",
    "KIND_RULE",
    "KIND_RULE_UNRECORDED",
    "KIND_SEAT_ANSWERED",
    "KIND_SEAT_NOTE",
    "KIND_SEAT_TURN",
    "VERB",
    "email_ref",
    "hand_over_email",
    "hand_over_no_reply",
    "offer_at_bound",
    "open_page",
    "owe_reply",
    "record",
    "seat_answered",
    "seat_note",
    "seat_turn_open",
]
