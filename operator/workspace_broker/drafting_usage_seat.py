"""What the drafting cost limit reads of its seat: the setting, the cycle's figures, the administrators, SMD's page."""

from __future__ import annotations

import json
import logging
import sqlite3
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from . import delivery_proof, handover, library_stock_verbs
from . import drafting_usage as rules
from . import drafting_usage_store as store
from . import seat_config
from .broker_context import BrokerContext
from .cycle_window import Window
from .participant_fence import SMD_DOMAINS, seat_facts
from .recipient_policy import domain_of, normalize_address

logger = logging.getLogger(__name__)

UNREAD, UNPRICED, UNKNOWN_STEP = "drafting_limit_unread", "usage_unpriced", "usage_step_unknown"
EMAIL_FAILED, HELD_LATE = "drafting_email_failed", "drafting_held_late"
#: SMD hears of one thing once in this long.
_AGAIN = timedelta(days=31)


@dataclass(frozen=True)
class Seat:
    """The limit as it stands at one moment."""

    db: str
    settings: rules.Settings
    window: Window
    totals: rules.Totals
    opening: dict[str, Any] | None
    at: str


def now() -> str:
    return handover.stamp(datetime.now(timezone.utc))


def db_of(broker: BrokerContext) -> str:
    if not broker.audit_db_path:
        raise ValueError("no audit database on this broker")
    return str(broker.audit_db_path)


def read(broker: BrokerContext, at: str = "") -> Seat | None:
    """None on a seat whose firm has no limit. Raises when the setting, the cycle or the costs cannot be read."""
    settings = rules.settings_from_customer_yaml(broker.customer_path)
    if settings is None:
        return None
    at, db = at or now(), db_of(broker)
    window = rules.cycle_of(at, broker.customer_path)
    t, opening = store.cycle_totals(db, window, settings)
    return Seat(db, settings, window, t, opening, at)


def administrators(customer_path: Path) -> list[str]:
    """The firm's own: SMD's address on ``scope.admins`` is not one."""
    return sorted(a for a in seat_facts(customer_path).admins if domain_of(a) not in SMD_DOMAINS)


def names(customer_path: Path) -> dict[str, str]:
    """Each administrator's first name by address, in the order the firm's settings list its people."""
    doc = seat_config.load(customer_path, encoding="utf-8", on_missing="raise") or {}
    admins, users = set(administrators(customer_path)), doc.get("users")
    found = {
        normalize_address(str(u.get("email") or "")): str(u.get("full_name") or "").split()
        for u in (users if isinstance(users, list) else [])
        if isinstance(u, dict)
    }
    return {who: name[0] for who, name in found.items() if who in admins and name}


def zone(customer_path: Path) -> str:
    doc = seat_config.load(customer_path, encoding="utf-8", on_missing="raise") or {}
    hours = doc.get("business_hours")
    return str((hours.get("timezone") if isinstance(hours, dict) else "") or "UTC")


def library_kinds() -> frozenset[str]:
    """The kinds in the firm's accepted library; none when it cannot be read, and then no free word is kept."""
    try:
        doc = json.loads(library_stock_verbs.ledger_path().read_text(encoding="utf-8"))
        return frozenset(str(e["kind"]) for e in doc["entries"] if e.get("kind"))
    except (OSError, ValueError, LookupError, TypeError, AttributeError):
        return frozenset()


def page_once(broker: BrokerContext, code: str, about: str, detail: str) -> None:
    """SMD told, once for one ``code`` and ``about``. Never raises: what it is told of goes on all the same."""
    try:
        since = handover.stamp(datetime.now(timezone.utc) - _AGAIN)
        conn = sqlite3.connect(db_of(broker), timeout=5.0)
        try:
            told = conn.execute(
                "SELECT 1 FROM audit_log WHERE action_type = ? AND ts >= ? "
                "AND json_extract(metadata, '$.code') = ? AND json_extract(metadata, '$.job_id') = ?",
                (delivery_proof.AUDIT_TYPE, since, code, about),
            ).fetchone()
        finally:
            conn.close()
        if told is None:
            delivery_proof.append_alert(broker, lane="drafting", job_id=about, code=code, detail=detail)
    except Exception:
        logger.exception("drafting usage: SMD could not be paged (%s)", code)


def unread(broker: BrokerContext, exc: Exception) -> None:
    logger.warning("drafting usage: the limit could not be read (%s)", type(exc).__name__)
    detail = (
        f"{type(exc).__name__}: the drafting cost limit or its costs cannot be read; nothing waits until it is fixed"
    )
    page_once(broker, UNREAD, rules.BLOCK, detail)
