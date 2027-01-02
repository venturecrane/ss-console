"""Cost circuit breaker glue — ADR 0062, ss-console #1661.

Binds the sticky_stop state machine (``core/enforcer/pause.py``) to
this Machine's runtime: Machine-local SQLite persistence on the Fly volume,
audit emission through the broker-owned ledger, and thresholds authored in
``customer.yaml safety.sticky_stop`` (platform defaults apply when
unauthored — an integrity control per ADR 0035, not a client entitlement).

Three consumers:

* The interactive meter (``shared/interactive_cost_meter.py``) — records each
  turn's estimated cents at ``post_llm_call``.
* The sealed reader (``shared/sealed_reader.py``) — asserts the breaker before
  its model call and records the call's cents after it.
* The webhook gate (``webhook_gate.py``) — reads the level (read-only) and
  refuses to wake the agent while HARD_STOP is pinned, so a spend trip
  or Captain stop parks inbound work too.

The interactive turn seam has no token counts (the Hermes ``post_llm_call``
hook passes ``model`` but no usage), so exact interactive enforcement is
blocked on an upstream usage kwarg — named in ADR 0062, tracked separately.
The gate's inbound daily wake cap bounds that path in the meantime.

LEARNING IS NOT ANSWERING. What the seat reads after a reply, to keep what a person said (``own_reply``,
``stated_rules.keep_held``), is paid inside :func:`learning`: from a share of this same cap
(``safety.sticky_stop.learning_share_pct``), kept under its own persona row beside the seat's. It is counted in the
seat's day like any spend, it waits for the next day once its share is used or half the cap is, and its charge never
takes the seat to HARD_STOP, so it can never be why a client is not answered.

Persistence path: ``/opt/data/smd/sticky_stop.db`` (hermes-writable; the
root-owned gate opens it read-only). Overridable via
``SMD_STICKY_STOP_DB_PATH`` for tests — declared in contracts/consumes.yaml.
"""

from __future__ import annotations

import asyncio
import contextlib
import contextvars
import dataclasses
import functools
import logging
import os
import sqlite3
import tempfile
import threading
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from core.enforcer import pause
from core.enforcer.pause import (
    DEFAULT_THRESHOLDS,
    LEGACY_LEVELS,
    SqliteStickyStopStore,
    StickyStopAuditRecord,
    StickyStopError,
    StickyStopLevel,
    StickyStopMachine,
    StickyStopState,
    StickyStopThresholds,
)

from shared import seat_config
from shared.audit_contract import INSERT_SQL, build_audit_params
from shared.ids import iso_utc, ulid

logger = logging.getLogger(__name__)

DEFAULT_DB_PATH = "/opt/data/smd/sticky_stop.db"

#: Learning's own row, its share of the daily cap in percent when none is authored, and how much of the cap the seat
#: may have used, by anything, before learning waits.
LEARNING, LEARNING_SHARE_PCT, SEAT_USED_PCT = "_learning", 10, 50
_LEARNING_NOW: contextvars.ContextVar[bool] = contextvars.ContextVar("learning_now", default=False)

# The one home of this table's shape. Nothing else creates it (as with the
# audit plugin's ensure_schema, ss-console #1285), so the glue creates it idempotently on first open.
_CREATE_TABLE_SQL = """
CREATE TABLE IF NOT EXISTS sticky_stop_state (
  customer                          TEXT NOT NULL,
  persona                           TEXT NOT NULL,
  level                             TEXT NOT NULL DEFAULT 'OK',
  updated_at                        TEXT NOT NULL,
  reason                            TEXT,
  condition                         TEXT,
  consecutive_tool_failures         INTEGER NOT NULL DEFAULT 0,
  tool_failure_window_started_at    TEXT,
  refusal_count                     INTEGER NOT NULL DEFAULT 0,
  refusal_window_started_at         TEXT,
  cost_cents_today                  INTEGER NOT NULL DEFAULT 0,
  cost_date                         TEXT,
  PRIMARY KEY (customer, persona)
)
"""


def db_path() -> str:
    """Resolve the breaker state file path (env override for tests)."""
    return os.environ.get("SMD_STICKY_STOP_DB_PATH") or DEFAULT_DB_PATH


