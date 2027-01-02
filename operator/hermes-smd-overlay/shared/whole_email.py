"""One email, one reply: once the firm's workspace has an email, the seat's own turn sends nothing (2026-12-22).

THE MISS. A firm email asked for a document AND for something on the file ("draft the brief and move the
adjuster letters into a folder"). The document went to the firm's workspace at intake
(``workspace_broker/task_intake.py``), and the seat's turn was told to "answer anything else the email asked":
so the attorney could get two messages, the seat's and the workspace lead's. A second email, a kind of work
with no task, kept the seat's turn reading the matter's documents for 26 minutes; the no-reply handed request
(``shared.no_reply_handed``) waits for a turn to END, so nothing reached the workspace while it read.

WHAT THIS HOLDS, in code, per email turn, keyed by the email that opened the turn (``core.gatekeeper.inbound``
``turn_prompt_id``: turns of different emails interleave on a seat, so never by order):

* **With the workspace.** Set when a kind's submit answers handed with ``whole_email`` (the seat's switch,
  ``handed_options: [whole_email]`` in its kind-proofs.yaml, read by the broker), when the bound below
  hands the email over, or when the turn itself does (:func:`hand_over`, on any seat). From then on a send to the email's own sender (a reply into its thread, or a message
  naming the sender) and every code-running tool is refused, and the turn's closing text is not sent to the
  person: it goes on the email's handed request row as the seat's note (``seat_note``), which the workspace lead reads
  before it writes the one reply. A send to anyone else (forward a letter to an adjuster, tell a colleague) runs
  as today: the lead answers only the sender. A send whose recipients cannot be told runs as today, logged,
  except one of the reply family (a reply into the thread, named by message, ``outbound_recipient``'s module
  note): that is a reply to someone in the thread, so it is refused like a reply to the sender.
* **Reads closed.** :data:`READS_BEFORE_HANDED` reads of outside-authored text (``shared.fenced_reads``, the
  inbound fence's set: a matter document, an attachment, a letter, an email) since the turn's last act for the
  firm (a write on its systems or work, ``shared.own_state_writes``, or a send to someone else; Hermes's own
  tools, its scratch files, to-do list and memory, do not count), with no reply sent: an email not yet with the
  workspace is offered to it through the no-reply check's own offer (``shared.smd_owed.offer_at_bound``),
  without waiting for the turn to end. The broker opens that row only on a seat whose switch is on; refused,
  the email is never offered again from here and nothing is refused. Handed (or already with the workspace),
  further content reads are refused.

What is NEVER refused here, at any count: a write of any class (moving or copying files on the matter, filing
an email or an attachment, a served document's capture, a memo, a task, a calendar entry, invoice intake), a
kind of work submit, a metadata read, a send to someone other than the sender. The workspace lead has no tool for
those acts (``document_deliverables/support/row_tools.py``), so they stay the seat's. After :data:`REFUSALS_BEFORE_ALL`
refusals in one email's turn, the cut-off's own classes (outside-text reads, replies to the sender, code) are
all refused with :data:`ALL_REFUSAL`, so a model that keeps calling ends its turn; its acts on the file still run.

An act the trust gate withheld for the firm's go-ahead (asked about with "Should I go ahead?", ``pending_acts``) is never
sent to the person while the email is held: every owed-act delivery passes :func:`hold_owed_act`, and the act
goes in the note as not done (:data:`OWED_ACT_NOTE`) with its read-back line word for word. The pending act is
left as it is: the lead's reply states that it is not done and carries the line, and the attorney's later reply
quoting it completes it through the trust gate's usual confirm path (``rule_confirm.answered_tags`` reads the
newest quoted message; an administrator's yes within the broker row's day, after which the act lapses and is asked again).

THE OPEN MARK, only on the seat's own word. The lead's reply waits while the seat's turn on the email runs
(``workspace_broker/seat_note.py``). The row is marked open only by a call of the seat's that names the email it
holds: :func:`note_handed` (a kind's handed answer, for the turn's own bound email) or the bound's own offer.
Every turn's end clears it: the note (:func:`keep_as_note`), or :func:`end_of_turn`.

The bound's offer runs on this module's own worker, and so does every broker call here, in order: nothing waits
on a broker answer at the turn's end. While the offer is in flight a reply to the sender is refused as if
handed. A turn that ends with the offer still unanswered, or whose offer's answer was lost (the broker may have
opened the row after the seat stopped waiting), is not held: its text goes to the person as today, and at its end
the seat tells the broker how the email ended (:func:`end_of_turn`): answered by the seat, and the broker closes
the row the bound opened for it; or not answered, and the row stays for the lead with its mark cleared. Because
the worker is one queue, that word always reaches the broker after the offer. An email already answered is never
offered.

Not held here: a gateway restart mid-turn loses this record (the row's open mark then waits out the bound, time
and not paid runs: the workspace waits without starting its lead). A reply to an earlier message of the same
conversation is not told from a reply to another email. The look-into line a model may send before any
handed request is unchanged.

Memory only, bounded, thread-safe; ids and counts, never bodies. A pre_tool_call refusal makes no socket call
(a slow policy hook fails closed in Hermes).
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass
from email.utils import parseaddr
from typing import Any

from core.gatekeeper import inbound

from shared import (
    answered_messages,
    fenced_reads,
    hook_worker,
    outbound_recipient,
    own_state_writes,
    silence,
)
from shared.action_classes import ActionClass, BannedToolError, classify_tool

logger = logging.getLogger(__name__)

#: Matter-content reads in one email's turn, since its last write and with nothing sent, after which code
#: hands the email to the workspace (the Captain's number, 2026-12-22, from a 30-day count of the seat's
#: email turns: the most a turn that ended well read was 23). The one home of the number.
READS_BEFORE_HANDED = 25
#: Refusals in one email's turn after which every read, reply and code call is refused (never an act).
REFUSALS_BEFORE_ALL = 2
_MAX = 512

#: What a kind's submit tells the model when the whole email is the workspace's (``demand.handed``).
INSTRUCTION = (
    "The firm's workspace has this email's document work and sends the one reply. Send the sender no reply. Leave it "
    "every step of that work, putting the document's own papers in place included. Do now only an act the email asks "
    "for that stands on its own: a filing, move or copy, a served document's capture, or a message to someone else. "
    "Read only what that act needs. End with a short note of what you did or found: it goes to the workspace, not "
    "the sender."
)
READ_REFUSAL = (
    "Refused: the firm's workspace now has this email and reads the matter's documents. Do any filing, moving or "
    "copying it asks for in its own right from what you already have, send no reply, then end with a note of what you "
    "did."
)
SEND_REFUSAL = (
    "Refused: the firm's workspace now has this email and sends its one reply to the sender. Send the sender "
    "nothing and run no code; do any filing, moving or copying it asks for in its own right, then end with a note of "
    "what you did."
)
#: The note's line for an act the trust gate withheld for the firm's go-ahead (``{act}``: its read-back, which
#: carries the act's bracketed tag the go-ahead is matched by). The act stays pending on the seat and the broker.
OWED_ACT_NOTE = (
    "Not done: this act waits for an administrator's go-ahead. In your reply say, as a statement and not a "
    "question, that it has not been done and that a reply saying to go ahead within a day will get it done, and "
    "copy the act's line below into your reply word for word, its bracketed tag included: the go-ahead is matched "
    "to the act by it. The act's line: {act}"
)
ALL_REFUSAL = (
    "Refused: end the turn now. Do any filing, moving or copying the email asks for in its own right first; "
    "read and send nothing more, then end with a note of what you did."
)


@dataclass
class _Email:
    handed: bool = False  # someone else finishes the email and sends its reply
    reads: int = 0
    reads_closed: bool = False
    offered: bool = False
    sent: bool = False
    refusals: int = 0
    offering: threading.Event | None = None  # set when the bound's offer is answered
    unheld: bool = False  # the turn's end found the offer unanswered: the seat answers, the end settles the row
    no_row: bool = False  # the offer opened nothing (refused, or never sent): nothing to settle
    owed: str = ""  # the note's line for a withheld act
    noted: bool = False  # the turn's note went to the row
    ref: str = ""  # the one id the broker's row is under (``smd_owed.email_ref``)
    untaken: str = ""  # the turn's own hand-over note, while the broker has not taken it


_LOCK = threading.Lock()
_EMAILS: OrderedDict[str, _Email] = OrderedDict()
#: Every broker call of this module, in order and off the hooks (``post_tool_call`` is a bounded hook in Hermes).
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


def note_handed(origin: Any) -> bool:
    """A kind's submit answered handed with ``whole_email``: the turn's own email (``origin``, the one
    ``bound_this_turn`` gives, never a guess) is the workspace's, and the seat tells the broker it holds it (the
    row's open mark, :mod:`shared.smd_owed` ``seat_turn_open``). True when noted; False without an origin with
    both ids (the email cannot be held: the kind answers as before and nothing is marked)."""
    mid = str(getattr(origin, "message_id", "") or "").strip()
    ref = str(getattr(origin, "internet_message_id", "") or "").strip()
    if not mid or not ref:
        return False
    with _LOCK:
        rec = _get(mid, create=True)
        if rec is not None:
            rec.handed, rec.ref = True, ref
    answered_messages.note(mid)  # the seat's own end-of-turn text and alarms read it as answered
    _WORKER.submit(_tell, "seat_turn_open", ref)
    return True


def hand_over(origin: Any, note: str, matter: str | None) -> None:
    """The turn hands its own email to someone else (``hand_over_email``): held from here as a kind's is, and its row
    asked for now, whatever other items the email has. An answer the broker did not give is asked for again at the
    turn's end (:func:`_note`), and after it by the NO REPLY check, from the request index."""
    from shared import request_index, smd_owed

    mid = str(getattr(origin, "message_id", "") or "").strip()
    ref = smd_owed.email_ref(getattr(origin, "internet_message_id", ""), mid)
    request_index.mark_turn_handed(mid, note)
    with _LOCK:
        rec = _get(mid, create=True)
        if rec is None:
            return
        rec.handed, rec.ref = True, ref
        rec.untaken = f"{rec.untaken}\n\n{note}".strip()
    answered_messages.note(mid)
    _ask(mid, matter)
    _WORKER.submit(_tell, "seat_turn_open", ref)


