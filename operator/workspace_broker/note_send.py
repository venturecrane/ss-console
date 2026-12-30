"""``note_send``: the broker records an SMD note and sends it itself, in its
recorded words, once, with no model and no wake.

WHY (2026-12-09). A note was recorded by a root command and then sent by a
model turn the note lane woke (both removed 2026-12-12). Two faults
followed from that shape. On a seat whose ``fixed_wording`` switch is
``observe`` (A&P), the send records a model's other words as
``wording_differs`` and sends them: a model could change an approved note.
And the root command recorded the note before it wrote the wake, so an ssh
session that died between the two left a note recorded, never sent, and a
retry told "already recorded". This verb is one root call that does both
halves, in the broker, idempotently.

WHAT IT DOES. Root only. One lock per note row (its request and its words): a
repeat waits behind the first call and reads what that call settled.

1. The row these words were recorded as on this request, if any. When its
   reply key already has an outcome, the answer is that outcome and nothing
   else runs: ``already_sent`` only when the outcome is ``sent``; ``unknown``
   when it is ``unknown`` or still ``claimed`` (a POST was attempted: never a
   second send).
2. Otherwise ``note_verbs.preview`` runs fresh and the caller's ``confirm``
   must equal its digest: what is recorded and sent is what the caller read,
   also for a row recorded earlier and never sent (critique fix 4).
3. A new row only: the documents cited as filed must be recorded as filed in
   this thread (``note_filed``; the dry run asks it too, ``filed_wait``), and a
   reply in the thread of a drafting job SMD stopped must wait until its hand
   filing is recorded
   (``note_hand_filing``; a check it cannot make refuses). Then one row, with
   the caller's ``origin`` and the confirmed digest, and one
   ``NOTE_TASK_RECORDED``. A row recorded earlier whose ``origin`` names
   another wait is refused (``origin_differs``), nothing sent.
4. The recorded words and "Thanks," (``delivered_matter.stored``) go through
   the bound reply verb (``reply_binding.reply_verb``), as plain text and as
   HTML that reads back as exactly those words (``plain_html``: Graph composes
   a reply in HTML, and a bare comment's line breaks collapse, ss#2489). The
   binding, the claim at the POST, the participant fence, the audit and the
   Sent Items proof are that verb's, unchanged. No ``to`` is passed: the
   recipient is the binding's.

ANSWERS, each with ``job_id`` ("" when nothing was recorded):

    sent          the POST returned; ``located`` says whether Sent Items found it
                  (False: SMD is paged ``reply_not_in_sent_items`` by the send)
    already_sent  an earlier call sent it
    unknown       a POST was attempted and its outcome is not known: never resent
    refused       a check said no (``code``, ``why``); with a ``job_id`` the row is
                  recorded and a later call may send it
    failed        a read failed before any POST: nothing was sent, call again
"""

from __future__ import annotations

import html as html_lib
import re
import sqlite3
import threading
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from . import bound_replies, delivered_matter, note_filed, note_hand_filing, note_verbs, reply_binding
from .broker_context import BrokerContext
from .msgraph_ops import MsGraphRefused, MsGraphTransportError
from .note_ledger import NEW_MESSAGE_REF_PREFIX, NoteExists, text_digest
from .recipient_policy import normalize_address, sender_key

VERBS: tuple[str, ...] = ("note_send",)
KIND = "note_job"
WHY_MAX = 300
#: Who asked for the note: the work runner's question
#: (``workrunner:<seat job>:<wait id>:<code>``). A hand note names none.
ORIGIN = re.compile(r"^workrunner:[A-Za-z0-9._-]{1,80}:[A-Za-z0-9._-]{1,80}:[A-Za-z0-9._-]{1,80}$")


def plain_html(text: str) -> str:
    """The words as HTML that reads back as exactly the words: each paragraph
    escaped, line breaks kept. The twin of the overlay's
    ``task_reply.plain_html`` (the relay sends a code-worded reply the same way)."""
    paragraphs = [p for p in text.replace("\r\n", "\n").split("\n\n") if p.strip()]
    return "".join(f"<p>{html_lib.escape(p).replace(chr(10), '<br>')}</p>" for p in paragraphs)


class _RowLocks:
    """One lock per note row, held for the whole call; dropped when no call holds it."""

    def __init__(self) -> None:
        self._guard = threading.Lock()
        self._held: dict[tuple[str, str], list[Any]] = {}

    @contextmanager
    def hold(self, key: tuple[str, str]) -> Iterator[None]:
        with self._guard:
            entry = self._held.setdefault(key, [threading.Lock(), 0])
            entry[1] += 1
        try:
            with entry[0]:
                yield
        finally:
            with self._guard:
                entry[1] -= 1
                if entry[1] == 0:
                    del self._held[key]


