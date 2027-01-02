"""The seat's note on an email the firm's workspace has, and whether the seat's turn on it is still open
(overlay ``shared/whole_email.py``, 2026-12-22).

On a seat whose ``handed_options`` holds ``whole_email`` (``handover.whole_email_on``), the seat's own
turn on a handed email sends nothing: it does the email's acts on the file (a move, a filing, a capture) and
its closing text is kept here instead, for the workspace lead's one reply (``document_deliverables.support`` ``row_tools
thread`` lays it out as ``seat-note.txt``). The lead treats it as the seat's word, unverified: material for its
reply, never text to quote.

Kept on the open handed request row of the workspace's that holds the email, as its request or one added to it
(``task_intake._holds``, the one reader), in that row's envelope under :data:`KEY`: a list of ``{"request_ref", "text"}``, one
per email; a later text from the same turn is added after the first, never in its place (the lead may already
have read it), each at most :data:`TEXT_MAX` characters. With no such row nothing is kept and nothing is said.
Once the row is open the note is kept even if the option was switched off since: the turn's text was not sent.

AN EMAIL THE TURN HANDED TO SOMEONE ELSE keeps its note the same way (:func:`hold`), on SMD's own item too where the workspace
has none. Code closes a note with one line for each part of the email SMD itself has (:func:`put`), so the lead leaves
that part alone.

Every change re-reads the envelope inside one ``BEGIN IMMEDIATE`` transaction, so an email added to the row at
the same moment (``task_intake._add``) or the lead's matter (``handover_settle.set_matter``) is never written
over.

THE SEAT'S TURN STILL OPEN. The seat hands the email over while its turn runs on (it still files and moves), so
its note comes at the turn's end, which may be after the lead is ready. :func:`opened` marks the email's turn open
on the row (:data:`OPEN_KEY`, the email's id and the time), only on the seat's own word naming the email it holds
(:func:`verb`, ``seat_turn``; or the read bound's own offer of the email, which the seat makes for the email its
turn reads): never on the broker's guess, since a kind's request is not always the turn's email. The turn's end
(:func:`keep`, with or without a note) clears it. While it is open ``row_tools thread`` says so, the workspace's
Supervisor holds the finish without starting the lead, and the finish refuses the lead's reply
(``handover_return.deliver``, code :data:`STILL_OPEN`). :data:`TURN_LIMIT` releases it: a turn that never ends (a
gateway restart loses it) never holds the reply longer than that.

ANSWERED BY THE SEAT. A row the read bound opened (:data:`BOUND_KEY`) whose turn then answered the email itself
(the seat stopped waiting for the offer's answer, or lost it: overlay ``whole_email.end_of_turn``) is closed when
the seat says so (:func:`answered`, ``seat_answered``), so the lead never sends a second reply. Any other row the
email is on keeps its work; only the turn's mark is cleared. The closed row stays as the record of what happened,
but it no longer holds the email: its reason moves into its envelope (:data:`ANSWERED_REASON_KEY`) and the column
is emptied, so the one-row-per-email index, ``handover.held_for`` and every reader of handed request rows pass it by,
and a later stop of the same email (a task held, the no-reply alarm) is handed afresh.

ANSWERED BEFORE THE OFFER LANDS. The broker is threaded: a slow offer may still be writing when the seat, done
waiting, says it answered. :func:`answered` first leaves a mark (:data:`MARKS_SQL`, one row per email), and the
read bound's offer checks it inside the same ``BEGIN IMMEDIATE`` that would open its row (:func:`answered_first`)
and then opens nothing. A mark lives :data:`MARK_LIFE` and the store keeps at most :data:`MARKS_MAX`: it holds
email ids and times only, no client text.

Client text, the turn's own words: it lives where the row's request text lives (``smd_owed.envelope_json``,
``.claude/rules/removal-layers.md``) and goes when the row does.
"""

from __future__ import annotations

import json
import logging
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Any

from records_contract import both_names

from core.knowledge_base import rule_said
from . import handed, task_intake, smd_owed
from .email_ref import is_email

logger = logging.getLogger(__name__)

