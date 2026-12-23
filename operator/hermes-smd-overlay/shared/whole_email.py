"""One email, one reply: once the firm's workspace has an email, the seat's own turn sends nothing (2026-12-22).

THE MISS. A firm email asked for a document AND for something on the file ("draft the brief and move the
adjuster letters into a folder"). The document went to the firm's workspace at intake
(``workspace_broker/job_intake.py``), and the seat's turn was told to "answer anything else the email asked":
so the attorney could get two messages, the seat's and the workspace lead's. A second email, a kind of work
with no job, kept the seat's turn reading the matter's documents for 26 minutes; the no-reply hand-over
(``shared.no_reply_handover``) waits for a turn to END, so nothing reached the workspace while it read.

WHAT THIS HOLDS, in code, per email turn, keyed by the email that opened the turn (``shared.inbound``
``turn_prompt_id``: turns of different emails interleave on a seat, so never by order):

* **With the workspace.** Set when a lane's submit answers handed with ``whole_email`` (the seat's switch,
  ``handover_options: [whole_email]`` in its lane-proofs.yaml, read by the broker), or when the bound below
  hands the email over. From then on a send to the email's own sender (a reply into its thread, or a message
  naming the sender) and every code-running tool is refused, and the turn's closing text is not sent to the
  person: it goes on the email's hand-over row as the seat's note (``seat_note``), which the workspace lead reads
  before it writes the one reply. A send to anyone else (forward a letter to an adjuster, tell a colleague) runs
  as today: the lead answers only the sender. A send whose recipients cannot be told runs as today, logged.
* **Reads closed.** :data:`READS_BEFORE_HANDOVER` reads of outside-authored text (``shared.fenced_reads``, the
  inbound fence's set: a matter document, an attachment, a letter, an email) since the turn's last act for the
  firm (a write on its systems or work, ``shared.own_state_writes``, or a send to someone else; the Operator's
  own to-do list, scratch files and memory do not count), with no reply sent: an email not yet with the
  workspace is
  offered to it through the same call the no-reply check makes (``shared.smd_owed.hand_over_no_reply``),
  without waiting for the turn to end. The broker opens that row only on a seat whose switch is on; refused,
  the email is never offered again from here and nothing is refused. Handed (or already with the workspace),
  further content reads are refused.

What is NEVER refused here, at any count: a write of any class (moving or copying files on the matter, filing
an email or an attachment, a served document's capture, a memo, a task, a calendar entry, invoice intake), a
lane submit, a metadata read, a send to someone other than the sender. The workspace lead has no tool for
those acts (``workrunner_adapters/row_tools.py``), so they stay the seat's. After :data:`REFUSALS_BEFORE_ALL`
refusals in one email's turn, the cut-off's own classes (outside-text reads, replies to the sender, code) are
all refused with :data:`ALL_REFUSAL`, so a model that keeps calling ends its turn; its acts on the file still run.

An act the trust gate withheld for the firm's go-ahead (a "Shall I ...?" read-back, ``pending_acts``) is never
sent to the person while the email is held: every owed-act delivery passes :func:`hold_owed_act`, and the act
goes in the note as not done (:data:`OWED_ACT_NOTE`), for the lead to say so without asking anything.

The bound's offer runs on a worker. While it is in flight a reply to the sender is refused as if handed, and the
turn's end waits for it (at most the broker call's own ceiling, :func:`_offer_wait`) before it decides between sending the text and keeping it
as the note; an email already answered is never offered, so the bound opens no row beside a sent reply.

The lead's reply waits for this turn's end: the broker marks the row's seat turn open when it hands the email
over under the option, and the turn's end (:func:`keep_as_note`, or :func:`end_of_turn` when no text came)
clears it (``workspace_broker/seat_note.py``, bounded by its ``TURN_LIMIT``).

Not held here: a gateway restart mid-turn loses this record (the row's open mark then waits out the bound; a
resumed turn's reply could go out beside the lead's, or have the lead's refused). A reply to an earlier message
of the same conversation is not told from a reply to another email, so it runs as before. The look-into line a
model may send before any hand-over is unchanged.

Memory only, bounded, thread-safe; ids and counts, never bodies. A pre_tool_call refusal makes no socket call
(a slow policy hook fails closed in Hermes); the one broker call runs on a worker.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass
from email.utils import parseaddr
from typing import Any

from shared import (
    answered_messages,
    fenced_reads,
    hook_worker,
    inbound,
    outbound_recipient,
    own_state_writes,
)
from shared.action_classes import ActionClass, BannedToolError, classify_tool

logger = logging.getLogger(__name__)

#: Matter-content reads in one email's turn, since its last write and with nothing sent, after which code
#: hands the email to the workspace (the Captain's number, 2026-12-22, from a 30-day count of the seat's
#: email turns: the most a turn that ended well read was 23). The one home of the number.
READS_BEFORE_HANDOVER = 25
#: Refusals in one email's turn after which every read, reply and code call is refused (never an act).
REFUSALS_BEFORE_ALL = 2
_MAX = 512

#: What a lane's submit tells the model when the whole email is the workspace's (``demand.handed``).
INSTRUCTION = (
    "The firm's workspace has this email's document work and sends the one reply. Send the sender no reply. Read "
    "no more matter documents than an act below needs. Do now any act the email asks that files, moves or copies "
    "what is already on hand, a served document's capture, or a message it asks you to send to someone else. End "
    "with a short note of what you did or found: it goes to the workspace, not the sender."
)
READ_REFUSAL = (
    "Refused: the firm's workspace now has this email and reads the matter's documents. Do any filing, moving or "
    "copying it asks from what you already have, send no reply, then end with a note of what you did."
)
SEND_REFUSAL = (
    "Refused: the firm's workspace now has this email and sends its one reply to the sender. Send the sender "
    "nothing and run no code; do any filing, moving or copying it asks, then end with a note of what you did."
)
#: The note's line for an act the trust gate withheld for the firm's go-ahead (``{act}``: its read-back).
OWED_ACT_NOTE = (
    "Not done: this act needs the firm's go-ahead first, and nobody was asked for it on this email. Say it was "
    "not done; ask nothing. The act: {act}"
)
ALL_REFUSAL = (
    "Refused: end the turn now. Do any filing, moving or copying the email asks first; read and send nothing "
    "more, then end with a note of what you did."
)


@dataclass
class _Email:
    with_workspace: bool = False
    reads: int = 0
    reads_closed: bool = False
    offered: bool = False
    sent: bool = False
    refusals: int = 0
    offering: threading.Event | None = None  # set when the bound's offer is answered
    owed: str = ""  # the note's line for a withheld act
    noted: bool = False  # the turn's note went to the row


_LOCK = threading.Lock()
_EMAILS: OrderedDict[str, _Email] = OrderedDict()
#: The bound's broker call, off the hook (``post_tool_call`` is a bounded hook in Hermes).
_WORKER = hook_worker.HookWorker("smd-whole-email")


def _get(email_id: str, *, create: bool = False) -> _Email | None:
    """Under ``_LOCK``: the email's record, made when ``create``."""
    rec = _EMAILS.get(email_id)
    if rec is None and create and email_id:
        rec = _EMAILS[email_id] = _Email()
        while len(_EMAILS) > _MAX:
            _EMAILS.popitem(last=False)
    if rec is not None:
        _EMAILS.move_to_end(email_id)
    return rec


