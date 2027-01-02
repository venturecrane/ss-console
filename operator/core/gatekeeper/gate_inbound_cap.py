"""The last word before a verified delivery wakes the agent: is the Operator paused, and is the day's count used up?

A paused Operator is woken by nothing until it is cleared. Otherwise at most ``safety.sticky_stop.inbound_daily_cap``
deliveries wake it in a UTC day (200 unless the seat says). Only verified deliveries get here, so nobody without a
vendor's key can use the day up, and only the ones that go through are counted against it.

A parked delivery is acknowledged to the vendor, counted in its own column and recorded, and it stays parked when the
entry cannot be written. A fault in the counter itself forwards: this bounds spend, and the signature is the wall."""

from __future__ import annotations

import datetime as dt
import logging
import os
import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.enforcer.pause import StickyStopLevel
from core.recorder.contract import agent_event_params
from core.recorder.table import INSERT_SQL

from shared import cost_breaker, customer_config

logger = logging.getLogger(__name__)

DEFAULT_INBOUND_DAILY_CAP = 200
DEFAULT_CAP_DB_PATH = "/opt/data/smd-gate/wake_counter.db"
PAUSED = "sticky_stop_hard_stop"
DAY_USED_UP = "inbound_daily_cap"

_CREATE_SQL = """
CREATE TABLE IF NOT EXISTS wake_counter (
  date          TEXT PRIMARY KEY,   -- UTC YYYY-MM-DD
  routed_count  INTEGER NOT NULL DEFAULT 0,
  parked_count  INTEGER NOT NULL DEFAULT 0
)
"""
_COUNT_ROUTED = "UPDATE wake_counter SET routed_count = routed_count + 1 WHERE date = ?"
_COUNT_PARKED = "UPDATE wake_counter SET parked_count = parked_count + 1 WHERE date = ?"


def _utc_today() -> str:
    return dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%d")


def resolve_inbound_cap(config: Any) -> int:
    """The seat's cap. A malformed one is the default, never no cap."""
    try:
        authored = config.sticky_stop.get("inbound_daily_cap") if config is not None else None
        cap = DEFAULT_INBOUND_DAILY_CAP if authored is None else int(authored)
        if cap <= 0:
            raise ValueError("inbound_daily_cap must be positive")
        return cap
    except Exception as exc:  # noqa: BLE001 - an unreadable limit is the default one
        logger.warning("gate-cap: invalid inbound_daily_cap; using %s: %s", DEFAULT_INBOUND_DAILY_CAP, exc)
        return DEFAULT_INBOUND_DAILY_CAP


def default_cap_resolver() -> int:
    """The cap as the settings stand now."""
    try:
        return resolve_inbound_cap(customer_config.CustomerConfig.from_volume())
    except Exception:  # noqa: BLE001 - unreadable settings are the default cap
        return DEFAULT_INBOUND_DAILY_CAP


class InboundWakeGuard:
    """One per gate process."""

    def __init__(
        self,
        *,
        cap_resolver: Callable[[], int],
        audit_client: Any = None,
        db_path: str | None = None,
        breaker_level_fn: Callable[[], str | None] | None = None,
        today_fn: Callable[[], str] | None = None,
    ) -> None:
        self._cap_resolver = cap_resolver
        self._audit_client = audit_client
        self._path = Path(db_path or os.environ.get("SMD_GATE_CAP_DB_PATH") or DEFAULT_CAP_DB_PATH)
        self._breaker_level = breaker_level_fn or cost_breaker.read_level
        self._today = today_fn or _utc_today
        self._conn: sqlite3.Connection | None = None

    def check(self, *, route: str, request_id: str) -> tuple[bool, str | None]:
        """Whether to forward one verified delivery, and why not. True has counted it."""
        if self._is_paused():
            try:
                self._count(cap=0)
            except Exception as exc:  # noqa: BLE001 - the count never decides a paused delivery
                logger.warning("gate-cap: park counter failed: %s", exc)
            self._record_park(route, request_id, PAUSED, {})
            return False, PAUSED
        try:
            cap = int(self._cap_resolver())
            routed = self._count(cap=cap)
        except Exception as exc:  # noqa: BLE001 - a broken counter drops no delivery
            logger.error("gate-cap: counter failed (forwarding uncounted): %s", exc)
            return True, None
        if routed < cap:
            return True, None
        logger.warning("gate-cap: daily cap reached (%s/%s); parked %s/%s", routed, cap, route, request_id)
        self._record_park(route, request_id, DAY_USED_UP, {"routed_today": routed, "cap": cap})
        return False, DAY_USED_UP

    def _is_paused(self) -> bool:
        try:
            return self._breaker_level() == StickyStopLevel.HARD_STOP.value
        except Exception as exc:  # noqa: BLE001 - a level that will not read is not a pause
            logger.warning("gate-cap: breaker level read failed (treating OK): %s", exc)
            return False

    def _connection(self) -> sqlite3.Connection:
        if self._conn is None:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            conn = sqlite3.connect(str(self._path), check_same_thread=False)
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute(_CREATE_SQL)
            conn.commit()
            self._conn = conn
        return self._conn

    def _count(self, *, cap: int) -> int:
        """Count one delivery: as routed under ``cap``, as parked at it. Returns how many were routed before it."""
        day = (self._today(),)
        with self._connection() as conn:
            conn.execute("INSERT INTO wake_counter(date) VALUES (?) ON CONFLICT(date) DO NOTHING", day)
            routed = int(conn.execute("SELECT routed_count FROM wake_counter WHERE date = ?", day).fetchone()[0])
            conn.execute(_COUNT_ROUTED if routed < cap else _COUNT_PARKED, day)
        return routed

    def _record_park(self, route: str, request_id: str, reason: str, extra: dict[str, int]) -> None:
        if self._audit_client is None:
            logger.warning("gate-cap: parked %s/%s (%s); no audit client, log only", route, request_id, reason)
            return
        metadata = {"gate_inbound_park": True, "reason": reason, "route": route, "request_id": request_id, **extra}
        try:
            params = agent_event_params(action_type="INVARIANT_VIOLATION", metadata=metadata)
            self._audit_client.execute(INSERT_SQL, *params)
        except Exception as exc:  # noqa: BLE001 - the delivery stays parked without its entry
            logger.error("gate-cap: park entry not written for %s/%s (%s): %s", route, request_id, reason, exc)