KEY = "seat_notes"
TEXT_MAX = 4000
#: Where a row records its emails whose seat turn is still running: ``{request_ref: opened_at (ISO, UTC)}``.
OPEN_KEY = "seat_turns_open"
#: The longest the lead's reply waits on a seat turn that has not ended. The seat has no wall-clock turn
#: ceiling of its own (its ``agent.max_turns`` counts tool calls), so this is the one home of the bound: past
#: the longest reading turn seen (26 minutes, the miss this answers), with room.
TURN_LIMIT = timedelta(minutes=30)
#: The seat's word that it answered an email itself, kept for an offer still in flight (:func:`answered_first`).
MARKS_SQL = "CREATE TABLE IF NOT EXISTS seat_answered_marks (request_ref TEXT PRIMARY KEY, at TEXT NOT NULL)"
#: Far past any offer in flight (the seat's broker call times out in seconds); pruned on every mark.
MARK_LIFE = timedelta(hours=24)
MARKS_MAX = 1000
#: Where a row the seat answered keeps the reason it was handed for (the column is emptied).
ANSWERED_REASON_KEY = "handed_reason"
#: On a row the read bound opened: the email it was opened for (:func:`answered` closes only such a row).
BOUND_KEY = "opened_at_read_bound"
#: The closed row's ``closed_why`` when the seat answered the email itself.
ANSWERED_WHY = "the Operator answered the email itself after the read bound offered it"
#: The finish's refusal while a turn is open (``handover_return.deliver``), a quiet ending's too (:func:`hold_reply`).
STILL_OPEN = "seat_turn_open"
STILL_OPEN_WHY = (
    "the Operator's own turn on this email is still running and its note may not be here yet: code files and"
    " replies once it ends, and resumes you to read a note that arrives after you read the thread"
)


def _holding_row(
    conn: sqlite3.Connection, request_ref: str, graph_id: str = "", anyone: bool = False
) -> sqlite3.Row | None:
    """The open row of the workspace's that holds the email; ``anyone``: or one back with SMD, or SMD's own item of an
    email the turn handed."""
    rows = conn.execute(
        "SELECT id, kind, request_ref, request_graph_id, envelope_json, reason, taker FROM smd_owed"
        " WHERE closed_at IS NULL AND (reason != '' OR kind = ?) ORDER BY reason = '', created_at",
        (smd_owed.KIND_HANDED,),
    ).fetchall()
    for row in rows:
        theirs = row["reason"] and row["taker"] == handed.TAKER_WORKSPACE
        if (anyone or theirs) and (task_intake._holds(row, request_ref) or is_email(row, request_ref, graph_id)):
            return row
    return None


#: What an edit returns to close the row as well (:func:`answered`).
CLOSE = "close"


def _change(
    db_path: str | None, request_ref: str, edit: Any, *, switch: bool = True, graph_id: str = "", anyone: bool = False
) -> bool:
    """Apply ``edit(envelope, row, conn)`` to the open workspace row holding ``request_ref``, read and written inside one
    ``BEGIN IMMEDIATE``: truthy writes the envelope, :data:`CLOSE` also closes the row. True when the row is there;
    False with no row, a failed write, or (``switch``) the option off. Never raises."""
    if not (db_path and request_ref) or (switch and not handed.whole_email_on()):
        return False
    try:
        conn = smd_owed._connect(db_path)
        try:
            conn.execute("BEGIN IMMEDIATE")
            row = _holding_row(conn, request_ref, graph_id, anyone)
            if row is None:
                conn.rollback()
                return False
            env = task_intake._json(row["envelope_json"])
            changed = edit(env, row, conn)
            if changed == CLOSE:  # the record stays, out of the one-row-per-email index (see the module)
                env[ANSWERED_REASON_KEY] = row["reason"]
                conn.execute(
                    "UPDATE smd_owed SET envelope_json = ?, closed_at = ?, closed_why = ?, reason = '' WHERE id = ?",
                    (json.dumps(both_names.stored(env), ensure_ascii=False), smd_owed._iso_utc(), ANSWERED_WHY,
                     row["id"]),
                )  # fmt: skip
            elif changed:
                conn.execute(
                    "UPDATE smd_owed SET envelope_json = ? WHERE id = ?",
                    (json.dumps(both_names.stored(env), ensure_ascii=False), row["id"]),
                )
            conn.commit()
            return True
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("seat_note: the row of %s was not changed", request_ref[-16:], exc_info=True)
    return False


def opened(db_path: str | None, request_ref: str, now: datetime | None = None, *, at_bound: bool = False) -> bool:
    """The seat holds email ``request_ref`` while its turn on it runs (its own word): mark the turn open.
    ``at_bound``: the read bound's offer opened this row for the email (:func:`answered` may close it)."""
    at = (now or datetime.now(timezone.utc)).isoformat()

    def edit(env: dict[str, Any], _row: Any, _conn: Any) -> bool:
        turns = env.get(OPEN_KEY)
        env[OPEN_KEY] = {**(turns if isinstance(turns, dict) else {}), request_ref: at}
        if at_bound:
            env[BOUND_KEY] = request_ref
        return True

    return _change(db_path, request_ref, edit)


def bound_envelope(request_ref: str, now: datetime | None = None) -> dict[str, Any]:
    """The envelope the read bound's offer opens its row with: the turn open and the row the bound's, written in
    the row's own insert, so a ``seat_answered`` right after it finds the row it may close."""
    return {OPEN_KEY: {request_ref: (now or datetime.now(timezone.utc)).isoformat()}, BOUND_KEY: request_ref}