def note_handed(email_id: str) -> bool:
    """A lane's submit answered handed with ``whole_email``: email ``email_id`` is the workspace's. True when
    noted; False with no id (the email cannot be held, and the lane answers as before)."""
    mid = str(email_id or "").strip()
    if not mid:
        return False
    with _LOCK:
        rec = _get(mid, create=True)
        if rec is not None:
            rec.with_workspace = True
    answered_messages.note(mid)  # the seat's own end-of-turn text and alarms read it as answered
    return True


def with_workspace(email_id: str) -> bool:
    with _LOCK:
        rec = _get(str(email_id or ""))
        return rec is not None and rec.with_workspace


def _class(tool_name: str) -> ActionClass | None:
    """The tool's action class; None for a banned or unclassifiable one (the trust gate refuses those)."""
    try:
        return classify_tool(tool_name).action_class
    except Exception:  # noqa: BLE001 - not a class this module acts on
        return None


_SEND_CLASSES = frozenset(
    {
        ActionClass.EXTERNAL_SEND,
        ActionClass.EXTERNAL_SEND_INTERNAL,
        ActionClass.EXTERNAL_SEND_CLIENT,
        ActionClass.EXTERNAL_SEND_VENDOR,
        ActionClass.EXTERNAL_SEND_AS_STAFF,
    }
)