class AuditLedgerSink:
    """Adapts StickyStopAuditRecord onto the Machine's audit ledger.

    Writes through the same transport the audit plugin uses
    (``shared.audit_client.audit_client_from_env`` — broker-owned ledger in
    production, direct file binding in legacy/test). Write failures raise:
    a transition the substrate cannot record is a transition that did not
    safely happen (issue #891 invariant); the state-machine callers treat
    that as the trip standing.
    """

    def __init__(self, client: Any) -> None:
        self._client = client

    async def write(self, record: StickyStopAuditRecord) -> None:
        params = build_audit_params(
            row_id=ulid(),
            ts=iso_utc(),
            action_type=record.action_type,
            actor=record.actor,
            actor_role=record.actor_role,
            skill_name=record.skill_name,
            metadata=record.metadata,
        )
        self._client.execute(INSERT_SQL, *params)


def thresholds_from_config(config: Any) -> StickyStopThresholds:
    """Build thresholds from a CustomerConfig, defaulting when unauthored.

    Only ``cost_cap_daily_cents`` is customer-authorable in v1 (ADR 0062 §5);
    the hard-stop percentage (200) is platform semantics. A malformed value
    fails toward the platform default rather than fail-open. The warn/soft
    percentages went with the states they named (2026-09-02).
    """
    authored: int | None = None
    try:
        block = config.sticky_stop if config is not None else {}
        raw = block.get("cost_cap_daily_cents")
        if raw is not None:
            authored = int(raw)
            if authored <= 0:
                raise ValueError("cost_cap_daily_cents must be positive")
    except Exception as exc:  # noqa: BLE001 — default, never fail-open
        logger.warning(
            "cost_breaker: invalid safety.sticky_stop.cost_cap_daily_cents; "
            "using platform default %s: %s",
            DEFAULT_THRESHOLDS.cost_daily_cents,
            exc,
        )
        authored = None
    if authored is None:
        return DEFAULT_THRESHOLDS
    from dataclasses import replace

    return replace(DEFAULT_THRESHOLDS, cost_daily_cents=authored)


def learning_share_pct(config: Any) -> int:
    """``safety.sticky_stop.learning_share_pct``, 0 (no learning) to the part of the cap learning waits at; the
    default when unauthored or malformed."""
    try:
        raw = (config.sticky_stop if config is not None else {}).get("learning_share_pct")
        if raw is None:
            return LEARNING_SHARE_PCT
        if type(raw) is int and 0 <= raw <= SEAT_USED_PCT:
            return raw
        why: Any = f"{raw!r} is not a whole number from 0 to {SEAT_USED_PCT}"
    except Exception as exc:  # noqa: BLE001 - the default is the bound
        why = exc
    logger.warning(
        "cost_breaker: safety.sticky_stop.learning_share_pct: %s; using the default", why
    )
    return LEARNING_SHARE_PCT