def answered_first(conn: sqlite3.Connection, request_ref: str, now: datetime | None = None) -> bool:
    """Inside the offer's ``BEGIN IMMEDIATE``: whether the seat already said it answered ``request_ref`` (a mark
    younger than :data:`MARK_LIFE`), and so the offer opens nothing."""
    conn.execute(MARKS_SQL)
    since = ((now or datetime.now(timezone.utc)) - MARK_LIFE).isoformat()
    found = conn.execute("SELECT 1 FROM seat_answered_marks WHERE request_ref = ? AND at >= ?", (request_ref, since))
    return found.fetchone() is not None


def offer(db_path: str | None, request_ref: str, **matter: Any) -> bool:
    """The read bound's own offer of ``request_ref`` (``smd_owed_record`` ``at: read_bound``): like the no-reply
    alarm's handed request, but its row opens with :func:`bound_envelope`, nothing opens for an email the seat already
    said it answered (:func:`answered_first`, read under the offer's own ``BEGIN IMMEDIATE``), and an email already
    on a row gets the turn's mark there. True when the email is on an open row now. Never raises."""

    def answered(conn: sqlite3.Connection) -> bool:
        conn.execute("BEGIN IMMEDIATE")
        return answered_first(conn, request_ref)

    fields = {**matter, "envelope": {**(matter.get("envelope") or {}), **bound_envelope(request_ref)}}
    kind, detail = smd_owed.KIND_NO_REPLY, smd_owed.NO_REPLY_DETAIL
    if not smd_owed.record(db_path, None, kind, request_ref, detail, page=False, refuse_if=answered, **fields):
        return False
    opened(db_path, request_ref, at_bound=True)  # a row already there (a kind's) is marked too
    return True


def _mark(db_path: str, request_ref: str, now: datetime | None = None) -> bool:
    """Leave the seat's word that it answered ``request_ref`` (see the module), pruning old marks. Never raises."""
    at = now or datetime.now(timezone.utc)
    try:
        conn = smd_owed._connect(db_path)
        try:
            conn.execute(MARKS_SQL)
            conn.execute("BEGIN IMMEDIATE")
            conn.execute("DELETE FROM seat_answered_marks WHERE at < ?", ((at - MARK_LIFE).isoformat(),))
            conn.execute("INSERT OR REPLACE INTO seat_answered_marks VALUES (?, ?)", (request_ref, at.isoformat()))
            conn.execute(
                "DELETE FROM seat_answered_marks WHERE request_ref NOT IN"
                " (SELECT request_ref FROM seat_answered_marks ORDER BY at DESC LIMIT ?)",
                (MARKS_MAX,),
            )
            conn.commit()
            return True
        except sqlite3.Error:
            conn.rollback()
            raise
        finally:
            conn.close()
    except sqlite3.Error:
        logger.warning("seat_note: the answered mark of %s was not kept", request_ref[-16:], exc_info=True)
    return False


def answered(db_path: str | None, request_ref: str) -> bool:
    """The seat answered email ``request_ref`` itself after the read bound offered it: its mark is left for an offer
    still in flight (:func:`answered_first`), the row the bound opened for it is closed (:data:`ANSWERED_WHY`); on
    any other row only the email's turn mark is cleared. True when a row held it. Never raises."""
    if db_path and request_ref:
        _mark(db_path, request_ref)

    def edit(env: dict[str, Any], row: Any, _conn: Any) -> bool | str:
        turns = env.get(OPEN_KEY)
        if isinstance(turns, dict):
            env[OPEN_KEY] = {k: v for k, v in turns.items() if k != request_ref}
        bound = env.get(BOUND_KEY) == request_ref and row["request_ref"] == request_ref
        return CLOSE if bound and row["kind"] == smd_owed.KIND_NO_REPLY else True

    return _change(db_path, request_ref, edit, switch=False)


def verb(db_path: str | None, kind: str, request_ref: str, request: dict[str, Any]) -> dict[str, Any]:
    """``smd_owed_record`` for the seat's word on an email it holds (``smd_owed.SEAT_KINDS``), and for the read
    bound's offer of the email a turn still reads (overlay ``shared/whole_email.py``): only a seat with the
    whole-email option hands that over (:func:`offer`); ``handed`` False means SMD's alarm card as before."""
    if kind == smd_owed.KIND_NO_REPLY:
        matter = smd_owed.inferred_matter(request.get("matter"))
        passed = handed.whole_email_on() and offer(db_path, request_ref, **matter)
        return {"ok": True, "smd_told": False, "handed": passed}
    if kind == smd_owed.KIND_SEAT_TURN:
        return {"ok": True, "open": opened(db_path, request_ref)}
    if kind == smd_owed.KIND_SEAT_ANSWERED:
        return {"ok": answered(db_path, request_ref)}
    graph_id = str(request.get("request_graph_id") or "")
    return {"ok": True, "noted": keep(db_path, request_ref, str(request.get("text") or ""), graph_id)}