def is_send(tool_name: str, sends: frozenset[str] = frozenset()) -> bool:
    """A send-shaped tool: one in ``sends`` (the reply plugin's drafts and bound reply), or anything the registry
    classes as a send. A banned send is still an attempt to send; an unclassifiable name is not a known send."""
    if tool_name in sends:
        return True
    try:
        return classify_tool(tool_name).action_class in _SEND_CLASSES
    except BannedToolError:
        return True
    except Exception:  # noqa: BLE001 - an unclassifiable name is not a known send
        return False


#: What a call is to this module. READ: outside-authored text. REPLY: a send to the email's own sender or into
#: its thread. CODE: code execution. ACT: an act on the file or a send to someone else. "": anything else.
READ, REPLY, CODE, ACT = "read", "reply", "code", "act"


def _reaches_sender(tool_name: str, args: Any, sid: str) -> bool | None:
    """Whether a send reaches this turn's email's sender. Recipients come from the one resolver the trust gate's
    send rules use (``shared.outbound_recipient``): a direct send's to/cc/bcc, a draft's, a sent draft's
    recorded ones. A send that resolver does not handle is the reply-to-sender family (its recipient is the
    inbound sender, ``outbound_recipient``'s module note): it reaches the sender when it names this email or no
    message at all. None when it cannot be told (logged; the caller lets it run)."""
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid) if sid else None
    sender = parseaddr(str(getattr(origin, "sender_address", "") or ""))[1].strip().lower()
    if tool_name in outbound_recipient.CLASSIFIED_SEND_TOOLS:
        found = outbound_recipient.send_recipients(tool_name, args, sid)
    elif tool_name in outbound_recipient.DRAFT_RECORD_TOOLS:
        found = outbound_recipient.extract_send_recipients(args) or None
    else:
        named = str(args.get("message_id") or "") if isinstance(args, dict) else ""
        mail = str(getattr(origin, "message_id", "") or "")
        return True if not named or named == mail else None
    if not found or not sender:
        return None
    return sender in found


def _kind(tool_name: str, args: Any, sid: str, *, is_send: bool) -> str:
    """The call's kind (above). An unclassifiable name is "" (the trust gate refuses those)."""
    if fenced_reads.returns_outside_text(tool_name):
        return READ
    if is_send:
        reaches = _reaches_sender(tool_name, args, sid)
        if reaches is None:
            logger.info(
                "whole_email: %s names no recipient this can tell; it runs as before", tool_name
            )
        return REPLY if reaches else ACT
    if _class(tool_name) is ActionClass.CODE_EXECUTION:
        return CODE
    return ACT if own_state_writes.acts_for_the_firm(tool_name) else ""


