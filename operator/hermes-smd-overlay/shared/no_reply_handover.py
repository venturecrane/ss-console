"""A request nothing answered goes to the firm's workspace before SMD hears of it (2026-12-12).

The request cards' NO REPLY alarm (``shared.request_cards``: no reply and no job
after :data:`shared.request_cards.NO_REPLY_AFTER`) was built before the
workspace hand-over existed, and so ended with a person at SMD. Each due
``no_reply`` card's request is first offered to the broker's hand-over (reason
``no_reply``, ``workspace_broker/handover.py``); a card handed over is not sent.
A request whose reply was held (2026-12-15) is offered too: the shortfall alert
that held reply raised went to a person, and nothing started the request's work.

Never raises.
"""

from __future__ import annotations

import logging
import sqlite3
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from typing import Any

logger = logging.getLogger(__name__)


#: A turn that has ended is given this long for what it already set going (a
#: reply still on its way through the broker, a job's first row) to be recorded.
TURN_SETTLES = timedelta(seconds=60)


def due(req: dict, now: datetime, replies: list[dict] | None = None) -> bool:
    """Whether a listed request is this check's if nothing has answered it: at
    once when its turn died with the gateway (``turn_lost_at``,
    ``shared.lost_turns``: nothing will answer it), :data:`TURN_SETTLES` after
    its turn ended, else :data:`shared.request_cards.NO_REPLY_AFTER` after it was
    listed or its turn last did something, whichever is later: a turn that
    keeps finishing calls is never handed over (2026-12-29: one that was filing 80 papers was, at
    half an hour, and the workspace began the same filing beside it).
    ``replies`` are the ledger's reply rows
    (``shared.request_answers.reply_rows``): when the turn's reply is queued for
    automatic release its end says nothing, and the half hour stands. The mail poller asks the same
    question before it forwards a listed email, so an email has one owner
    (``shared.msgraph_held.dealt_with``)."""
    from shared import request_answers
    from shared.request_cards import NO_REPLY_AFTER  # it imports this module

    if req.get("turn_lost_at"):
        return True
    acted = float(req.get("turn_acted_at") or 0)
    waits = [(max(float(req["received_at"]), acted), NO_REPLY_AFTER)]
    vid = str(req.get("vendor_message_id") or "")
    ended = float(req.get("turn_ended_at") or 0)
    if ended and ended >= acted and not request_answers.queued_for_release(replies or [], vid):
        waits.append((ended, TURN_SETTLES))
    return any(now - datetime.fromtimestamp(t, tz=timezone.utc) >= w for t, w in waits)


def unanswered(req: dict, replied: bool, task: bool, conn: sqlite3.Connection) -> bool:
    """Whether a listed request no hand-over row has is still nobody's to answer. ``replied``: a reply to it was sent.
    ``task``: a job was started for it; ``conn`` reads the items SMD has about it (``handed_cards.smd_items``).
    A job or an item is a part of the email being dealt with, so it settles the email only on the word of a turn that
    finished by itself and handed nothing over; and an email a turn did hand over is unanswered until a row has it,
    whatever was sent before."""
    from shared import handed_cards, request_index, smd_owed

    items = handed_cards.smd_items(conn, req)
    if smd_owed.KIND_HANDED in items:
        return False
    if req.get("handed_at"):
        return True
    return not replied and not ((task or items) and request_index.ended_itself(req))


def card(req: dict, base: dict, received: datetime, now: datetime, *, held: bool) -> dict:
    """The ``no_reply`` card of request ``req``. ``held`` (one of its replies was
    held or failed, so SMD already has the shortfall alert) marks it ``held``:
    the hand-over still reads it, and it is never POSTed (:func:`offer`). The turn's
    closing note is its ``reply_text`` (the console says it was not sent), so SMD reads what is left."""
    from shared import request_cards as rc

    made = {
        "card_key": rc.card_key(str(req["vendor_message_id"]), "no_reply"),
        "kind": "no_reply",
        **base,
        "event_at": rc._iso(now),
        "minutes": rc._minutes(received, now),
        "reply_opening": None,
        "reply_text": rc._clip(req.get("turn_note"), rc._TEXT_MAX),
        "matter": None,
        "tools": [],
        "replies": 0,
        "refused": 0,
        "failed": 0,
        "task": None,
    }
    if held:
        made["held"] = True
    return made


