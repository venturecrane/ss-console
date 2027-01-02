"""What stops the Operator, and what lets it go again.

One row per slice of the seat's work (``customer``, ``persona``) in ``sticky_stop_state``, a small SQLite file on the
seat's own disk, so a stop survives a restart. A row is ``OK`` or ``HARD_STOP``. Three meters stop it: failed tool
calls in a row, refusals in a window, and the day's spend. A person's Pause writes the same row
(``shared/cost_breaker.py``, which also holds the table's shape and the seat's wiring). Nothing here ever lowers a
stop but :meth:`StickyStopMachine.clear`, a person's act, whose caller has already checked who they are.

Whether the seat is stopped is asked of :func:`state` (``core/enforcer/pause_state.py``), never of the rows directly.
Every stop and every clear is recorded; a record that cannot be written raises, with the stop already saved.

``WARN`` and ``SOFT_STOP`` were levels until 2026-09-02 and never restricted anything, so a row still holding one
reads as ``OK``. The thresholds are explained in docs/specs/operator/sticky-stop.md."""

from __future__ import annotations

import enum
import logging
import sqlite3
from collections.abc import Callable
from dataclasses import astuple, dataclass, field, fields, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Protocol

from core.enforcer.pause_state import Unread, rows, state

log = logging.getLogger("aie.sticky_stop")

LEGACY_LEVELS = frozenset({"WARN", "SOFT_STOP"})


class StickyStopLevel(str, enum.Enum):
    OK = "OK"
    HARD_STOP = "HARD_STOP"


class StickyStopCondition(str, enum.Enum):
    """What moved a row, as the Record and the console name it."""

    CONSECUTIVE_TOOL_FAILURES = "consecutive_tool_failures"
    REFUSAL_CASCADE = "refusal_cascade"
    COST_THRESHOLD = "cost_threshold"
    CAPTAIN_CLEAR = "captain_clear"


@dataclass(frozen=True)
class StickyStopThresholds:
    tool_failure_hard_stop: int = 8
    tool_failure_window_seconds: int = 600
    refusal_hard_stop: int = 20
    refusal_window_seconds: int = 1800
    cost_daily_cents: int = 5_000
    #: The stop is at this percentage of ``cost_daily_cents``.
    cost_hard_stop_pct: int = 200


DEFAULT_THRESHOLDS = StickyStopThresholds()


@dataclass(frozen=True)
class StickyStopState:
    """One row. The fields are the table's columns, in the order the store writes them."""

    customer: str
    persona: str
    level: StickyStopLevel
    updated_at: str
    reason: str | None = None
    condition: StickyStopCondition | None = None
    consecutive_tool_failures: int = 0
    tool_failure_window_started_at: str | None = None
    refusal_count: int = 0
    refusal_window_started_at: str | None = None
    cost_cents_today: int = 0
    cost_date: str | None = None

    def __post_init__(self) -> None:
        if not self.customer or not self.persona:
            raise ValueError("customer and persona are required")


class StickyStopError(RuntimeError):
    """The seat is stopped. Whoever catches this does not go on."""

    def __init__(self, state: StickyStopState) -> None:
        super().__init__(
            f"sticky-stop HARD_STOP active for {state.customer}/{state.persona}: {state.reason or '(no reason)'}"
        )
        self.state = state


@dataclass(frozen=True)
class StickyStopAuditRecord:
    action_type: str
    actor: str
    actor_role: str
    metadata: dict[str, Any] = field(default_factory=dict)
    skill_name: str | None = None


class StickyStopAuditSink(Protocol):
    """Writes to the Record. It raises when it could not."""

    async def write(self, record: StickyStopAuditRecord) -> None: ...


class StickyStopStore(Protocol):
    async def get(self, customer: str, persona: str) -> StickyStopState | None: ...

    async def put(self, state: StickyStopState) -> None: ...


_COLUMNS = ", ".join(f.name for f in fields(StickyStopState))
_SELECT = f"SELECT {_COLUMNS} FROM sticky_stop_state WHERE customer = ? AND persona = ?"  # noqa: S608 - the columns are StickyStopState's own fields
_UPSERT = (
    f"INSERT INTO sticky_stop_state ({_COLUMNS}) VALUES ({', '.join('?' for _ in fields(StickyStopState))}) "  # noqa: S608 - the columns are StickyStopState's own fields
    "ON CONFLICT (customer, persona) DO UPDATE SET "
    + ", ".join(f"{f.name} = excluded.{f.name}" for f in fields(StickyStopState)[2:])
)