def refusal(
    tool_name: Any, session_id: Any = None, *, is_send: bool, args: Any = None
) -> str | None:
    """``pre_tool_call``: the refusal for this call, or None. Memory only. Never raises. Only a read of outside
    text, a reply to the sender and code are ever refused; an act on the file never is (the module)."""
    try:
        name = str(tool_name or "")
        sid = inbound.turn_session(session_id)
        email = inbound.SESSION_INBOUND_ORIGIN.turn_prompt_id(sid) if sid else ""
        with _LOCK:
            rec = _get(email) if email else None
            if rec is None:
                return None
        kind = _kind(name, args, sid, is_send=is_send)
        if kind not in (READ, REPLY, CODE):
            return None
        with _LOCK:
            handing = rec.offering is not None and not rec.offering.is_set()
            if rec.refusals >= REFUSALS_BEFORE_ALL:
                message = ALL_REFUSAL
            elif (rec.with_workspace or handing) and kind in (REPLY, CODE):
                message = SEND_REFUSAL
            elif rec.reads_closed and kind == READ:
                message = READ_REFUSAL
            else:
                return None
            rec.refusals += 1
        logger.info("whole_email: refused %s for %s (%s)", name, email[-16:], message[:24])
        return message
    except Exception:  # noqa: BLE001 - a hook never raises; nothing refused
        logger.warning("whole_email: refusal check failed; not refusing", exc_info=True)
        return None


def observe(call: Any, *, is_send: bool) -> None:
    """``post_tool_call`` (``call``: the hook's own arguments, ``tool_name``, ``session_id``, ``args``,
    ``status``): count the turn's outside-text reads since its last act, note a reply, and at
    :data:`READS_BEFORE_HANDOVER` close reads or offer the email to the workspace. A call a hook refused
    (Hermes fires this hook for it with ``status`` ``blocked``) did nothing and is not counted. Never raises."""
    try:
        if not isinstance(call, dict) or call.get("status") == "blocked":
            return
        name, args = str(call.get("tool_name") or ""), call.get("args")
        sid = inbound.turn_session(call.get("session_id"))
        email = inbound.SESSION_INBOUND_ORIGIN.turn_prompt_id(sid) if sid else ""
        if not email:
            return
        kind = _kind(name, args, sid, is_send=is_send)
        with _LOCK:
            rec = _get(email, create=kind in (READ, REPLY, ACT))
            if rec is None:
                return
            rec.sent = rec.sent or kind == REPLY
            rec.reads = 0 if kind == ACT else rec.reads + (1 if kind == READ else 0)
            if rec.reads < READS_BEFORE_HANDOVER or rec.reads_closed:
                return
            if rec.with_workspace:
                rec.reads_closed = True
                return
            if rec.offered or rec.sent or answered_messages.answered(email):
                return
            rec.offered = True  # asked once; a refusal is never asked again
            rec.offering = asked = threading.Event()
        if not _offer(email, sid):
            asked.set()
    except Exception:  # noqa: BLE001 - observation only
        logger.warning("whole_email: observing a tool call failed", exc_info=True)


def _offer_wait() -> float:
    """The longest the turn's end waits for the bound's offer: the broker call's own ceiling, with a margin."""
    from shared import smd_owed

    return float(smd_owed.TIMEOUT_SECONDS) + 2.0


def _offer(email: str, sid: str) -> bool:
    """Offer the email to the workspace, off the hook, when it is a listed request of a person and the session
    is not the opposing-response review (which reads at length by its contract, ``shared.read_volume``). True
    when the offer was put on the worker (it sets the record's ``offering`` when answered)."""
    from shared import matter_gate, read_volume, request_index

    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid)
    ref = str(getattr(origin, "internet_message_id", "") or "")
    if origin is None or not ref or read_volume.is_review(sid):
        return False
    try:
        listed = request_index.read_request(origin.message_id, ref) is not None
    except Exception:  # noqa: BLE001 - could not look: left to the no-reply check at the turn's end
        listed = False
    if listed:
        _WORKER.submit(_hand_over, email, ref, matter_gate.matter_ref_for(sid))
    return listed


def _hand_over(email: str, ref: str, matter: str | None) -> None:
    from shared import smd_owed

    try:
        with _LOCK:
            rec = _get(email)
            replied = rec is not None and rec.sent
        if replied or answered_messages.answered(email):
            logger.info(
                "whole_email: %s was answered before the bound's offer; not offered", ref[-16:]
            )
            return
        if not smd_owed.hand_over_no_reply(ref, matter=matter, at_bound=True):
            logger.info(
                "whole_email: the read bound did not hand %s over; nothing refused", ref[-16:]
            )
            return
        with _LOCK:
            rec = _get(email, create=True)
            if rec is not None:
                rec.with_workspace = rec.reads_closed = True
        answered_messages.note(email)
        logger.warning("whole_email: %s read past the bound; handed to the workspace", ref[-16:])
    finally:
        with _LOCK:
            rec = _get(email)
            if rec is not None and rec.offering is not None:
                rec.offering.set()