class CostBreaker:
    """Per-process handle on the breaker: sync facade over the async machine.

    The callers are synchronous; sticky_stop is async.
    Each call runs on a private event loop. SQLite serializes writers via
    the connection's busy timeout; state is one row per (customer, persona)
    and the write rate is about one per turn, so contention is negligible.
    """

    def __init__(
        self,
        *,
        customer: str,
        persona: str,
        machine: StickyStopMachine,
        thresholds: StickyStopThresholds = DEFAULT_THRESHOLDS,
        learning_pct: int = LEARNING_SHARE_PCT,
    ) -> None:
        self._thresholds, self._learning_pct = thresholds, learning_pct
        self._customer = customer
        self._persona = persona
        self._machine = machine
        self._lock = threading.Lock()

    def _run(self, coro):
        with self._lock:
            return asyncio.run(coro)

    def record_cost_cents(self, amount_cents: int) -> StickyStopState:
        """Record spend; returns the (possibly transitioned) state."""
        return self._run(
            self._machine.record_cost_cents(
                customer=self._customer,
                persona=self._persona,
                amount_cents=amount_cents,
            )
        )

    def record_tool_failure(self, skill_name: str | None = None) -> StickyStopState:
        """Record one failed tool call. Climbs the consecutive-failure ladder."""
        return self._run(
            self._machine.record_tool_failure(
                customer=self._customer,
                persona=self._persona,
                skill_name=skill_name,
            )
        )

    def record_tool_success(self) -> StickyStopState:
        """Record one successful tool call; resets the consecutive-failure streak.

        NOT optional, and not symmetry for its own sake. The ladder counts
        CONSECUTIVE failures, so a caller that records failures and never
        successes turns every seat into a slow march toward HARD_STOP —
        the streak would only ever climb, and an Operator that failed eight
        calls across eight healthy days would stop as if it had looped. The
        failure and success arms must be fed from the same signal or neither
        should be fed at all.
        """
        return self._run(
            self._machine.record_tool_success(
                customer=self._customer,
                persona=self._persona,
            )
        )

    def record_refusal(self, skill_name: str | None = None) -> StickyStopState:
        """Record one trust-ceiling refusal. Climbs the refusal-cascade ladder."""
        return self._run(
            self._machine.record_refusal(
                customer=self._customer,
                persona=self._persona,
                skill_name=skill_name,
            )
        )

    def assert_allowed(self) -> StickyStopState:
        """Raise StickyStopError when HARD_STOP is pinned; else return state."""
        return self._run(
            self._machine.assert_allowed(
                customer=self._customer,
                persona=self._persona,
            )
        )

    async def _spent(self, persona: str) -> int:
        """What ``persona`` has spent today, in cents; the stored day is UTC, as ``record_cost_cents`` keeps it."""
        state = await self._machine.get_state(self._customer, persona)
        return state.cost_cents_today if state.cost_date == iso_utc()[:10] else 0

    def may_learn(self) -> bool:
        """Whether learning may spend now. Never raises: what could not be read is no."""
        cap = self._thresholds.cost_daily_cents
        try:
            self.assert_allowed()
            seat, learned = self._run(self._spent(self._persona)), self._run(self._spent(LEARNING))
        except Exception:  # noqa: BLE001 - stopped, or unread
            return False
        return seat * 100 < cap * SEAT_USED_PCT and learned * 100 < cap * self._learning_pct

    def record_learning_cents(self, amount_cents: int) -> None:
        """Record what learning spent, against its share and in the seat's day, where it stops one cent short of the
        hard stop: the next real turn's own charge is what may cross it."""

        async def record() -> None:
            stop = self._thresholds.cost_daily_cents * self._thresholds.cost_hard_stop_pct
            for persona in (LEARNING, self._persona):  # its own row has the same ladder
                room = -(-stop // 100) - 1 - await self._spent(persona)
                if (counted := min(amount_cents, room)) > 0:
                    await self._machine.record_cost_cents(
                        customer=self._customer, persona=persona, amount_cents=counted
                    )

        self._run(record())


@contextlib.contextmanager
def learning() -> Iterator[bool]:
    """What is read in here is learning, and is charged as such. Yields whether there is anything left for it now:
    asked once, before a piece of work, so that work is finished."""
    breaker = seat_breaker()
    before = _LEARNING_NOW.set(True)
    try:
        yield breaker is not None and breaker.may_learn()
    finally:
        _LEARNING_NOW.reset(before)


def record_call(breaker: CostBreaker, cents: int) -> None:
    """Record one model call the overlay made itself, as learning when it was."""
    record = breaker.record_learning_cents if _LEARNING_NOW.get() else breaker.record_cost_cents
    record(cents)


def build_breaker(
    *,
    customer: str,
    persona: str,
    audit_client: Any,
    config: Any = None,
    path: str | None = None,
) -> CostBreaker:
    """Construct the production breaker for this Machine.

    Opens (creating parent dir + table if needed) the Machine-local state
    file, wires the audit-ledger sink, and applies authored-or-default
    thresholds. Callers pass the audit client they already hold.
    """
    resolved = Path(path or db_path())
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), check_same_thread=False)
    conn.execute("PRAGMA busy_timeout = 5000")
    conn.execute(_CREATE_TABLE_SQL)
    conn.commit()
    thresholds = thresholds_from_config(config)
    machine = StickyStopMachine(
        store=SqliteStickyStopStore(conn),
        audit_writer=AuditLedgerSink(audit_client),
        thresholds=thresholds,
    )
    return CostBreaker(
        customer=customer,
        persona=persona,
        machine=machine,
        thresholds=thresholds,
        learning_pct=learning_share_pct(config),
    )


