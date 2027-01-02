"""One listed sender cannot use up a guide seat's whole day (``sender_enrollment.daily_limit``).

The seat-wide limit counts every delivery before the sender is known, so one person practising a pitch thirty times
would leave nothing for everyone else. Here the sender is verified and no turn has started. Within their limit the
email flows on and is counted. Over it the email is dropped, a ``REPLY_HELD`` entry is written for the hourly triage
to find, and the sender gets one fixed notice that day.

A seat that does not switch enrollment on, or authors no limit, has none. An administrator is never limited. A client
champion is held to ``CHAMPION_DAILY_LIMIT`` whatever the seat authors. A day is a UTC calendar day.

The counts are in ``/opt/data/smd/sender_daily.db``, one row per sender and day, keyed by the hash of the address;
rows are kept three days, and a person's purge deletes theirs (``core/knowledge_base/person_purge.py``). A count that
cannot be kept admits the email: the limit protects spend, and must not silence someone who may write."""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from core.gatekeeper import inbound, inbound_message, receipt, sender_enrollment
from core.gatekeeper.admission import Sender
from core.gatekeeper.delivery import Delivery
from core.gatekeeper.seat import Seat
from core.recorder.contract import sender_key

from shared import agentmail_broker, send_anchor

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = "/opt/data/smd/sender_daily.db"
KEY = "daily_limit"
REASON = "sender_daily_limit"

#: The one notice an over-limit sender gets each day. Fixed; no model writes it.
NOTICE = "You have reached today's limit of messages to this address. Please write again tomorrow."

_KEEP_DAYS = 3
_CREATE = (
    "CREATE TABLE IF NOT EXISTS sender_daily ("
    " sender_hash TEXT NOT NULL,"
    " day TEXT NOT NULL,"
    " count INTEGER NOT NULL DEFAULT 0,"
    " noticed INTEGER NOT NULL DEFAULT 0,"
    " PRIMARY KEY (sender_hash, day))"
)


def db_path() -> Path:
    return Path(os.environ.get("SMD_SENDER_DAILY_DB_PATH") or DEFAULT_DB_PATH)


def authored_limit(raw_config: Any) -> int | None:
    """The limit the seat authors, or None."""
    if not sender_enrollment.enabled_in(raw_config):
        return None
    value = raw_config.get(sender_enrollment.BLOCK, {}).get(KEY)
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        return None
    return value


def limit_for(raw_config: Any, address: Any) -> int | None:
    """One sender's limit today, or None for no limit."""
    if not sender_enrollment.enabled_in(raw_config):
        return None
    return sender_enrollment.daily_limit_for(address, authored_limit(raw_config))


@dataclass(frozen=True)
class Decision:
    """``admit``: run the delivery. ``notify``: over the limit, and this is the
    first time today, so the sender gets the notice."""

    admit: bool
    notify: bool = False
    count: int = 0


ADMIT = Decision(admit=True)


def _day(now: float) -> str:
    return datetime.fromtimestamp(now, tz=timezone.utc).strftime("%Y-%m-%d")


def decide(sender_hash: str, limit: int, *, now: float | None = None, path: Path | None = None) -> Decision:
    """Count this delivery against the sender's day, or refuse it. A refused one is not counted. Never raises."""
    ts = time.time() if now is None else now
    day = _day(ts)
    target = path or db_path()
    try:
        target.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(target), timeout=5)
    except (OSError, sqlite3.Error):
        logger.error("daily_limit: the per-sender store cannot be opened; admitting", exc_info=True)
        return ADMIT
    try:
        with conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(_CREATE)
            cutoff = _day(ts - _KEEP_DAYS * 86400)
            conn.execute("DELETE FROM sender_daily WHERE day < ?", (cutoff,))
            row = conn.execute(
                "SELECT count, noticed FROM sender_daily WHERE sender_hash = ? AND day = ?",
                (sender_hash, day),
            ).fetchone()
            count, noticed = (row[0], row[1]) if row else (0, 0)
            if count < limit:
                conn.execute(
                    "INSERT INTO sender_daily (sender_hash, day, count, noticed) VALUES (?, ?, 1, 0)"
                    " ON CONFLICT(sender_hash, day) DO UPDATE SET count = count + 1",
                    (sender_hash, day),
                )
                return Decision(admit=True, count=count + 1)
            if not noticed:
                conn.execute(
                    "UPDATE sender_daily SET noticed = 1 WHERE sender_hash = ? AND day = ?",
                    (sender_hash, day),
                )
                return Decision(admit=False, notify=True, count=count)
            return Decision(admit=False, notify=False, count=count)
    except sqlite3.Error:
        logger.error("daily_limit: the per-sender store failed; admitting", exc_info=True)
        return ADMIT
    finally:
        conn.close()


def _limit_on(seat: Seat, sender: Sender, email: inbound_message.InboundMessage) -> tuple[str, int] | None:
    """The key this email is counted under and its sender's limit, or None when it is not limited. An unauthenticated
    ``From`` is an unknown sender, not this person, so it never uses up their day."""
    if not email.from_addr or not email.message_id:
        return None
    config = seat.config()
    limit = limit_for(config.raw, email.from_addr)
    if limit is None or not config.sender_on_roster(email.from_addr) or config.sender_is_admin(email.from_addr):
        return None
    key = sender_key(email.from_addr)
    return (key, limit) if key and sender.authenticated()[0] else None


def _record(seat: Seat, email: inbound_message.InboundMessage, content: str) -> None:
    """The two entries the hourly triage reads: a listed person's request arrived, and its reply is held."""
    try:
        envelope = inbound.make_envelope(
            content=content,
            source=inbound_message.PROVIDER_AGENTMAIL,
            verification=inbound.VERIFICATION_VERIFIED,
            trust_class=inbound.TRUST_CLASS_INTERNAL,
        )
        receipt.write(seat, envelope, email)
        seat.record(
            "REPLY_HELD",
            {"reason": REASON, "recipient": email.from_addr, "message_id": email.message_id},
        )
    except Exception:  # noqa: BLE001 - a missing entry costs a triage item, never the drop
        logger.warning("router: daily-limit entries not written", exc_info=True)


def settles(seat: Seat, sender: Sender, delivery: Delivery) -> bool:
    """Whether this email is over its sender's limit, and so is dropped. Never raises."""
    if sender.source != inbound_message.PROVIDER_AGENTMAIL:
        return False
    try:
        email = sender.message
        limited = _limit_on(seat, sender, email) if email is not None else None
    except Exception:  # noqa: BLE001 - what cannot be settled is admitted
        logger.debug("router: daily limit check skipped", exc_info=True)
        return False
    if email is None or limited is None:
        return False
    key, limit = limited
    decision = decide(key, limit)
    if decision.admit:
        return False
    logger.info("router: %s is over the seat's daily limit (%d); not run", email.message_id, limit)
    _record(seat, email, delivery.content)
    if decision.notify:
        try:
            anchor = send_anchor.message_anchor(email.message_id, "agentmail")
            agentmail_broker.send_reply(email.message_id, text=NOTICE, anchor=anchor)
        except Exception as exc:  # noqa: BLE001 - the entries above are the record
            logger.warning("router: daily-limit notice not sent (%s)", type(exc).__name__)
    return True