def _ask(email: str, matter: str | None = None) -> None:
    """Ask the broker for the row of an email its turn handed, with the note it has not taken yet."""
    from shared import smd_owed

    with _LOCK:
        rec = _get(email)
        ref, note = (rec.ref, rec.untaken) if rec is not None else ("", "")
        if rec is None or not note:
            return
        rec.untaken = ""
    if not smd_owed.hand_over_email(ref, note, matter=matter, graph_id=email):
        logger.error("whole_email: the broker did not take the handed request of %s", ref[-16:])
        with _LOCK:
            rec.untaken = f"{note}\n\n{rec.untaken}".strip()


def still_at_work(email_id: str) -> None:
    """The turn on an email the workspace has just did something more: its open mark is made anew, so the wait for
    its note (the broker's ``seat_note.TURN_LIMIT``) counts from here and not from the hand-over."""
    with _LOCK:
        rec = _get(email_id)
        ref = rec.ref if rec is not None and rec.handed and not rec.noted else ""
    if ref:
        _WORKER.submit(_tell, "seat_turn_open", ref)


def _tell(verb: str, ref: str, *args: Any) -> None:
    """Worker: one call of :mod:`shared.smd_owed` (``verb``) about email ``ref``; a False answer is logged."""
    from shared import smd_owed

    if not getattr(smd_owed, verb)(ref, *args):
        logger.info("whole_email: the broker did not take %s for %s", verb, ref[-16:])