@functools.cache
def seat_breaker() -> CostBreaker | None:
    """The Machine-wide breaker for a model call the overlay makes itself, built once.

    None when it cannot be built, and the caller then makes no call: no unmetered nested spend."""
    from shared.audit_client import audit_client_from_env
    from shared.customer_config import CustomerConfig

    try:
        slug = seat_config.slug(on_missing="none", alternate="first")
        if not slug:
            logger.error("cost_breaker: no customer slug; the seat breaker is NOT built")
            return None
        config = None
        try:
            config = CustomerConfig.from_volume()
        except Exception:  # noqa: BLE001 - defaults still protect
            logger.warning("cost_breaker: customer.yaml unreadable; breaker defaults")
        client = audit_client_from_env(customer_slug=slug)
        return build_breaker(customer=slug, persona="_machine", audit_client=client, config=config)
    except Exception:  # noqa: BLE001
        logger.exception("cost_breaker: the seat breaker could not be built")
        return None


class _NoAuditSink:
    """A sink that records nothing. Used for the gate-driven clear: the
    audit-ledger broker PID-gates appends to the gateway process (OP-P1-4),
    so the webhook-gate process CANNOT write the Machine ledger. That is by
    design — the STOP is a runtime self-protection event on the Machine
    ledger (emitted from the agent process), but the RESUME is a Captain
    governance action, audited control-plane-side where the Captain is
    authenticated (the console's admin clear endpoint). The state reset is
    the recovery; the Machine ledger does not need the resume row."""

    async def write(self, record: Any) -> None:  # noqa: D401
        return None


def clear_hard_stops(
    *,
    captain_id: str,
    reason: str,
    audit_client: Any = None,
    path: str | None = None,
) -> list[dict]:
    """Captain recovery (ADR 0062 §6): clear every non-OK sticky_stop row.

    The state machine's ``clear()`` is the ONLY backward transition. Returns
    the cleared rows (customer, persona, prior level); empty when nothing was
    pinned or no state file exists yet.

    ``audit_client`` is optional. Passed (agent-process callers): each cleared
    row emits an audited AGENT_RESUMED through the ledger sink. None (the
    gate-driven clear): no Machine-ledger row is written — the broker refuses
    gate-process appends by design, and the resume is audited control-plane
    side. The state reset happens regardless.

    Caller responsibility (module contract): verify the actor is a Captain
    BEFORE invoking. The gate endpoint enforces the console-proxy bearer
    (WEBHOOK_SECRET_MCP) — the console authenticated the Captain upstream.
    """
    if not captain_id or not reason:
        raise ValueError("captain_id and reason are required")
    resolved = Path(path or db_path())
    if not resolved.exists():
        return []
    conn = sqlite3.connect(str(resolved), check_same_thread=False)
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        rows = conn.execute(
            "SELECT customer, persona, level FROM sticky_stop_state WHERE level != 'OK'"
        ).fetchall()
        if not rows:
            return []
        sink = AuditLedgerSink(audit_client) if audit_client is not None else _NoAuditSink()
        machine = StickyStopMachine(
            store=SqliteStickyStopStore(conn),
            audit_writer=sink,
        )
        cleared: list[dict] = []
        for customer, persona, level in rows:
            asyncio.run(
                machine.clear(
                    customer=customer, persona=persona, captain_id=captain_id, reason=reason
                )
            )
            cleared.append({"customer": customer, "persona": persona, "prior_level": level})
        return cleared
    finally:
        conn.close()


