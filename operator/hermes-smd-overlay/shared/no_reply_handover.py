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
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)


def offer(
    cards: list[dict],
    requests: list[dict],
    store: Any,
    now_s: float,
    monotonic_fn: Callable[[], float],
) -> list[dict]:
    """``cards`` less each ``no_reply`` card whose request is now the firm's workspace's.

    Each due ``no_reply`` card's request (by its internet message id) is offered
    to :func:`shared.smd_owed.hand_over_no_reply` (the broker's ``no_reply``
    hand-over). Handed over, the card is marked done in
    ``store`` (a :class:`shared.request_cards.CardStore`) and not POSTed: the
    workspace answers it, and SMD hears only if it cannot. Not handed over (the
    reason off, no broker, no message id, a refusal or a raise), the alarm goes
    to SMD as before, unless the card is ``held``: one of its replies was held,
    so SMD already has the shortfall alert, and the card is dropped unmarked so
    the next tick offers the request again. Offers stop at half the tick's
    budget (a slow broker): the cards left go to SMD as alarms, held ones aside."""
    from shared import request_cards as rc  # imports this module: read at call time
    from shared import smd_owed

    started = monotonic_fn()
    ref_of = {
        rc.card_key(str(r["vendor_message_id"]), "no_reply"): str(
            r.get("internet_message_id") or ""
        )
        for r in requests
    }
    out = []
    for card in cards:
        in_time = monotonic_fn() - started < rc.TICK_BUDGET_SECONDS / 2
        ref = ref_of.get(card["card_key"], "") if card["kind"] == "no_reply" and in_time else ""
        try:
            handed = bool(ref) and smd_owed.hand_over_no_reply(ref) is True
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


__all__ = ["offer"]