def put(env: dict[str, Any], request_ref: str, body: str, parts: list[str]) -> bool:
    """Add ``body`` to email ``request_ref``'s note in a row's envelope, after what is there and never twice, and close
    the note with ``parts``, the lines naming what SMD answers (``email_handed.smds_parts``), which the cut at
    :data:`TEXT_MAX` never takes. True when the note changed."""
    from . import email_handed  # imports this module: read at call time

    notes = [n for n in env.get(KEY) or [] if isinstance(n, dict)]
    mine = next((n for n in notes if n.get("request_ref") == request_ref), None)
    before = str((mine or {}).get("text") or "")
    lines = before.splitlines()
    told = [line for line in lines if line.startswith(email_handed.SMDS_PART)]
    said = "\n".join(line for line in lines if line not in told).strip()
    if body and body not in said:
        said = f"{said}\n\n{body}" if said else body
    after = "\n\n".join(p for p in (said[:TEXT_MAX], "\n".join(dict.fromkeys([*told, *parts]))) if p)
    if after == before:
        return False
    if mine is None:
        notes.append({"request_ref": request_ref, "text": after})
    else:
        mine["text"] = after
    env[KEY] = notes
    return True


def _write(env: dict[str, Any], row: Any, conn: sqlite3.Connection, ref: str, body: str, graph_id: str) -> bool:
    from . import email_handed

    own = str(row["request_graph_id"] or "") if row["request_ref"] == ref else ""
    return put(env, ref, body, email_handed.smds_parts(conn, ref, graph_id or own) if row["reason"] else [])


def hold(db_path: str | None, request_ref: str, text: str, graph_id: str = "") -> bool:
    """The turn handed email ``request_ref`` over (``email_handed.hand_over_email``): its note goes on the email's open
    row, whoever has it. The turn runs on, so its open mark stays. False with no such row or a failed write."""
    body = rule_said.out_of_note(db_path, request_ref, text)

    def edit(env: dict[str, Any], row: Any, conn: Any) -> bool:
        return _write(env, row, conn, request_ref, body, graph_id)

    return _change(db_path, request_ref, edit, switch=False, graph_id=graph_id, anyone=True)


def keep(db_path: str | None, request_ref: str, text: str, graph_id: str = "") -> bool:
    """The seat's turn on email ``request_ref`` ended: keep its note (if any; a later text goes after the first)
    on its open workspace row and clear the turn's open mark. True when the row is there, whatever the switch now
    says; False with no such row or a failed write. Never raises."""
    body = rule_said.out_of_note(db_path, request_ref, str(text or "").strip())

    def edit(env: dict[str, Any], row: Any, conn: Any) -> bool:
        turns = env.get(OPEN_KEY)
        ended = False
        if isinstance(turns, dict) and request_ref in turns:
            ended = True
            env[OPEN_KEY] = {k: v for k, v in turns.items() if k != request_ref}
        return _write(env, row, conn, request_ref, body, graph_id) or ended

    return _change(db_path, request_ref, edit, switch=False, graph_id=graph_id)


def still_open(envelope: Any, now: datetime | None = None) -> bool:
    """Whether a seat turn on one of the row's emails is still running and inside :data:`TURN_LIMIT`."""
    turns = envelope.get(OPEN_KEY) if isinstance(envelope, dict) else None
    if not isinstance(turns, dict):
        return False
    at = now or datetime.now(timezone.utc)
    for since in turns.values():
        try:
            began = datetime.fromisoformat(str(since))
        except ValueError:
            continue
        if began.tzinfo is not None and at - began < TURN_LIMIT:
            return True
    return False


def hold_reply(row: Any) -> None:
    """``handover_return.deliver``: refused (:data:`STILL_OPEN`) while a seat turn on one of handed request ``row``'s
    emails still runs, since its note may not be on the row yet. A quiet ending waits as work does: that turn may still
    leave a sentence about a standing rule to say."""
    from .handed_return import Refused

    if row is not None and still_open(task_intake._json(row["envelope_json"])):
        raise Refused(STILL_OPEN, STILL_OPEN_WHY)


__all__ = [
    "ANSWERED_WHY", "BOUND_KEY", "KEY", "OPEN_KEY", "STILL_OPEN", "STILL_OPEN_WHY", "TEXT_MAX", "TURN_LIMIT",
    "answered", "hold", "hold_reply", "keep", "opened", "put", "still_open", "verb",
]  # fmt: skip