def pin_hard_stops(
    *,
    actor_id: str,
    reason: str,
    path: str | None = None,
) -> list[dict]:
    """Operator-initiated pause (ss#2003): pin HARD_STOP on every row.

    The sticky-stop module's own docstring names this path — "a human pinning
    a stop" — as the operator-initiated twin of the system-initiated trips.
    Pins the ``_machine`` row (the key the interactive meter asserts
    against) plus every other existing row, creating the
    ``_machine`` row if the state file is fresh. Sticky by construction (same
    persistence the system trips use; survives reboot); the ONLY way back is
    ``clear_hard_stops`` — the state machine's sole backward transition.

    No Machine-ledger audit row is written from here, for the same reason as
    the gate-driven clear: the broker PID-gates ledger appends to the gateway
    process, and the pause is a governance action audited control-plane-side
    where the actor was authenticated. Returns the pinned rows
    (customer, persona, prior level).

    Caller responsibility (module contract, mirror of clear_hard_stops):
    authenticate the actor BEFORE invoking.
    """
    if not actor_id or not reason:
        raise ValueError("actor_id and reason are required")
    resolved = Path(path or db_path())
    resolved.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(resolved), check_same_thread=False)
    conn.execute("PRAGMA busy_timeout = 5000")
    try:
        conn.execute(_CREATE_TABLE_SQL)
        slug = seat_config.slug(on_missing="none", alternate="first") or "_machine"
        now = iso_utc()
        stamped_reason = f"operator_pause by {actor_id}: {reason}"
        rows = conn.execute("SELECT customer, persona, level FROM sticky_stop_state").fetchall()
        pinned: list[dict] = []
        seen_machine = False
        for customer, persona, level in rows:
            if persona == "_machine":
                seen_machine = True
            # `condition` is nulled with the reason it belonged to. Leaving it
            # would pair an operator pause with whichever meter last tripped,
            # and the console renders condition beside reason -- so the page
            # would name a meter that had nothing to do with this stop. clear()
            # nulls both for the same reason (core/enforcer/pause.py).
            conn.execute(
                "UPDATE sticky_stop_state SET level = ?, reason = ?, condition = NULL, "
                "updated_at = ? WHERE customer = ? AND persona = ?",
                (StickyStopLevel.HARD_STOP.value, stamped_reason, now, customer, persona),
            )
            pinned.append({"customer": customer, "persona": persona, "prior_level": level})
        if not seen_machine:
            conn.execute(
                "INSERT INTO sticky_stop_state "
                "(customer, persona, level, reason, condition, updated_at) "
                "VALUES (?, ?, ?, ?, NULL, ?)",
                (slug, "_machine", StickyStopLevel.HARD_STOP.value, stamped_reason, now),
            )
            pinned.append({"customer": slug, "persona": "_machine", "prior_level": "OK"})
        conn.commit()
        return pinned
    finally:
        conn.close()


#: A real reason is about 80 characters; this only bounds a wild one.
_REASON_MAX_CHARS = 300


@dataclasses.dataclass(frozen=True)
class StopStateView:
    """What the seat reports about its stop: the level, and for a stop, the cause from the same row."""

    level: str | None
    reason: str | None = None
    condition: str | None = None


def read_stop_state(path: str | None = None) -> StopStateView:
    """The seat's worst level, with why when it is stopped (the latest stopped row's cause).

    None when there is no stop file. ``unknown`` when it cannot be read, or when no row holds a level
    anyone knows: never a made-up OK.
    """
    resolved = path or db_path()
    if not os.path.exists(resolved):
        return StopStateView(level=None)
    try:
        rows = pause.rows(resolved, whole=True) or []
    except pause.Unread as exc:
        logger.warning("cost_breaker: read_stop_state failed: %s", exc)
        return StopStateView(level="unknown")
    stopped = [row for row in rows if row[0] == StickyStopLevel.HARD_STOP.value]
    if stopped:
        level, reason, condition, _ = max(stopped, key=lambda row: str(row[3] or ""))
        return StopStateView(
            level=level,
            reason=str(reason)[:_REASON_MAX_CHARS] if reason else None,
            condition=str(condition) if condition else None,
        )
    if rows and not {row[0] for row in rows} & {StickyStopLevel.OK.value, *LEGACY_LEVELS}:
        logger.warning("cost_breaker: no recognised level in %d sticky_stop row(s)", len(rows))
        return StopStateView(level="unknown")
    return StopStateView(level=StickyStopLevel.OK.value)


def read_level(path: str | None = None) -> str | None:
    """The level alone, for callers that act on a stop and need no cause."""
    return read_stop_state(path).level


