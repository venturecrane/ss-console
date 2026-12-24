"""A reply that did not go out, told; and one whose answer was lost, counted once the broker says it went.

THE FAILURE (:func:`send_failed`, moved here from the plugin's ``__init__``). A reply that did not go out writes
``REPLY_FAILED``, tells the turn exactly as a hold is told, and pages SMD through the notifier holds use.

THE LOST ANSWER (2026-12-23). The seat's call to the broker can time out while the broker is still sending: the
reply reaches the person, the broker writes ``CONFIRM_SEND_DISPATCHED``, and the seat records only ``REPLY_FAILED``
(outcome unknown). Everything that keys off a sent reply hung on the ``REPLY_SENT`` path that never ran: the owed row
of a reply that promised a follow-up, the request card's opening, the read-back binding and the help line's mark,
the rest of a reply's files, the working drafts' removal. So each Graph reply carries a nonce (``dispatch_ref``,
:func:`new_ref`) on the broker's dispatch row; an outcome-unknown send is :meth:`Unconfirmed.mark`-ed and kept with
everything the one sent path needs (:meth:`Unconfirmed.keep`), and each pass of the held-reply sweeper asks the
broker by that nonce (:func:`settle_once`, verb ``reply_dispatched``). Sent: ``relay_sent.sent`` runs once, so every
consequence happens exactly as for a reply whose answer came back. Not sent by :data:`SETTLE_SECONDS`: dropped, and
the ``REPLY_FAILED`` row and its page stand. A broker that cannot be asked is asked again next pass.

Plugin names are read through ``_plugin`` at call time, as ``relay_sent`` reads them.
"""

from __future__ import annotations

import logging
import sys
import threading
import time
import uuid
from collections.abc import Callable
from types import ModuleType
from typing import Any

from shared import msgraph_broker

_PACKAGE = __name__.rpartition(".")[0]
#: The plugin module this copy serves (see ``relay_checks._plugin``).
_plugin: ModuleType = sys.modules[_PACKAGE]
logger = logging.getLogger(_PACKAGE)

#: How long a reply whose answer was lost is looked for in the broker's ledger, from when it was kept. The
#: broker writes its row when the vendor call returns, well inside this; past it the failure stands.
SETTLE_SECONDS = 600.0
#: The most lost answers kept at once: each is one reply, and more than a few at once is an outage SMD is paged on.
MAX_KEPT = 64
#: What ``relay_sent.sent`` records as the sent id when the broker resolved none (as ``_send_msgraph_reply`` does).
NO_ID = "(sent via msgraph, id unavailable)"


def new_ref() -> str:
    """A fresh per-send nonce, the shape the broker keeps (``digest_ref.DISPATCH_REF_RE``)."""
    return uuid.uuid4().hex


class Unconfirmed:
    """The replies whose broker answer was lost, by nonce, with the arguments of the one sent path."""

    def __init__(
        self, ttl: float = SETTLE_SECONDS, clock: Callable[[], float] = time.monotonic
    ) -> None:
        self._ttl = ttl
        self._clock = clock
        self._lock = threading.Lock()
        self._marked: set[str] = set()
        self._kept: dict[str, tuple[float, tuple[Any, ...]]] = {}

    def mark(self, ref: str) -> None:
        """The send under ``ref`` ended with its outcome unknown (the transmit step's lost-answer branch)."""
        if ref:
            with self._lock:
                self._marked.add(ref)

    def keep(self, ref: str, sent_args: tuple[Any, ...]) -> bool:
        """Keep ``sent_args`` (``relay_sent.sent``'s, ``sent_id`` set aside) for ``ref`` if it was marked."""
        with self._lock:
            if ref not in self._marked:
                return False
            self._marked.discard(ref)
            if len(self._kept) >= MAX_KEPT:
                return False
            self._kept[ref] = (self._clock() + self._ttl, sent_args)
            return True

    def due(self) -> list[tuple[str, bool]]:
        """Each kept nonce, and whether its time is up."""
        now = self._clock()
        with self._lock:
            return [(ref, now >= deadline) for ref, (deadline, _a) in self._kept.items()]

    def take(self, ref: str) -> tuple[Any, ...] | None:
        """The kept arguments for ``ref``, removed: the one caller that gets them runs the sent path."""
        with self._lock:
            kept = self._kept.pop(ref, None)
        return kept[1] if kept else None


