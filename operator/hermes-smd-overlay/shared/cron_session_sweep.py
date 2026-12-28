"""Delete the empty sessions that skipped scheduled checks leave behind (captain-mark, 2026-11-10).

WHY. A seat's routines are Hermes cron jobs, and several fire every fifteen
minutes only to ask whether anything is due (the couples gate,
``shared/couples_gate.py``). When nothing is due their pre_run prints
``wakeAgent=false`` and the scheduler skips the agent, so no model is called.
The gateway still admits a session for every fire before the gate runs. Each
one keeps a local creation policy in ``state_meta``
(``gateway.local_policy.v1:<id>``, about 14.5 KB on captain-mark: it carries the
whole cron job), a ``gateway_routing`` row and a terminal admission row.

Measured on captain-mark 2026-11-10 (read-only, Hermes v0.22.5): 9,412 such
rows, 137 MB of a 195 MB ``state.db``. Every boot walks them; on 2026-11-09
that pushed the gateway past Hermes' startup watchdog.

WHAT HERMES v1.0.1 DOES NOW, AND WHAT IT DOES NOT (read at rc.2, 3c5ed6d1):

* A suppressed fire's row is ENDED by the scheduler itself, end reason
  ``cron_suppressed``, and titled (``cron/scheduler_session_cleanup.py``
  ``_end_suppressed_cron_session``). Its receipt, routing row and terminal
  admission are KEPT "for exact retry and lazy resume"
  (``tests/gateway/test_cron_gated_fire_session_leak.py`` ``_ENDED``).
* An open, untitled, empty ``cron`` row (a fire whose process died) is deleted
  after 24 hours by ``sessions.auto_prune``
  (``persistence/housekeeping/maintenance.py`` ``STALE_OPEN_EMPTY_MIN_AGE``;
  ``persistence/sqlite/housekeeping/maintenance.py``
  ``prune_stale_open_empty_sessions``).
* An ENDED row is deleted by ``sessions.auto_prune`` only after
  ``sessions.retention_days`` (90) of inactivity (``session_retention.py``
  ``run_auto_prune_and_vacuum``). So every suppressed fire now sits, ended,
  with its policy record, for 90 days: about 67,000 rows on captain-mark's
  744 fires a day, seven times the store that tripped the watchdog. Lowering
  ``retention_days`` would also delete clients' own conversations, so that is
  not the lever.

So the ending this module used to do (through ``hermes_state_local``, gone in
v1.0) is upstream's now, and what is left is the delete. ONE PASS, per profile
store the gateway owns, runs Hermes' own housekeeping prune
(``store.maintenance.prune_sessions``, the call ``gateway/session_prune.py``
makes for ``hermes sessions prune``) filtered to exactly ``source='cron'``,
``max_messages=0``, started more than ``min_age_s`` ago, and one end reason in
:data:`END_REASONS` (upstream's ``cron_suppressed``, and this sweep's own
pre-v1.0 reason for any row a v0.22 pass ended but could not delete), with
``exclude_active_write_guards=True``. The prune deletes only ENDED rows, skips
any with live work (``retire_prunable``), and removes the policy record, the
routing row and the admission (moved to a compacted tombstone Hermes reclaims
after its exact-retry horizon). Then, as ``session_prune`` does,
``session_retention.after_sessions_removed`` runs and, on the owner loop,
``gateway.session_mutations.retire_live_sessions`` drops the ids from the
gateway's memory. No SQL here; plugins never modify Hermes core.

The pass runs as a tracked mutation on the owning gateway's loop (so a drain
waits for it) with the database work in a worker thread, so the loop is never
blocked.

WHERE IT RUNS. One daemon thread in the gateway process only
(``SMD_GATEWAY_PID``, :mod:`shared.gateway_identity`), started by
:mod:`shared.gateway_threads` from the hermes-smd-webhook-router plugin's register. A short-lived python that registers plugins
(bootstrap's invariant run) starts nothing, and a process that does not own the
store finds no owner (``gateway.session_cron.owner_for_home``) and skips.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

#: Upstream's end reason for a fire whose gate skipped the agent
#: (``cron/scheduler_session_cleanup.py`` at v1.0.1).
SUPPRESSED_END_REASON = "cron_suppressed"

#: This sweep's own end reason before v1.0 (it ended the rows itself then). A
#: row a v0.22 pass ended but could not delete still carries it.
LEGACY_END_REASON = "smd_skipped_cron_sweep"

#: The end reasons a pass deletes. The prune is filtered on each, so a pass can
#: only ever delete empty cron rows ended as skipped.
END_REASONS = (SUPPRESSED_END_REASON, LEGACY_END_REASON)

#: A session younger than this is never touched: a fire that is still being
#: admitted, gated or run is minutes old, never an hour.
MIN_AGE_S = 3600.0

#: Every two hours. Steady state on captain-mark is about 744 fires a day, so a
#: pass meets about 62. The first pass waits :data:`FIRST_PASS_DELAY_S` so it
#: never lands on the boot it exists to shorten.
INTERVAL_S = 2 * 3600.0
FIRST_PASS_DELAY_S = 600.0

#: How long the sweeper thread waits for one owner pass before giving up on it
#: (the pass itself keeps running on the loop; it is tracked, not abandoned).
PASS_TIMEOUT_S = 900.0


@dataclass
class SweepResult:
    """What one pass did on one store."""

    deleted: int = 0
    deleted_ids: list[str] = field(default_factory=list)


def _carry_committed(exc: BaseException, ids: list[str]) -> None:
    """Pin every id this pass has committed on ``exc``, the way Hermes does.

    ``persistence/sqlite/housekeeping/maintenance.py`` sets ``committed_ids`` on
    an exception raised after the delete committed; ``gateway/session_prune.py``
    reads it to run the post-commit work and retire the ids anyway. A failure
    on a later end reason carries the earlier reasons' ids too, so the owner
    still retires every row that is gone from the store.
    """
    exc.__dict__["committed_ids"] = tuple(dict.fromkeys(ids))


def sweep_store(
    store: Any,
    *,
    media_root: str,
    now: float | None = None,
    min_age_s: float = MIN_AGE_S,
    sessions_dir: Path | None = None,
    after_removed: Callable[..., None] | None = None,
) -> SweepResult:
    """One pass over one Hermes store handle. Synchronous: run it off the loop.

    A prune that raises after its delete committed still gets its post-commit
    work, and the exception leaves carrying every id committed so far
    (``committed_ids``, as upstream ``gateway/session_prune.py`` handles it).
    """
    from persistence.housekeeping.maintenance import PruneCriteria

    if after_removed is None:
        from session_retention import after_sessions_removed as after_removed
    now = time.time() if now is None else now
    result = SweepResult()

    def _cleanup(ids: list[str]) -> None:
        """The post-commit work; a failure in it still carries every committed id."""
        if not ids:
            return
        try:
            after_removed(
                store, store.scope.profile_dir, ids, reason="prune", sessions_dir=sessions_dir
            )
        except Exception as exc:
            _carry_committed(exc, result.deleted_ids + ids)
            raise

    for reason in END_REASONS:
        criteria = PruneCriteria(end_reason=reason, max_messages=0, started_before=now - min_age_s)
        try:
            outcome = store.maintenance.prune_sessions(
                None,
                "cron",
                criteria=criteria,
                exclude_active_write_guards=True,
                media_root=media_root,
            )
        except Exception as exc:
            committed = [str(sid) for sid in getattr(exc, "committed_ids", None) or ()]
            _carry_committed(exc, result.deleted_ids + committed)
            _cleanup(committed)
            raise
        ids = [str(sid) for sid in outcome.deleted_ids]
        _cleanup(ids)
        result.deleted += int(outcome.count)
        result.deleted_ids.extend(ids)
    if not result.deleted_ids:
        # A pass that deleted nothing still runs the post-commit work once, as
        # upstream's prune does: it also collects media an earlier retire left
        # (session_retention.after_sessions_removed, "also when nothing was removed").
        after_removed(store, store.scope.profile_dir, [], reason="prune", sessions_dir=sessions_dir)
    return result


async def owner_pass(authority: Any, *, min_age_s: float = MIN_AGE_S) -> SweepResult:
    """Run :func:`sweep_store` as the owning gateway, the way ``session.prune`` does.

    On the owner loop: refuse while draining, run the store work in a worker
    thread as a tracked mutation, then retire the deleted ids from the
    gateway's memory on the loop. A pass that fails partway still retires
    every id its exception says was committed.
    """
    from gateway.session_ingress_media import native_inputs_root
    from gateway.session_mutations import retire_live_sessions
    from gateway.session_runtime_workers import track_mutation

    authority._require_admission_open()
    store = authority.persistence
    sessions_dir = Path(store.scope.profile_dir) / "sessions"
    media_root = str(native_inputs_root())

    async def _apply() -> SweepResult:
        try:
            result = await asyncio.to_thread(
                sweep_store,
                store,
                media_root=media_root,
                min_age_s=min_age_s,
                sessions_dir=sessions_dir,
            )
        except Exception as exc:
            committed = getattr(exc, "committed_ids", None)
            if committed:
                retire_live_sessions(authority, list(committed))
            raise
        if result.deleted_ids:
            retire_live_sessions(authority, result.deleted_ids)
        return result

    return await asyncio.shield(track_mutation(authority, _apply()))


def profile_homes(root: str | None = None) -> list[Path]:
    """Every Hermes home on this seat that holds a ``state.db``: the root and each profile."""
    base = Path(root or os.environ.get("HERMES_HOME") or "/opt/data")
    homes = [base, *sorted(p for p in (base / "profiles").glob("*") if p.is_dir())]
    return [h for h in homes if (h / "state.db").is_file()]


def run_pass(
    *,
    homes: Iterable[Path] | None = None,
    owner_for_home: Callable[[Any], Any] | None = None,
    timeout_s: float = PASS_TIMEOUT_S,
) -> dict[str, SweepResult]:
    """One pass over every store this process owns; logs one count line per store."""
    if owner_for_home is None:
        from gateway.session_cron import owner_for_home
    results: dict[str, SweepResult] = {}
    for home in profile_homes() if homes is None else homes:
        owner = owner_for_home(home)
        if owner is None:
            continue  # not this process's store, or its loop is gone
        authority, loop = owner
        future = asyncio.run_coroutine_threadsafe(owner_pass(authority), loop)
        try:
            result = future.result(timeout=timeout_s)
        except Exception as exc:  # noqa: BLE001 - one store never stops the others
            logger.warning(
                "cron session sweep: %s pass failed (%s: %s)", home, type(exc).__name__, exc
            )
            continue
        results[str(home)] = result
        logger.info("cron session sweep: %s deleted=%d", home, result.deleted)
    return results


_start_lock = threading.Lock()
_started = False


def start_sweeper_thread(
    *,
    interval_s: float = INTERVAL_S,
    first_delay_s: float = FIRST_PASS_DELAY_S,
    stop_event: threading.Event | None = None,
) -> bool:
    """Start the daemon loop in the gateway process only. Idempotent; never raises."""
    global _started
    from shared.gateway_identity import _env_says_gateway

    with _start_lock:
        if _started or not _env_says_gateway():
            return False
        _started = True
    stop = stop_event or threading.Event()

    def _loop() -> None:
        wait = first_delay_s
        while not stop.wait(wait):
            wait = interval_s
            try:
                run_pass()
            except Exception as exc:  # noqa: BLE001 - the loop must survive anything
                logger.warning("cron session sweep failed (%s: %s)", type(exc).__name__, exc)

    threading.Thread(target=_loop, name="smd-cron-session-sweep", daemon=True).start()
    logger.info("cron session sweep: thread started (every %.0fs)", interval_s)
    return True


__all__ = [
    "END_REASONS",
    "LEGACY_END_REASON",
    "MIN_AGE_S",
    "SUPPRESSED_END_REASON",
    "SweepResult",
    "owner_pass",
    "profile_homes",
    "run_pass",
    "start_sweeper_thread",
    "sweep_store",
]