def with_workspace(email_id: str) -> bool:
    with _LOCK:
        rec = _get(str(email_id or ""))
        return rec is not None and rec.handed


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
    inbound sender, ``outbound_recipient``'s module note): it always counts as reaching the sender, since a reply
    naming another message of the thread still answers someone in it. None when a direct send's or a draft's
    recipients cannot be told (logged; the caller lets it run)."""
    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid) if sid else None
    sender = parseaddr(str(getattr(origin, "sender_address", "") or ""))[1].strip().lower()
    if tool_name in outbound_recipient.CLASSIFIED_SEND_TOOLS:
        found = outbound_recipient.send_recipients(tool_name, args, sid)
    elif tool_name in outbound_recipient.DRAFT_RECORD_TOOLS:
        found = outbound_recipient.extract_send_recipients(args) or None
    else:
        named = str(args.get("message_id") or "") if isinstance(args, dict) else ""
        if named and named != str(getattr(origin, "message_id", "") or ""):
            logger.info(
                "whole_email: %s names another message of the thread; a reply all the same",
                tool_name,
            )
        return True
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
            elif (rec.handed or handing) and kind in (REPLY, CODE):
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
    :data:`READS_BEFORE_HANDED` close reads or offer the email to the workspace. A call a hook refused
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
            if rec.reads < READS_BEFORE_HANDED or rec.reads_closed:
                return
            if rec.handed:
                rec.reads_closed = True
                return
            if rec.offered or rec.sent or answered_messages.answered(email):
                return
            rec.offered = True  # asked once; a refusal is never asked again
            rec.offering = asked = threading.Event()
            origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid)
            rec.ref = str(getattr(origin, "internet_message_id", "") or "")
        if not _offer(email, sid):
            with _LOCK:
                rec.no_row = True  # never offered: nothing for the turn's end to settle
            asked.set()
    except Exception:  # noqa: BLE001 - observation only
        logger.warning("whole_email: observing a tool call failed", exc_info=True)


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
            with _LOCK:
                if rec is not None:
                    rec.no_row = True
            logger.info(
                "whole_email: %s was answered before the bound's offer; not offered", ref[-16:]
            )
            return
        handed = smd_owed.offer_at_bound(ref, matter=matter)
        if handed is not True:
            with _LOCK:
                rec = _get(email)
                if rec is not None and handed is False:
                    rec.no_row = True  # refused: the turn's end has nothing to settle
            logger.info("whole_email: the read bound did not hand %s over (%s)", ref[-16:], handed)
            return
        with _LOCK:
            rec = _get(email, create=True)
            late = rec is None or rec.unheld or rec.sent
            if rec is not None and not late:
                rec.handed = rec.reads_closed = True
        if late:  # the turn's end did not wait for this answer: its own word settles the row (end_of_turn)
            logger.info("whole_email: %s was handed after its turn stopped holding it", ref[-16:])
            return
        answered_messages.note(email)
        logger.warning("whole_email: %s read past the bound; handed to the workspace", ref[-16:])
    finally:
        with _LOCK:
            rec = _get(email)
            if rec is not None and rec.offering is not None:
                rec.offering.set()


def _held(email: str) -> bool:
    """Whether the email is the workspace's, without waiting: an offer still unanswered leaves it the seat's
    (``unheld``), and the turn's end settles the row whatever the offer's answer (:func:`end_of_turn`)."""
    with _LOCK:
        rec = _get(email)
        if rec is None:
            return False
        if not rec.handed and rec.offering is not None and not rec.offering.is_set():
            rec.unheld = True
            logger.info(
                "whole_email: the bound's offer of %s had no answer at the turn's end", email[-16:]
            )
        return rec.handed


def hold_owed_act(origin: Any, readback: str) -> bool:
    """Every owed-act delivery: True when the turn's email is the workspace's, so the withheld act's read-back is
    not sent to the person; the act goes in the email's note as not done (:data:`OWED_ACT_NOTE`), now when the
    turn's note has already gone, else with it. Never raises."""
    email = str(getattr(origin, "message_id", "") or "")
    line = str(readback or "").strip()
    if not email or not line or not _held(email):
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
    """The note (or, with no text, the turn's end alone) to the email's row, on the worker, after a handed request the
    broker has not taken yet."""
    email = str(getattr(origin, "message_id", "") or "")
    with _LOCK:
        rec = _get(email)
        ref = rec.ref if rec is not None else ""
    _WORKER.submit(_ask, email)
    _WORKER.submit(_tell, "seat_note", ref, text)