def _settled(email: str) -> bool:
    """Wait (at most :func:`_offer_wait`) for an offer of ``email`` still in flight; then whether the email is
    the workspace's."""
    with _LOCK:
        rec = _get(email)
        asked = rec.offering if rec is not None else None
    if asked is not None and not asked.wait(_offer_wait()):
        logger.warning("whole_email: the bound's offer of %s did not answer in time", email[-16:])
    return with_workspace(email)


def hold_owed_act(origin: Any, readback: str) -> bool:
    """Every owed-act delivery: True when the turn's email is the workspace's, so the withheld act's read-back is
    not sent to the person; the act goes in the email's note as not done (:data:`OWED_ACT_NOTE`), now when the
    turn's note has already gone, else with it. Never raises."""
    email = str(getattr(origin, "message_id", "") or "")
    line = str(readback or "").strip()
    if not email or not line or not _settled(email):
        return False
    try:
        note = OWED_ACT_NOTE.format(act=line)
        with _LOCK:
            rec = _get(email, create=True)
            if rec is None or note in rec.owed:
                return True
            rec.owed = f"{rec.owed}\n\n{note}".strip()
            late = rec.noted
        if late:
            _note(origin, note)
    except Exception:  # noqa: BLE001 - held whatever the note did
        logger.warning("whole_email: noting a withheld act failed", exc_info=True)
    return True


def _note(origin: Any, text: str) -> None:
    from shared import smd_owed

    ref = str(getattr(origin, "internet_message_id", "") or "")
    if not smd_owed.seat_note(ref, text):
        logger.warning("whole_email: the seat's note for %s did not reach its row", ref[-16:])


def keep_as_note(origin: Any, text: str) -> bool:
    """End of turn: True when the turn's email is the workspace's, so its closing text is not sent; the text
    (already scrubbed by the caller) goes on the email's hand-over row as the seat's note, with any withheld act
    (:func:`hold_owed_act`). The broker is told even with no text: the turn is over, so the lead's reply no longer
    waits on it (``seat_note.keep``). An offer of the bound's still in flight is waited for first. Never raises."""
    email = str(getattr(origin, "message_id", "") or "")
    if not email or not _settled(email):
        return False
    try:
        with _LOCK:
            rec = _get(email, create=True)
            owed = rec.owed if rec is not None else ""
            if rec is not None:
                rec.noted = True
        _note(origin, "\n\n".join(part for part in (str(text or "").strip(), owed) if part))
    except Exception:  # noqa: BLE001 - the email is the workspace's whatever the note did
        logger.warning("whole_email: keeping the closing text as a note failed", exc_info=True)
    return True


def end_of_turn(origin: Any) -> None:
    """The session ended: when the email is the workspace's and no note went yet (no closing text came), send
    the row what there is (a withheld act, or nothing), so the lead's reply stops waiting. Never raises."""
    email = str(getattr(origin, "message_id", "") or "")
    with _LOCK:
        rec = _get(email) if email else None
        due = rec is not None and not rec.noted and (rec.with_workspace or rec.offering is not None)
    if due:
        keep_as_note(origin, "")


def _reset_for_tests() -> None:
    with _LOCK:
        _EMAILS.clear()


__all__ = [
    "ALL_REFUSAL",
    "INSTRUCTION",
    "OWED_ACT_NOTE",
    "READS_BEFORE_HANDOVER",
    "READ_REFUSAL",
    "ACT",
    "CODE",
    "READ",
    "REPLY",
    "REFUSALS_BEFORE_ALL",
    "SEND_REFUSAL",
    "end_of_turn",
    "hold_owed_act",
    "is_send",
    "keep_as_note",
    "note_handed",
    "observe",
    "refusal",
    "with_workspace",
]
