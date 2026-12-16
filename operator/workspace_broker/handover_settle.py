"""What the firm's workspace settles on a hand-over row besides its result (2026-12-15).

The laptop process answered a firm request in its own words, settled which matter it was on when the
Operator had not, and ended quietly when someone had already answered. The workspace now does the same
through the seat, each in one place here:

* the reply's words (:func:`reply_text`): the workspace's own ``message``, recorded as the row's reply text and
  sent by the broker's ``job_note_send`` exactly as recorded, the sign-off added
  (``delivered_matter.stored``). Code refuses only an empty message and one that carries a full Social Security
  number. With no ``message`` the reply is code's fixed sentence, as before (``handover_reply.compose``). An
  answer files nothing and needs no matter;
* the matter (:func:`set_matter`, verb ``handover_matter``): the workspace sets the matter on a row that has
  none. Root's ``jobs.handover_seat`` resolves the number through the seat's own connector first and refuses
  an id that is not that number's, so the broker is only ever handed the connector's own pair. The workspace
  may replace a matter it set until the row is staged; a matter the Operator set is never replaced;
* the quiet ending (:data:`QUIET`, a ``handover_deliver`` form): nothing filed, nothing sent, accepted only when
  the Operator's mailbox's last sent message in the thread is later than the firm's last one and is not a
  could-not or looking-into reply (``answered_since.operator_answered_last``);
* the clock (:func:`refresh`): each read of the row by the workspace moves its deadline forward, so a live job
  is never expired and a workspace that stopped reading still is.

:data:`SUPPORTS` is on every ``handover_row`` answer, so a workspace asks the seat before it relies on any of
these, and an older seat (no such key) is waited for.

Ids and codes only in every audit row (Law 15).
"""

from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timezone
from typing import Any

from . import answered_since, handover, handover_reply
from .broker_context import BrokerContext
from .note_identifiers import _SSN_RE

#: The quiet ending's form: the thread was already answered, so nothing is filed or sent.
QUIET = "already_answered"
#: What this seat takes from the workspace beyond the fixed sentences (read from ``handover_row``'s answer).
SUPPORTS = ("message", "handover_matter", QUIET)
#: Who set a row's matter, kept in its envelope beside the matter: only the workspace's may be replaced.
SET_BY = "matter_set_by"
WORKSPACE = "workspace"
VERBS: tuple[str, ...] = ("handover_matter",)


def reply_text(form: str, proven: list[dict[str, Any]], answer: Any, message: Any) -> str:
    """The reply's whole text before the sign-off, or "" for the quiet ending. Raises ``Refused``."""
    from .handover_return import Refused

    if form == QUIET:
        if proven or message is not None:
            raise Refused("unworded", "the quiet ending files and says nothing")
        return ""
    if form != "answer" and not proven:
        raise Refused("nothing_filed", "a document delivery files at least one document")
    if message is None:
        try:
            return handover_reply.compose(form, proven, answer if isinstance(answer, list) else [])
        except handover_reply.Unworded as exc:
            raise Refused("unworded", str(exc)) from exc
    if form not in handover_reply.FORMS or (form == "answer" and proven):
        raise Refused("unworded", "an answer files nothing; a document reply names its form")
    text = message.strip() if isinstance(message, str) else ""
    if not text:
        raise Refused("empty_message", "the message has no words")
    if _SSN_RE.search(text):
        raise Refused("message_has_ssn", "the message carries a full Social Security number")
    return text


def closed_why(form: str) -> str:
    """The row's ``closed_why`` for a delivery in ``form``."""
    return "handover_already_answered" if form == QUIET else "handover_delivered"


def quiet_ok(conn: sqlite3.Connection, row: Any, form: str, ops: Any) -> None:
    """The quiet ending is accepted for the open ``row``, or ``Refused``: ``not_answered`` when the Operator's last
    sent message in the thread is not later than the firm's, or is a could-not or looking-into reply;
    ``mailbox_unread`` when the thread could not be read (nothing is closed). Any other form, or a row missing or
    closed (refused or answered as already delivered later), passes."""
    from .handover_return import Refused

    if form != QUIET or row is None or row["closed_at"] is not None:
        return
    if ops is None:
        raise Refused("no_mailbox", "no mailbox to read the thread from")
    try:
        answered = answered_since.operator_answered_last(conn, str(row["conversation_id"] or ""), ops)
    except Exception as exc:  # could not look is never "answered": refused, nothing closed
        raise Refused("mailbox_unread", "the request's thread could not be read") from exc
    if not answered:
        raise Refused("not_answered", "the Operator's last message in the thread does not answer the firm's")