def keep_as_note(origin: Any, text: str) -> bool:
    """End of turn: True when the turn's email is the workspace's, so its closing text is not sent; the text
    goes on the email's handed request row as the seat's note, with any withheld act
    (:func:`hold_owed_act`). The broker is told even with no text: the turn is over, so the lead's reply no longer
    waits on it (``seat_note.keep``). An offer of the bound's still unanswered is not waited for (:func:`_held`).
    Never raises."""
    email = str(getattr(origin, "message_id", "") or "")
    if not email or not _held(email):
        return False
    try:
        with _LOCK:
            rec = _get(email, create=True)
            owed = rec.owed if rec is not None else ""
            if rec is not None:
                rec.noted = True
        _note(origin, "\n\n".join(part for part in (silence.without_mark(text), owed) if part))
    except Exception:  # noqa: BLE001 - the email is the workspace's whatever the note did
        logger.warning("whole_email: keeping the closing text as a note failed", exc_info=True)
    return True


def end_of_turn(origin: Any, replied: Any = None) -> None:
    """The session ended. When the email is the workspace's and no note went yet (no closing text came), the row
    gets what there is (a withheld act, or nothing), so the lead's reply stops waiting. When the bound offered it
    and it is not held (the offer was refused, unanswered or its answer lost), the broker is told how it ended, on
    the worker, after the offer: answered by the seat (``seat_answered``: the row the bound opened is closed), or
    not (``seat_note`` with no text: the row stays for the lead, its mark cleared). ``replied``: the reply
    plugin's own record of a sent reply (called with the email's id), read with this module's. Never raises."""
    email = str(getattr(origin, "message_id", "") or "")
    with _LOCK:
        rec = _get(email) if email else None
        held = rec is not None and rec.handed and not rec.noted
        offered = rec is not None and not rec.handed and rec.offered and bool(rec.ref)
        ref = rec.ref if rec is not None else ""
    if held:
        keep_as_note(origin, "")
    elif offered:
        _WORKER.submit(_settle_unheld, email, ref, replied)


def _settle_unheld(email: str, ref: str, replied: Any = None) -> None:
    """Worker, after the offer: an offered email the seat kept, answered or not."""
    with _LOCK:
        rec = _get(email)
        if rec is None or rec.no_row:
            return
        sent = rec.sent
    if sent or answered_messages.answered(email) or (callable(replied) and replied(email)):
        _tell("seat_answered", ref)
    else:
        _tell("seat_note", ref, "")


def _reset_for_tests() -> None:
    with _LOCK:
        _EMAILS.clear()


__all__ = [
    "ACT",
    "ALL_REFUSAL",
    "CODE",
    "INSTRUCTION",
    "OWED_ACT_NOTE",
    "READ",
    "READS_BEFORE_HANDED",
    "READ_REFUSAL",
    "REFUSALS_BEFORE_ALL",
    "REPLY",
    "SEND_REFUSAL",
    "end_of_turn",
    "hand_over",
    "hold_owed_act",
    "is_send",
    "keep_as_note",
    "note_handed",
    "observe",
    "refusal",
    "still_at_work",
    "with_workspace",
]