def _stored_level(word: str) -> StickyStopLevel:
    """Never raises: an error here would stop the meters. A word nobody knows is ``unread`` to :func:`state`, which
    is what the callers that send ask."""
    if word in LEGACY_LEVELS:
        return StickyStopLevel.OK
    try:
        return StickyStopLevel(word)
    except ValueError:
        log.warning("sticky_stop: unrecognised persisted level %r; reading as OK", word)
        return StickyStopLevel.OK


class SqliteStickyStopStore:
    """Over a connection whose file already has the table."""

    def __init__(self, connection: sqlite3.Connection) -> None:
        self._conn = connection

    async def get(self, customer: str, persona: str) -> StickyStopState | None:
        found = self._conn.execute(_SELECT, (customer, persona)).fetchone()
        if found is None:
            return None
        row = StickyStopState(*found)
        return replace(
            row,
            level=_stored_level(row.level),
            condition=StickyStopCondition(row.condition) if row.condition else None,
            consecutive_tool_failures=row.consecutive_tool_failures or 0,
            refusal_count=row.refusal_count or 0,
            cost_cents_today=row.cost_cents_today or 0,
        )

    async def put(self, state: StickyStopState) -> None:
        values = [value.value if isinstance(value, enum.Enum) else value for value in astuple(state)]
        self._conn.execute(_UPSERT, values)
        self._conn.commit()


def _iso(at: datetime) -> str:
    return at.strftime("%Y-%m-%dT%H:%M:%S.") + f"{at.microsecond // 1000:03d}Z"


def _count_in_window(count: int, started_at: str | None, now: datetime, seconds: int) -> tuple[int, str]:
    """The count with this one added, and when its window began: 1 and now, when there is no window or it is over."""
    try:
        if started_at and now - datetime.fromisoformat(started_at) <= timedelta(seconds=seconds):
            return count + 1, started_at
    except ValueError:
        pass
    return 1, _iso(now)