def settle_once(
    store: Unconfirmed,
    ask: Callable[[str], str | None] | None = None,
    sent: Callable[..., None] | None = None,
) -> int:
    """Ask the broker about each kept reply; run the sent path once for each that went. Returns how many. Never raises."""
    ask = ask or msgraph_broker.reply_dispatched
    done = 0
    for ref, expired in store.due():
        try:
            sent_id = ask(ref)
        except Exception as exc:  # noqa: BLE001 - could not ask is asked again, never "not sent"
            logger.warning(
                "hermes-smd-reply: a lost reply's dispatch could not be read (%s)",
                type(exc).__name__,
            )
            sent_id = None
            if not expired:
                continue
        if sent_id is None:
            if expired and store.take(ref) is not None:
                logger.warning(
                    "hermes-smd-reply: a lost reply was not found sent; its failure stands"
                )
            continue
        args = store.take(ref)
        if args is None:
            continue
        try:
            (sent or _plugin._relay_sent)(*_with_sent_id(args, sent_id or NO_ID))
            done += 1
        except Exception:  # noqa: BLE001 - its trace_incomplete told and paged; logged, never raised
            logger.warning("hermes-smd-reply: a confirmed reply's record faulted", exc_info=True)
    return done


def _with_sent_id(args: tuple[Any, ...], sent_id: str) -> tuple[Any, ...]:
    """``relay_sent.sent``'s arguments: the first seven kept, then the sent id, then the last three."""
    return (*args[:7], sent_id, *args[7:])


def send_failed(
    why: str,
    origin: Any,
    *,
    adapter: str = "",
    sender_class: str = "unclassified",
    body_digest: str = "",
    matter_ref: str | None = None,
    notice_reason: str = "",
) -> None:
    """A reply that did not go out: the row, the telling, and the page.

    Until this existed a failed transmit wrote ``REPLY_FAILED`` and nothing else, so the agent read
    ``create_draft -> ok`` and the person who wrote in heard nothing: the ss-console#2367 silence, reached through
    the transport instead of a gate. A failure is told exactly as a hold is (the notice the transform hook appends
    to the draft's result) and paged through the same notifier holds use. ``notice_reason`` names a failure the
    model is told something else about (``promise_unrecorded``); the page keeps the one closed reason. Never raises.
    """
    try:
        recipient, device = _plugin._reply_recipient(origin)
        _plugin._emit_reply_event(
            action_type="REPLY_FAILED",
            metadata={
                "reason": why,
                "adapter": adapter,
                "recipient": recipient,
                "message_id": origin.message_id,
                **device,
            },
            matter_ref=matter_ref,
        )
        _plugin._HOLD_NOTICES.record(
            tool_call_id=getattr(_plugin._CURRENT_CALL, "tool_call_id", "") or "",
            reason=notice_reason or _plugin._SEND_FAILED_REASON,
            recipient=recipient,
            message_id=origin.message_id,
        )
        _plugin._notify_hold(
            reason=_plugin._SEND_FAILED_REASON,
            sender=recipient,
            sender_class=sender_class,
            adapter=adapter,
            message_id=origin.message_id,
            body_digest=body_digest,
        )
    except Exception as exc:  # noqa: BLE001 - telling must never break the hook
        logger.warning("hermes-smd-reply: send failure not surfaced (%s)", exc)


__all__ = [
    "MAX_KEPT",
    "NO_ID",
    "SETTLE_SECONDS",
    "Unconfirmed",
    "new_ref",
    "send_failed",
    "settle_once",
]
