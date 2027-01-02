"""The entry for each Routine that was turned on or off at this boot."""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path

from shared.gateway_identity import _env_says_gateway

from core.recorder.client import SOCKET_ENV
from core.recorder.emit import AuditLogWriter
from core.recorder.lost_rows import seat_home
from core.recorder.schemas import ActorRole, AuditEvent

logger = logging.getLogger(__name__)

#: What a routine-change row names as its actor. NOT a person and not the
#: agent: the seat sees only the materialized customer.yaml, so the truthful
#: actor is the artifact that carried the change. Inventing a named person the
#: Machine cannot verify would be exactly the fabrication class the venture
#: bans. The role is `operator` because SMD owns that artifact — the firm asks,
#: SMD authors, the seat records what it was handed.
ROUTINE_ACTOR = "customer.yaml"


def _routine_change_metadata(change: dict) -> dict:
    """Row metadata for one spooled routine change, with bootstrap's own stamp."""
    meta = {
        "persona": str(change.get("persona_slug") or ""),
        "schedule": change.get("schedule"),
        "source": "customer.yaml cron reconcile at boot",
    }
    spooled_at = change.get("spooled_at")
    if isinstance(spooled_at, str) and spooled_at:
        meta["spooled_at"] = spooled_at
    return meta


def _set_aside_undated(changes: list[dict], home: str) -> list[dict]:
    """Keep undated changes OUT of the ledger, and on the volume.

    Lines with no ``spooled_at`` were spooled before 2026-10-20, while no
    gateway ever drained the spool, at boots nobody can now date. As rows they
    would reach the client's activity feed (ROUTINE_* is client-visible) stamped
    with THIS boot's time: months of old changes shown as happening today, and
    reversed pairs as same-second flips. A fabricated date is worse than a gap,
    so they are appended to ``.smd/routine_changes.backlog.jsonl`` instead,
    where the evidence survives, and counted in the log. Returns the dated
    changes, which become rows.
    """
    dated = [c for c in changes if isinstance(c.get("spooled_at"), str) and c["spooled_at"]]
    undated = [c for c in changes if c not in dated]
    if not undated:
        return dated
    path = Path(home) / ".smd" / "routine_changes.backlog.jsonl"
    try:
        with open(path, "a", encoding="utf-8") as fh:
            for change in undated:
                fh.write(json.dumps(change, sort_keys=True, separators=(",", ":")) + "\n")
    except OSError as exc:
        logger.warning("hermes-smd-audit: routine backlog not kept (%s): %s", path, exc)
    logger.warning(
        "hermes-smd-audit: %d undated routine change(s) from before 2026-10-20 set aside "
        "in %s, not written to the ledger (their dates are unknown)",
        len(undated),
        path,
    )
    return dated


def drain_to_record(writer: AuditLogWriter | None) -> None:
    """Write one row per routine that crossed the scheduled line at this boot.

    ss-console #2498. ``bootstrap/cron_materialize.py`` spooled these to the
    volume; this process is the one the broker lets write the ledger, so it
    turns them into rows. Best-effort by construction — a failed write is
    already counted by ``core.recorder.lost_rows`` and must never keep the
    gateway from registering.
    """
    if writer is None:
        return
    # Only the gateway drains on a broker seat: any other process that loads
    # this plugin (a one-shot over ssh) would consume the spool and have every
    # row refused. And drain the SEAT home: bootstrap spools under
    # --hermes-home=/opt/data, while `hermes -p <profile>` points this
    # process's HERMES_HOME at profiles/<profile>, so reading our own home
    # found nothing and every routine change since #2498 went unrecorded and
    # uncounted (found 2026-10-20).
    if os.environ.get(SOCKET_ENV) and not _env_says_gateway():
        return
    home = str(seat_home())
    try:
        from shared.routine_change_spool import drain_routine_changes

        changes = _set_aside_undated(drain_routine_changes(hermes_home=home), home)
    except Exception as exc:  # noqa: BLE001 — never crash Hermes plugin load
        logger.warning("hermes-smd-audit: routine-change spool unreadable: %s", exc)
        return
    for change in changes:
        enabled = bool(change.get("enabled"))
        try:
            writer.write(
                AuditEvent(
                    action_type="ROUTINE_ENABLED" if enabled else "ROUTINE_DISABLED",
                    actor=ROUTINE_ACTOR,
                    actor_role=ActorRole.OPERATOR,
                    skill_name=str(change.get("skill") or "") or None,
                    metadata=_routine_change_metadata(change),
                )
            )
        except Exception as exc:  # noqa: BLE001 — never crash Hermes plugin load
            logger.warning(
                "hermes-smd-audit: routine-change row failed (skill=%s enabled=%s): %s",
                change.get("skill"),
                enabled,
                exc,
            )
    if changes:
        logger.info("hermes-smd-audit: recorded %d routine change(s) from boot", len(changes))