class StickyStopMachine:
    """The meters. Each ``record_*`` saves its count, and stops the row when the count reaches its threshold."""

    def __init__(
        self,
        *,
        store: StickyStopStore,
        audit_writer: StickyStopAuditSink,
        thresholds: StickyStopThresholds = DEFAULT_THRESHOLDS,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._store = store
        self._audit = audit_writer
        self._thresholds = thresholds
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    async def get_state(self, customer: str, persona: str) -> StickyStopState:
        """The row, or an ``OK`` one that is not saved."""
        return await self._store.get(customer, persona) or StickyStopState(
            customer, persona, StickyStopLevel.OK, _iso(self._clock())
        )

    async def assert_allowed(self, *, customer: str, persona: str) -> StickyStopState:
        row = await self.get_state(customer, persona)
        if row.level is StickyStopLevel.HARD_STOP:
            raise StickyStopError(row)
        return row

    async def record_tool_failure(
        self, *, customer: str, persona: str, skill_name: str | None = None
    ) -> StickyStopState:
        row, now, limits = await self.get_state(customer, persona), self._clock(), self._thresholds
        seconds = limits.tool_failure_window_seconds
        count, began = _count_in_window(row.consecutive_tool_failures, row.tool_failure_window_started_at, now, seconds)
        return await self._save(
            replace(row, updated_at=_iso(now), consecutive_tool_failures=count, tool_failure_window_started_at=began),
            stop=count >= limits.tool_failure_hard_stop,
            condition=StickyStopCondition.CONSECUTIVE_TOOL_FAILURES,
            reason=f"consecutive_tool_failures={count} (window={seconds}s, skill={skill_name or 'unknown'})",
            skill_name=skill_name,
            measured={
                "consecutive_tool_failures": count,
                "window_seconds": seconds,
                "thresholds": {"hard_stop": limits.tool_failure_hard_stop},
            },
        )

    async def record_tool_success(self, *, customer: str, persona: str) -> StickyStopState:
        """Ends the run of failures. It does not lift a stop."""
        row = await self.get_state(customer, persona)
        if row.consecutive_tool_failures:
            row = replace(
                row,
                updated_at=_iso(self._clock()),
                consecutive_tool_failures=0,
                tool_failure_window_started_at=None,
            )
            await self._store.put(row)
        return row

    async def record_refusal(self, *, customer: str, persona: str, skill_name: str | None = None) -> StickyStopState:
        row, now, limits = await self.get_state(customer, persona), self._clock(), self._thresholds
        seconds = limits.refusal_window_seconds
        count, began = _count_in_window(row.refusal_count, row.refusal_window_started_at, now, seconds)
        return await self._save(
            replace(row, updated_at=_iso(now), refusal_count=count, refusal_window_started_at=began),
            stop=count >= limits.refusal_hard_stop,
            condition=StickyStopCondition.REFUSAL_CASCADE,
            reason=f"refusal_cascade={count} (window={seconds}s, skill={skill_name or 'unknown'})",
            skill_name=skill_name,
            measured={
                "refusal_count": count,
                "window_seconds": seconds,
                "thresholds": {"hard_stop": limits.refusal_hard_stop},
            },
        )

    async def record_cost_cents(self, *, customer: str, persona: str, amount_cents: int) -> StickyStopState:
        """Adds to the day's spend. The day is UTC."""
        if amount_cents < 0:
            raise ValueError("amount_cents must be non-negative")
        row, now = await self.get_state(customer, persona), self._clock()
        today = now.strftime("%Y-%m-%d")
        spent = amount_cents + (row.cost_cents_today if row.cost_date == today else 0)
        cap, stop_pct = self._thresholds.cost_daily_cents, self._thresholds.cost_hard_stop_pct
        return await self._save(
            replace(row, updated_at=_iso(now), cost_cents_today=spent, cost_date=today),
            stop=cap > 0 and spent * 100 >= cap * stop_pct,
            condition=StickyStopCondition.COST_THRESHOLD,
            reason=f"cost_threshold={spent}c / cap={cap}c ({spent / max(cap, 1) * 100:.0f}%)",
            measured={"cost_cents_today": spent, "cost_daily_cents_cap": cap, "hard_stop_pct": stop_pct},
        )

    async def clear(self, *, customer: str, persona: str, captain_id: str, reason: str) -> StickyStopState:
        """A person lets the row go: every count starts again except the day's spend, which was spent."""
        if not captain_id or not reason:
            raise ValueError("captain_id and reason are required for clear()")
        prior = await self.get_state(customer, persona)
        cleared = StickyStopState(
            customer,
            persona,
            StickyStopLevel.OK,
            _iso(self._clock()),
            cost_cents_today=prior.cost_cents_today,
            cost_date=prior.cost_date,
        )
        await self._store.put(cleared)
        await self._audit.write(
            StickyStopAuditRecord(
                action_type="AGENT_RESUMED",
                actor=captain_id,
                actor_role="captain",
                metadata={
                    "sticky_stop_cleared": True,
                    "customer": customer,
                    "persona": persona,
                    "from_state": prior.level.value,
                    "to_state": cleared.level.value,
                    "condition_triggered": StickyStopCondition.CAPTAIN_CLEAR.value,
                    "prior_reason": prior.reason,
                    "prior_condition": prior.condition.value if prior.condition else None,
                    "clear_reason": reason,
                },
            )
        )
        return cleared

    async def _save(
        self,
        row: StickyStopState,
        *,
        stop: bool,
        condition: StickyStopCondition,
        reason: str,
        measured: dict[str, Any],
        skill_name: str | None = None,
    ) -> StickyStopState:
        """Save the row; when this is what stops it, say why on the row and record it. A row already stopped keeps
        the reason it was first stopped for."""
        if not stop or row.level is StickyStopLevel.HARD_STOP:
            await self._store.put(row)
            return row
        stopped = replace(row, level=StickyStopLevel.HARD_STOP, reason=reason, condition=condition)
        await self._store.put(stopped)
        await self._audit.write(
            StickyStopAuditRecord(
                action_type="AGENT_STOPPED",
                actor="agent",
                actor_role="agent",
                skill_name=skill_name,
                metadata={
                    "sticky_stop_transition": True,
                    "customer": row.customer,
                    "persona": row.persona,
                    "from_state": row.level.value,
                    "to_state": stopped.level.value,
                    "condition_triggered": condition.value,
                    "reason": reason,
                    **measured,
                },
            )
        )
        return stopped


__all__ = [
    "DEFAULT_THRESHOLDS",
    "LEGACY_LEVELS",
    "SqliteStickyStopStore",
    "StickyStopAuditRecord",
    "StickyStopAuditSink",
    "StickyStopCondition",
    "StickyStopError",
    "StickyStopLevel",
    "StickyStopMachine",
    "StickyStopState",
    "StickyStopStore",
    "StickyStopThresholds",
    "Unread",
    "rows",
    "state",
]