def refresh(db_path: str, owed_id: str) -> None:
    """The workspace read its open row: the deadline moves to its reason's deadline from now (the staged one for
    a staged row), never back."""
    from . import smd_owed

    now = datetime.now(timezone.utc)
    conn = smd_owed._connect(db_path)
    try:
        with conn:
            row = conn.execute(
                "SELECT reason, staged_at FROM smd_owed WHERE id = ? AND taker = ? AND closed_at IS NULL",
                (owed_id, handover.TAKER_WORKSPACE),
            ).fetchone()
            if row is None:
                return
            staged = handover.stamp(now + handover.STAGED_DEADLINE)
            due = staged if row["staged_at"] else handover.deadline_from(now, str(row["reason"]))
            conn.execute(
                "UPDATE smd_owed SET deadline_at = ? WHERE id = ? AND taker = ? AND closed_at IS NULL "
                "AND deadline_at < ?",
                (due, owed_id, handover.TAKER_WORKSPACE, due),
            )
    finally:
        conn.close()


def set_matter(db_path: str, owed_id: str, matter_id: Any, number: Any) -> dict[str, Any]:
    """The workspace's matter on the open row, by the connector's own id and number. Raises ``Refused``:
    ``bad_matter`` (not an id and a number), ``staged`` (the result is already staged),
    ``operator_matter`` (the row already has a matter the Operator set, and it is another)."""
    from . import smd_owed
    from .handover_return import Refused, _envelope, _matter_id, read_open

    try:
        fields = smd_owed.matter_fields({"id": matter_id, "number": " ".join(str(number or "").split())})
    except ValueError as exc:
        raise Refused("bad_matter", str(exc)) from exc
    row = read_open(db_path, owed_id)
    if row["staged_at"]:
        raise Refused("staged", "the row's result is staged; its matter is settled")
    env = _envelope(row["envelope_json"])
    current = _matter_id(db_path, env)
    if env.get(SET_BY) != WORKSPACE:
        # The Operator's own matter, by id or only by the number it named, is never replaced by another.
        named = " ".join(str(row["matter_number"] or "").split())
        if (current and current != matter_id) or (not current and named and named != fields["matter_number"]):
            raise Refused("operator_matter", "the Operator settled another matter for this row")
        if current:
            return {"ok": True, "set": False, "matter_id": current}
    env.update(fields["envelope"], **{SET_BY: WORKSPACE})
    conn = smd_owed._connect(db_path)
    try:
        with conn:
            done = conn.execute(
                "UPDATE smd_owed SET envelope_json = ?, matter_number = ? WHERE id = ? AND closed_at IS NULL "
                "AND taker = ? AND staged_at = ''",
                (json.dumps(env, sort_keys=True), fields["matter_number"], row["id"], handover.TAKER_WORKSPACE),
            ).rowcount
    finally:
        conn.close()
    if done != 1:
        raise Refused("not_the_workspaces", "the row changed while its matter was set")
    return {"ok": True, "set": True, "matter_id": matter_id}


def verb(broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None) -> dict[str, Any]:
    """``handover_matter`` (root only): ``{owed_id, id, number}``, the pair root's ``jobs.handover_seat`` read
    from the seat's connector."""
    from .handover_return import _answer, _db, _owed_id

    if action != "handover_matter":
        raise ValueError(f"unknown hand-over verb {action}")
    db = _db(broker)
    return _answer(
        lambda: set_matter(db, _owed_id(request.get("owed_id")), request.get("id"), request.get("number") or "")
    )


__all__ = ["QUIET", "SUPPORTS", "VERBS", "quiet_ok", "refresh", "reply_text", "set_matter", "verb"]
