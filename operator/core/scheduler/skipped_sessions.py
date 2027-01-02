"""Delete the empty session that Hermes leaves for each start a routine's script waved off.

Several routines start every fifteen minutes only to ask whether anything is due. Nothing is, usually, and no model is
called; but Hermes has opened a session by then, with the whole cron entry in it (about 14.5 KB). It ends that session
(``cron_suppressed``) and keeps it for ``sessions.retention_days``, 90 days, which also governs clients' own
conversations and so cannot be lowered. On one seat they made 137 MB of a 195 MB store, and the gateway was too slow
to start (2026-11-09).

So the gateway runs Hermes' own prune every two hours over exactly these: a cron session, no messages, ended for one of
:data:`END_REASONS`, an hour old or more. Hermes leaves alone any with live work. What it does after its own prune is
done here too: its clean-up, then the sessions are dropped from the gateway's memory (``gateway/session_prune.py``,
read at v1.0.1). The pass is a tracked change on the gateway's own loop, with the database work in a thread beside it.
It runs in the gateway only, started by ``shared.gateway_threads``.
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

SUPPRESSED_END_REASON = "cron_suppressed"

#: What this module wrote when it ended the sessions itself, before Hermes v1.0. Some may still be there.
LEGACY_END_REASON = "smd_skipped_cron_sweep"

END_REASONS = (SUPPRESSED_END_REASON, LEGACY_END_REASON)

#: A start still being decided or run is minutes old, never an hour.
MIN_AGE_S = 3600.0

INTERVAL_S = 2 * 3600.0
FIRST_PASS_DELAY_S = 600.0  # clear of the boot this exists to shorten

#: How long the thread waits for one pass. The pass itself goes on after that.
PASS_TIMEOUT_S = 900.0


@dataclass
class SweepResult:
    """What one pass did on one store."""

    deleted: int = 0
    deleted_ids: list[str] = field(default_factory=list)


def _hermes_clean_up(*args: Any, **kwargs: Any) -> None:
    from session_retention import after_sessions_removed

    after_sessions_removed(*args, **kwargs)


def _hermes_owner(home: Path) -> Any:
    from gateway.session_cron import owner_for_home

    return owner_for_home(home)


def _carry_committed(exc: BaseException, ids: list[str]) -> None:
    """Hermes says on an exception which sessions were already deleted (``committed_ids``). So does this, for the
    whole pass, so each one that is gone is still dropped from the gateway's memory."""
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
    """One pass over one store. It blocks, so it is run off the loop. Hermes' clean-up follows every delete, one that
    then failed included."""
    from persistence.housekeeping.maintenance import PruneCriteria

    clean_up = after_removed or _hermes_clean_up
    now = time.time() if now is None else now
    result = SweepResult()

    def _cleanup(ids: list[str]) -> None:
        if not ids:
            return
        try:
            clean_up(store, store.scope.profile_dir, ids, reason="prune", sessions_dir=sessions_dir)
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
        # As Hermes' own prune does: this also collects media an earlier pass left.
        clean_up(store, store.scope.profile_dir, [], reason="prune", sessions_dir=sessions_dir)
    return result


async def owner_pass(authority: Any, *, min_age_s: float = MIN_AGE_S) -> SweepResult:
    """:func:`sweep_store` as the gateway that owns the store; refused while that gateway is closing."""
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
    """Every home on this seat with a session store: the root, then each profile."""
    base = Path(root or os.environ.get("HERMES_HOME") or "/opt/data")
    homes = [base, *sorted(p for p in (base / "profiles").glob("*") if p.is_dir())]
    return [h for h in homes if (h / "state.db").is_file()]


def run_pass(
    *,
    homes: Iterable[Path] | None = None,
    owner_for_home: Callable[[Any], Any] | None = None,
    timeout_s: float = PASS_TIMEOUT_S,
) -> dict[str, SweepResult]:
    """One pass over every store this process owns."""
    owner_of = owner_for_home or _hermes_owner
    results: dict[str, SweepResult] = {}
    for home in profile_homes() if homes is None else homes:
        owner = owner_of(home)
        if owner is None:
            continue  # not this process's store, or its loop is gone
        authority, loop = owner
        future = asyncio.run_coroutine_threadsafe(owner_pass(authority), loop)
        try:
            result = future.result(timeout=timeout_s)
        except Exception as exc:  # noqa: BLE001 - one store never stops the others
            logger.warning("cron session sweep: %s pass failed (%s: %s)", home, type(exc).__name__, exc)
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
    """Start the thread, in the gateway only and once. True when it started."""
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