_LOCKS = _RowLocks()


def _row_key(request: dict[str, Any]) -> tuple[str, str, str | None]:
    """(request_ref, text, subject) as ``preview`` will key the row, read from
    the request alone, so the lock and the lookup come before any mailbox read.
    A malformed request keys a row that does not exist; ``preview`` refuses it."""
    raw = request.get("text")
    text = raw if isinstance(raw, str) else ""
    if request.get("to") is not None:
        subject = str(request.get("subject") or "").strip()
        return NEW_MESSAGE_REF_PREFIX + str(sender_key(normalize_address(request.get("to")))), text, subject
    return str(request.get("graph_message_id") or "").strip(), text, None


def _settled(broker: BrokerContext, row: dict[str, Any]) -> tuple[str, bool | None] | None:
    return bound_replies.settled(str(broker.audit_db_path), reply_binding.reply_key(KIND, row["id"], row))


def _answer(outcome: str, row: dict[str, Any] | None, *, why: str = "", **extra: Any) -> dict[str, Any]:
    out: dict[str, Any] = {"ok": True, "outcome": outcome, "job_id": str((row or {}).get("id") or "")}
    if row:
        out.update({"requester": row["requester"], "origin": row.get("origin")})
    if why:
        out["why"] = why[:WHY_MAX]
    return {**out, **extra}


def _from_outcome(row: dict[str, Any], settled: tuple[str, bool | None], fresh: bool) -> dict[str, Any]:
    outcome, located = settled
    if outcome == "sent":
        return _answer("sent" if fresh else "already_sent", row, located=located)
    # ``unknown``, or a claim never settled (the broker stopped mid-POST): the
    # reply may have gone, so a person decides; never a second send.
    return _answer("unknown", row, why="a send was attempted and its outcome is not known; it is never resent")


def _unfiled(broker: BrokerContext, p: dict[str, Any]) -> tuple[str, str] | None:
    """(code, why) when a document the note cites as filed is not recorded as
    filed in the answered thread, else None: the live run's refusal, and what
    the dry run says of it."""
    try:
        unfiled = note_verbs._unproven(broker, list(p.get("filed") or []), str(p.get("conversation_id") or ""))
    except note_filed.ThreadUnreadable as exc:
        return "filed_unreadable", exc.reason()
    if unfiled:
        return "filed_unrecorded", (
            f"{len(unfiled)} document(s) the note cites are not recorded as filed for a request in this email's "
            "thread; file and record them first. One SMD corrected: note_by_hand --corrected <row id> --file "
            "<file id>=<copy> records it (smd-note.md). Nothing was recorded"
        )
    return None


def _gates(broker: BrokerContext, p: dict[str, Any]) -> tuple[str, str] | None:
    """A new row's filing checks: (code, why) when it must wait, else None."""
    thread = str(p.get("conversation_id") or "")
    if (waits := _unfiled(broker, p)) is not None:
        return waits
    if p["mode"] != "reply":
        return None
    try:
        task = note_hand_filing.waiting(
            broker.audit_db_path, thread, note_hand_filing.conversations(note_verbs._ops(broker))
        )
    except note_hand_filing.Unreadable as exc:
        return "hand_filing_unreadable", note_hand_filing.unreadable(str(exc))
    return None if task is None else ("hand_filing_unrecorded", note_hand_filing.refusal(task))


def _record(broker: BrokerContext, request: dict[str, Any], p: dict[str, Any], origin: str | None) -> dict:
    """The new row (``NoteExists`` read back as the row a concurrent record wrote)."""
    led = note_verbs.ledger(broker)
    subject = note_verbs._ledger_subject(p)
    try:
        task_id = led.create(
            requester=p["sender"],
            request_ref=p["request_ref"],
            text=p["text"],
            approved_by=p["approved_by"],
            recorded_by=str(request.get("recorded_by") or "root")[: note_verbs.MAX_APPROVER],
            subject=subject,
            origin=origin,
            preview_digest=p["digest"],
        )
    except NoteExists:
        return led.find_row(p["request_ref"], p["text"], subject) or {}
    note_verbs.audit_recorded(broker, task_id, p, via="note_send")
    return led.read(task_id) or {}