def offer(
    cards: list[dict],
    requests: list[dict],
    store: Any,
    now_s: float,
    monotonic_fn: Callable[[], float],
    audit_db_path: str | None = None,
) -> list[dict]:
    """``cards`` less each ``no_reply`` card whose request is now the firm's workspace's.

    Each due ``no_reply`` card's request (by its internet message id) is offered
    to :func:`shared.smd_owed.hand_over_no_reply` (the broker's ``no_reply``
    hand-over); one its turn had handed over is asked for again as that (:func:`_ask`). Handed over, the card is marked done in
    ``store`` (a :class:`shared.request_cards.CardStore`) and not POSTed: the
    workspace answers it, and SMD hears only if it cannot. Not handed over (the
    reason off, no broker, no message id, a refusal or a raise), the alarm goes
    to SMD as before, unless the card is ``held``: one of its replies was held,
    so SMD already has the shortfall alert, and the card is dropped unmarked so
    the next tick offers the request again. Offers stop at half the tick's
    budget (a slow broker): the cards left go to SMD as alarms, held ones aside.
    Each hand-over carries the one matter the thread's earlier replies named
    (``audit_db_path``'s ledger, :func:`_thread_matters`), else no matter, and the
    turn's closing text (``turn_note``) goes on its row as the seat's note."""
    from shared import request_cards as rc  # imports this module: read at call time

    started = monotonic_fn()
    vid_of = {rc.card_key(str(r["vendor_message_id"]), "no_reply"): r for r in requests}
    ref_of = {k: str(r.get("internet_message_id") or "") for k, r in vid_of.items()}
    due = {
        str(vid_of[c["card_key"]]["vendor_message_id"])
        for c in cards
        if c["kind"] == "no_reply" and c["card_key"] in vid_of
    }
    matters = _thread_matters(audit_db_path, requests, due)
    out = []
    for card in cards:
        in_time = monotonic_fn() - started < rc.TICK_BUDGET_SECONDS / 2
        ref = ref_of.get(card["card_key"], "") if card["kind"] == "no_reply" and in_time else ""
        try:
            vid = str(vid_of[card["card_key"]]["vendor_message_id"]) if ref else ""
            matter = {"matter": matters[vid]} if vid in matters else {}
            handed = bool(ref) and _ask(vid_of[card["card_key"]], ref, matter)
        except Exception:  # noqa: BLE001 - a failed hand-over sends SMD the alarm instead
            logger.warning("request_cards: the no-reply hand-over failed", exc_info=True)
            handed = False
        if handed:
            store.mark_done(card["card_key"], now_s)
        elif not card.get("held"):
            out.append(card)
        # A held card not handed over is dropped and left unmarked: SMD already
        # has the shortfall alert, and the next tick offers it again.
    return out


def _ask(req: dict, ref: str, matter: dict[str, str]) -> bool:
    """Hand request ``req`` over, with what its turn did and left (``turn_note``) for the one reply."""
    from shared import smd_owed

    vid, note = str(req["vendor_message_id"]), str(req.get("turn_note") or "")
    if req.get("handed_at"):
        return smd_owed.hand_over_email(ref, note, graph_id=vid, **matter) is True
    if smd_owed.hand_over_no_reply(ref, graph_id=vid, **matter) is not True:
        return False
    if note:
        smd_owed.seat_note(ref, note)
    return True


def _thread_matters(path: str | None, requests: list[dict], due: set[str]) -> dict[str, str]:
    """``request_answers.thread_matters`` read from the audit ledger at ``path``; {} when
    there is none to read or the read fails (the row then opens with no matter, as before)."""
    if not path or not due:
        return {}
    from shared import request_answers

    try:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        try:
            return request_answers.thread_matters(conn, requests, due)
        finally:
            conn.close()
    except Exception:  # noqa: BLE001 - no matter is the row as it opened before, never a crash
        logger.warning(
            "request_cards: the no-reply thread's matter could not be read", exc_info=True
        )
        return {}


__all__ = ["TURN_SETTLES", "card", "due", "offer", "unanswered"]
