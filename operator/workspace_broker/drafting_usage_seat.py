"""The drafting cost limit on its seat: the setting with the cycle's figures, the firm's administrators, SMD's page, and
the hold on new drafting.

A request waits from the workspace's first read of its row, before it is claimed, so nothing of it has begun. Its next
read after the amount is approved, or the next cycle starts, releases it, and its deadline runs from then. Anything that
cannot be read holds nothing."""

from __future__ import annotations

import json
import logging
import sqlite3
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from records_contract import both_names

from . import delivery_proof, handover, handover_return, library_stock_verbs, seat_config
from . import drafting_usage as rules
from . import drafting_usage_store as store
from .broker_context import BrokerContext
from .cycle_window import Window
from .participant_fence import LANE_DRAFTING_COST, seat_facts
from .recipient_policy import normalize_address

logger = logging.getLogger(__name__)

UNREAD, EMAIL_FAILED = "drafting_limit_unread", "drafting_email_failed"
#: The word a held row is answered with (``document_deliverables/plumbing``: ``AWAITING``).
AWAITING = "awaiting_approval"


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


def read(broker: BrokerContext, at: str = "") -> Seat | None:
    """None on a seat whose firm has no limit. Raises when the setting, the cycle or the costs cannot be read."""
    settings = rules.settings_from_customer_yaml(broker.customer_path)
    if settings is None:
        return None
    at, db = at or now(), str(broker.audit_db_path)
    window = rules.cycle_of(at, broker.customer_path)
    return Seat(db, settings, window, *store.cycle_totals(db, window, settings), at)


def administrators(customer_path: Path) -> list[str]:
    """The firm's own, never SMD's: the people the two emails may reach."""
    return sorted(seat_facts(customer_path).lanes[LANE_DRAFTING_COST])


def names(customer_path: Path) -> dict[str, str]:
    """Each administrator's first name by address, in the order the firm's settings list its people."""
    doc = seat_config.load(customer_path, encoding="utf-8", on_missing="raise") or {}
    found = {normalize_address(u.get("email") or ""): str(u.get("full_name") or "") for u in doc.get("users") or []}
    admins = administrators(customer_path)
    return {who: name.split()[0] for who, name in found.items() if who in admins and name}


def zone(customer_path: Path) -> str:
    doc = seat_config.load(customer_path, encoding="utf-8", on_missing="raise") or {}
    return str((doc.get("business_hours") or {}).get("timezone") or "UTC")


def library_kinds() -> frozenset[str]:
    """The kinds in the firm's accepted library; none when it cannot be read, and then no free word is kept."""
    try:
        doc = json.loads(library_stock_verbs.ledger_path().read_text(encoding="utf-8"))
        return frozenset(str(e["kind"]) for e in doc["entries"] if e.get("kind"))
    except (OSError, ValueError, LookupError):
        return frozenset()


def page_once(broker: BrokerContext, code: str, about: str, detail: str) -> None:
    """SMD told, once a month for one ``code`` and ``about``. Never raises: what it is told of goes on all the same."""
    try:
        since = handover.stamp(datetime.now(timezone.utc) - timedelta(days=31))
        with closing(sqlite3.connect(str(broker.audit_db_path), timeout=5.0)) as conn:
            told = conn.execute(
                "SELECT 1 FROM audit_log WHERE action_type = ? AND ts >= ? "  # noqa: S608 - the field's name is this file's own word
                f"AND json_extract(metadata, '$.code') = ? AND {both_names.sql('job_id')} = ?",
                (delivery_proof.AUDIT_TYPE, since, code, about),
            ).fetchone()
        if told is None:
            delivery_proof.append_alert(broker, lane="drafting", job_id=about, code=code, detail=detail)
    except Exception:
        logger.exception("drafting usage: SMD could not be paged (%s)", code)


def unread(broker: BrokerContext, exc: Exception) -> None:
    why = f"{type(exc).__name__}: the drafting cost limit or its costs cannot be read; nothing waits until it is fixed"
    page_once(broker, UNREAD, rules.BLOCK, why)


def row(broker: BrokerContext, db: str, owed_id: str) -> dict[str, Any]:
    """The request's row as the workspace reads it: claimed, or not begun and with :data:`AWAITING`. Where the firm has
    a limit it also carries ``delivered_in_thread``, the documents of ours its thread held before it began."""
    owed, held, more = handover_return.read_open(db, owed_id), False, {}
    try:
        if limit := read(broker):
            kinds, before = store.work_kinds(owed), owed["claimed_at"] or limit.at
            with closing(store.connect(db)) as conn:
                earlier = store.delivered_before(
                    conn, owed["id"], owed["conversation_id"], before, limit.settings.work_kinds
                )
            more = {"delivered_in_thread": earlier}
            begun, follows = bool(owed["claimed_at"]), bool(earlier)
            held = rules.waits(kinds, begun=begun, follows_delivery=follows, t=limit.totals, settings=limit.settings)
    except Exception as exc:  # noqa: BLE001 - what cannot be read holds nothing, and SMD is told
        unread(broker, exc)
    if held or owed["hold_at"]:
        since = (owed["hold_at"] or now()) if held else ""
        due = owed["deadline_at"] if held else handover.deadline_from(reason=owed["reason"])
        with closing(store.connect(db)) as conn, conn:
            conn.execute("UPDATE smd_owed SET hold_at = ?, deadline_at = ? WHERE id = ?", (since, due, owed["id"]))
    got = handover_return.read_row(db, owed_id, claim=not held)
    return {**got, **more, **({"seat_paused": AWAITING} if held else {})}
