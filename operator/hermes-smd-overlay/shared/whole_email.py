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
  hands the email over. From then on every send-shaped tool and every code-running tool is refused, and the
  turn's closing text is not sent to the person: it goes on the email's hand-over row as the seat's note
  (``seat_note``), which the workspace lead reads before it writes the one reply.
* **Reads closed.** :data:`READS_BEFORE_HANDOVER` matter-content reads (``shared.matter_binding``
  ``is_content_read``) since the turn's last write, with nothing sent: an email not yet with the workspace is
  offered to it through the same call the no-reply check makes (``shared.smd_owed.hand_over_no_reply``),
  without waiting for the turn to end. The broker opens that row only on a seat whose switch is on; refused,
  the email is never offered again from here and nothing is refused. Handed (or already with the workspace),
  further content reads are refused.

What is NEVER refused here: a write (moving or copying files on the matter, filing an email or an attachment,
a served document's capture, a memo, a task, invoice intake), a metadata read, a lane submit. The workspace
lead has no tool for those acts (``workrunner_adapters/row_tools.py``), so they stay the seat's. After
:data:`REFUSALS_BEFORE_ALL` refusals in one email's turn every tool is refused: a model that keeps calling
spends the firm's key for nothing.

Not held here: a gateway restart mid-turn loses this record (the email's row stays open; a resumed turn's
reply could then go out beside the lead's, or have the lead's refused). The look-into line a model may send
before any hand-over is unchanged.

Memory only, bounded, thread-safe; ids and counts, never bodies. A pre_tool_call refusal makes no socket call
(a slow policy hook fails closed in Hermes); the one broker call runs on a worker.
"""

from __future__ import annotations

import logging
import threading
from collections import OrderedDict
from dataclasses import dataclass
from typing import Any

from shared import answered_messages, hook_worker, inbound, matter_binding
from shared.action_classes import ActionClass, BannedToolError, classify_tool

logger = logging.getLogger(__name__)

#: Matter-content reads in one email's turn, since its last write and with nothing sent, after which code
#: hands the email to the workspace (the Captain's number, 2026-12-22, from a 30-day count of the seat's
#: email turns: the most a turn that ended well read was 23). The one home of the number.
READS_BEFORE_HANDOVER = 25
#: Refusals in one email's turn after which every tool is refused.
REFUSALS_BEFORE_ALL = 2
_MAX = 512

#: What a lane's submit tells the model when the whole email is the workspace's (``demand.handed``).
INSTRUCTION = (
    "The firm's workspace has this email's document work and sends the one reply. Send no reply. Read no more "
    "matter documents than an act below needs. Do now any act the email asks that files, moves or copies what is "
    "already on hand, and a served document's capture. End with a short note of what you did or found: it goes "
    "to the workspace, not the sender."
)
READ_REFUSAL = (
    "Refused: the firm's workspace now has this email and reads the matter's documents. Do any filing, moving or "
    "copying it asks from what you already have, send no reply, then end with a note of what you did."
)
SEND_REFUSAL = (
    "Refused: the firm's workspace now has this email and sends its one reply. Send nothing and run nothing; "
    "do any filing, moving or copying it asks, then end with a note of what you did."
)
ALL_REFUSAL = "Refused: end the turn now."


@dataclass
class _Email:
    with_workspace: bool = False
    reads: int = 0
    reads_closed: bool = False
    offered: bool = False
    sent: bool = False
    refusals: int = 0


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


def refusal(tool_name: Any, session_id: Any = None, *, is_send: bool) -> str | None:
    """``pre_tool_call``: the refusal for this call, or None. Memory only. Never raises."""
    try:
        name = str(tool_name or "")
        email = inbound.turn_email_id(session_id)
        with _LOCK:
            rec = _get(email) if email else None
            if rec is None:
                return None
            if rec.refusals >= REFUSALS_BEFORE_ALL:
                message = ALL_REFUSAL
            elif rec.with_workspace and (is_send or _class(name) is ActionClass.CODE_EXECUTION):
                message = SEND_REFUSAL
            elif rec.reads_closed and matter_binding.is_content_read(name):
                message = READ_REFUSAL
            else:
                return None
            rec.refusals += 1
        logger.info("whole_email: refused %s for %s (%s)", name, email[-16:], message[:24])
        return message
    except Exception:  # noqa: BLE001 - a hook never raises; nothing refused
        logger.warning("whole_email: refusal check failed; not refusing", exc_info=True)
        return None


def observe(tool_name: Any, session_id: Any = None, *, is_send: bool, status: Any = None) -> None:
    """``post_tool_call``: count the turn's matter-content reads since its last write, note a send, and at
    :data:`READS_BEFORE_HANDOVER` close reads or offer the email to the workspace. A call a hook refused
    (Hermes fires this hook for it with ``status`` ``blocked``) did nothing and is not counted. Never raises."""
    try:
        if status == "blocked":
            return
        name = str(tool_name or "")
        sid = inbound.turn_session(session_id)
        email = inbound.SESSION_INBOUND_ORIGIN.turn_prompt_id(sid) if sid else ""
        if not email:
            return
        content = matter_binding.is_content_read(name)
        write = not content and not is_send and _class(name) is ActionClass.INTERNAL_WRITE
        with _LOCK:
            rec = _get(email, create=content or is_send or write)
            if rec is None:
                return
            rec.sent = rec.sent or is_send
            rec.reads = 0 if write else rec.reads + (1 if content else 0)
            if rec.reads < READS_BEFORE_HANDOVER or rec.reads_closed:
                return
            if rec.with_workspace:
                rec.reads_closed = True
                return
            if rec.offered or rec.sent or answered_messages.answered(email):
                return
            rec.offered = True  # asked once; a refusal is never asked again
        _offer(email, sid)
    except Exception:  # noqa: BLE001 - observation only
        logger.warning("whole_email: observing a tool call failed", exc_info=True)


def _offer(email: str, sid: str) -> None:
    """Offer the email to the workspace, off the hook, when it is a listed request of a person and the session
    is not the opposing-response review (which reads at length by its contract, ``shared.read_volume``)."""
    from shared import matter_gate, read_volume, request_index

    origin = inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid)
    ref = str(getattr(origin, "internet_message_id", "") or "")
    if origin is None or not ref or read_volume.is_review(sid):
        return
    try:
        listed = request_index.read_request(origin.message_id, ref) is not None
    except Exception:  # noqa: BLE001 - could not look: left to the no-reply check at the turn's end
        listed = False
    if listed:
        _WORKER.submit(_hand_over, email, ref, matter_gate.matter_ref_for(sid))


def _hand_over(email: str, ref: str, matter: str | None) -> None:
    from shared import smd_owed

    if not smd_owed.hand_over_no_reply(ref, matter=matter, at_bound=True):
        logger.info("whole_email: the read bound did not hand %s over; nothing refused", ref[-16:])
        return
    with _LOCK:
        rec = _get(email, create=True)
        if rec is not None:
            rec.with_workspace = rec.reads_closed = True
    answered_messages.note(email)
    logger.warning("whole_email: %s read past the bound; handed to the workspace", ref[-16:])


def keep_as_note(origin: Any, text: str) -> bool:
    """End of turn: True when the turn's email is the workspace's, so its closing text is not sent; the text
    (already scrubbed by the caller) goes on the email's hand-over row as the seat's note. Never raises."""
    email = str(getattr(origin, "message_id", "") or "")
    if not email or not with_workspace(email):
        return False
    try:
        from shared import smd_owed

        ref = str(getattr(origin, "internet_message_id", "") or "")
        if text.strip() and not smd_owed.seat_note(ref, text):
            logger.warning("whole_email: the seat's note for %s did not reach its row", ref[-16:])
    except Exception:  # noqa: BLE001 - the email is the workspace's whatever the note did
        logger.warning("whole_email: keeping the closing text as a note failed", exc_info=True)
    return True


def _reset_for_tests() -> None:
    with _LOCK:
        _EMAILS.clear()


__all__ = [
    "ALL_REFUSAL",
    "INSTRUCTION",
    "READS_BEFORE_HANDOVER",
    "READ_REFUSAL",
    "REFUSALS_BEFORE_ALL",
    "SEND_REFUSAL",
    "is_send",
    "keep_as_note",
    "note_handed",
    "observe",
    "refusal",
    "with_workspace",
]