def _send(broker: BrokerContext, row: dict[str, Any], pid: int, uid: int | None) -> dict[str, Any]:
    """Step 4: the recorded words through the bound reply verb, then its outcome."""
    words = delivered_matter.stored(row)
    payload = {"comment": words, "html": plain_html(words)}
    request = {
        "binding": {"kind": KIND, "job_id": row["id"]},
        "payload": payload,
        "audit_extra": {"sent_by": "note_send"},
    }
    try:
        reply_binding.reply_verb(broker, "msgraph_reply_bound", request, pid, uid)
    except reply_binding.BindingRefused as exc:
        settled = _settled(broker, row)
        if settled is not None:
            return _from_outcome(row, settled, fresh=False)
        return _answer("refused", row, why=str(exc), code=exc.code or "send_refused")
    except (MsGraphRefused, MsGraphTransportError, ValueError, OSError, sqlite3.Error) as exc:
        settled = _settled(broker, row)
        if settled is not None:  # the POST was attempted: the send's own settle says what is known
            return _from_outcome(row, settled, fresh=True)
        return _answer("failed", row, why=f"nothing was sent: {type(exc).__name__}: {str(exc)[:200]}")
    settled = _settled(broker, row)
    return _from_outcome(row, settled, fresh=True) if settled else _answer("unknown", row)


def _origin(request: dict[str, Any]) -> str | None:
    raw = request.get("origin")
    if raw is None:
        return None
    if not isinstance(raw, str) or not ORIGIN.match(raw):
        raise note_verbs.NoteRefused("origin must be workrunner:<seat job>:<wait id>:<code>")
    return raw


def _run(broker: BrokerContext, request: dict[str, Any], row: dict | None, pid: int, uid: int | None) -> dict:
    """Steps 2 to 4 for a row with no outcome yet (or no row)."""
    try:
        origin = _origin(request)
        p = note_verbs.preview(broker, request)
    except note_verbs.NoteRefused as exc:
        return _answer("refused", row, why=str(exc), code="preview")
    except (MsGraphTransportError, MsGraphRefused) as exc:
        return _answer("failed", row, why=f"the mailbox could not be read ({str(exc)[:200]}); nothing was decided")
    if str(request.get("confirm") or "").strip() != p["digest"]:
        return _answer(
            "refused",
            row,
            why="confirm does not match a fresh preview of this note (the words, the email, its copy list or a "
            "matter changed); preview it again and read it",
            code="confirm_mismatch",
        )
    if row is None:
        waits = _gates(broker, p)
        if waits is not None:
            return _answer("refused", None, why=waits[1], code=waits[0])
        row = _record(broker, request, p, origin)
        if not row:
            return _answer("failed", None, why="the note's row could not be read back once recorded; nothing was sent")
        settled = _settled(broker, row)
        if settled is not None:  # a concurrent recorder's row, already answered
            return _from_outcome(row, settled, fresh=False)
    elif row.get("origin") and origin and row["origin"] != origin:
        return _answer(
            "refused", row, why="these words were recorded for another wait; nothing was sent", code="origin_differs"
        )
    return _send(broker, row, pid, uid)


def send_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], pid: int, uid: int | None
) -> dict[str, Any]:
    led = note_verbs.ledger(broker)  # raises without an audit ledger, as every note verb does
    note_verbs._ops(broker)
    ref, text, subject = _row_key(request)
    with _LOCKS.hold((ref, text_digest(text, subject))):
        row = led.find_row(ref, text, subject) if ref and text else None
        settled = _settled(broker, row) if row else None
        if row and settled is not None:
            return _from_outcome(row, settled, fresh=False)
        return _run(broker, request, row, pid, uid)


def for_send(broker: BrokerContext, p: dict[str, Any]) -> dict[str, Any]:
    """What ``note_preview`` adds when the caller previews for ``note_send``
    (``send: true``): the row these words were recorded as and its outcome,
    and, for a reply not recorded yet, whether a document it cites as filed would
    be refused (``filed_wait``) and whether the thread waits on a hand filing. The
    preview is not refused for any: the caller reads them, and ``note_send`` decides."""
    row = note_verbs.ledger(broker).find_row(p["request_ref"], p["text"], note_verbs._ledger_subject(p))
    settled = _settled(broker, row) if row else None
    out: dict[str, Any] = {
        "job_id": (row or {}).get("id") or "",
        "sent": settled[0] if settled else None,
        "hand_filing": None,
        "filed_wait": None,
    }
    if p["mode"] == "reply" and row is None:
        out["filed_wait"] = waits[1] if (waits := _unfiled(broker, p)) else None
        try:
            ops = note_verbs._ops(broker)
            task = note_hand_filing.waiting(
                broker.audit_db_path, str(p.get("conversation_id") or ""), note_hand_filing.conversations(ops)
            )
        except note_hand_filing.Unreadable as exc:
            out["hand_filing"] = {"unreadable": note_hand_filing.unreadable(str(exc))}
        else:
            out["hand_filing"] = None if task is None else {"job_id": task, "why": note_hand_filing.refusal(task)}
    return out


__all__ = ["ORIGIN", "VERBS", "for_send", "plain_html", "send_verb"]