def sending_held(path: str | None = None) -> bool:
    """Whether the seat may send nothing now: it is stopped, or cannot say.

    For code that sends with no tool call, which the trust plugin's pause wall never sees. No stop
    file is a seat nobody has stopped; so, here, is one in a folder this process may not look in.
    """
    resolved = path or db_path()
    if not os.path.exists(resolved):
        return False
    answer = pause.state(resolved)
    if answer == "unread":
        logger.warning("cost_breaker: the stop file could not be read; nothing is sent")
    return answer != "ok"


async def run_boot_probe() -> tuple[bool, str]:
    """Negative-fire self-probe (ADR 0062 §6, ss-console #1701): prove the
    breaker actually HALTS. In a throwaway db, record spend far past a 1-cent
    cap and verify (a) the ladder trips HARD_STOP and (b) ``assert_allowed``
    then REFUSES. Returns ``(ok, reason)``; ok=False means the breaker is inert
    this boot and the caller must fail closed.

    Async by design: the boot activation handler runs inside the gateway's
    event loop, so the ``CostBreaker`` sync facade (which calls ``asyncio.run``)
    cannot be used there — this drives the async state machine directly.
    """
    from dataclasses import replace

    fd, tmp = tempfile.mkstemp(prefix="smd-breaker-probe-", suffix=".db")
    os.close(fd)
    os.unlink(tmp)  # recreated below; mkstemp just reserves a unique name
    conn: sqlite3.Connection | None = None
    try:
        conn = sqlite3.connect(tmp, check_same_thread=False)
        conn.execute("PRAGMA busy_timeout = 5000")
        conn.execute(_CREATE_TABLE_SQL)
        conn.commit()
        thresholds = replace(DEFAULT_THRESHOLDS, cost_daily_cents=1)
        machine = StickyStopMachine(
            store=SqliteStickyStopStore(conn),
            audit_writer=_NoAuditSink(),
            thresholds=thresholds,
        )
        # 1000c against a 1c cap = 100000% >> the 200% hard-stop rung.
        recorded = await machine.record_cost_cents(
            customer="_probe", persona="_probe", amount_cents=1000
        )
        state = await machine.get_state("_probe", "_probe")
        if state.level != StickyStopLevel.HARD_STOP:
            # Capture the intermediate values so a future firing is diagnosable
            # (ss #1701): the reason string is all that reaches the boot log /
            # Sentry, and a bare "level=OK" cannot distinguish a transient
            # persistence blip from a real ladder defect. The three signatures:
            #   recorded=HARD_STOP but readback != HARD_STOP -> store/read did
            #     not persist the transition (transient sqlite/fs at boot)
            #   recorded != HARD_STOP                        -> ladder/threshold
            #     logic (a real defect)
            #   cost_cents_today != 1000                     -> the date-reset
            #     path zeroed the recorded spend
            return False, (
                "ladder did not trip HARD_STOP "
                f"(readback level={state.level.value} "
                f"cost_cents_today={state.cost_cents_today} cost_date={state.cost_date!r}; "
                f"record_cost_cents returned level={recorded.level.value} "
                f"cost_cents_today={recorded.cost_cents_today}; "
                f"cap={thresholds.cost_daily_cents}c "
                f"hard_stop_at={thresholds.cost_hard_stop_pct}%)"
            )
        try:
            await machine.assert_allowed(customer="_probe", persona="_probe")
        except StickyStopError:
            return True, ""  # correct: the guard refuses at HARD_STOP
        return False, "assert_allowed did not refuse at HARD_STOP"
    except Exception as exc:  # noqa: BLE001
        return False, f"probe raised: {type(exc).__name__}: {exc}"
    finally:
        if conn is not None:
            try:
                conn.close()
            except Exception:  # noqa: BLE001
                pass
        try:
            os.unlink(tmp)
        except OSError:
            pass


__all__ = [
    "AuditLedgerSink",
    "CostBreaker",
    "DEFAULT_DB_PATH",
    "StickyStopError",
    "StopStateView",
    "build_breaker",
    "clear_hard_stops",
    "pin_hard_stops",
    "db_path",
    "read_level",
    "read_stop_state",
    "run_boot_probe",
    "sending_held",
    "thresholds_from_config",
]
