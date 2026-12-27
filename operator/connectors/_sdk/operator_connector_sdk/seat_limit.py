"""Does this seat's limit allow a save made outside the gateway? The one reader of it for everything but the gateway.

The gateway asks before every tool call (``hermes-smd-overlay/plugins/hermes-smd-trust/enforce.py`` over
``shared/exposure_override.py``): the value written for the persona in the seat's settings file, then the client's own
change held at or below the agreed ceiling. A save by a named writer working around the gateway never passed there; it
asks here. Read-only, PyYAML and the standard library only: asking makes no file and no table.

``operator/bin/tests/test_seat_limit_parity.py`` runs this and the gate over one table of cases. A limit that cannot be
read is a word of its own, never "allowed" and never "not allowed"."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

from . import seat_config

CUSTOMER_YAML_ENV = "SMD_CUSTOMER_YAML_PATH"
#: Root's copy, which the agent cannot write (operator/contracts/seat-layout.yaml ``customer_yaml``). Never the gate's
#: own fallback, the copy on the volume: root asks this with an empty environment.
CUSTOMER_YAML = "/var/lib/smd-config/customer.yaml"
STORE_ENV = "SMD_EXPOSURE_OVERRIDE_DB_PATH"
STORE = "/opt/data/smd/exposure_override.db"
#: How long a client's change being written is waited out, as the gate waits.
BUSY_S = 5.0

#: What :func:`refused` answers: the two reasons a save may not start.
NOT_PERMITTED = "seat_not_permitted"
UNREAD = "seat_limit_unread"

#: The levels, the least strict first.
LEVELS = ("autonomous", "confirm", "draft_for_review", "refused")
#: The levels each kind of action runs at. A kind not named here is refused: this answers only for what is asked of it.
RUNS_AT = {"internal_write": frozenset({"autonomous", "draft_for_review"})}


class _Unread(Exception):
    """The settings name no persona whose limit could be read."""


def _persona(settings: dict[str, Any]) -> dict[str, Any]:
    """The persona the gateway runs as: the one the environment names, else the one the seat's boot picks
    (operator/templates/bootstrap.sh: the first active, else the first)."""
    listed = settings.get("personas") or []
    named = [p for p in listed if isinstance(p, dict) and p.get("slug")]
    slug = os.environ.get("HERMES_ACTIVE_PROFILE") or os.environ.get("SMD_ACTIVE_PERSONA")
    if slug:
        named = [p for p in named if p["slug"] == slug]
    else:
        named = [p for p in named if p.get("status") == "active"] or named
    if not named:
        raise _Unread
    return named[0]


def _written(persona: dict[str, Any], key: str, action_class: str) -> str | None:
    """One value in the persona's settings; one that is no level counts as not written."""
    entitlements = persona.get("entitlements")
    levels = entitlements.get(key) if isinstance(entitlements, dict) else None
    value = str(levels.get(action_class)) if isinstance(levels, dict) else None
    return value if value in LEVELS else None


def _changed(customer: str, persona: str, action_class: str) -> str | None:
    """The client's own change, or None. No store, or one with no table yet, is a client who changed nothing. Raises
    when there is a store and it cannot be read."""
    db = os.environ.get(STORE_ENV) or STORE
    try:
        os.stat(db)  # not os.path.exists: it answers False for a file in a folder this process may not search
    except (FileNotFoundError, NotADirectoryError):
        return None
    conn = sqlite3.connect(f"{Path(db).absolute().as_uri()}?mode=ro", uri=True, timeout=BUSY_S)
    try:
        if not conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'exposure_override'"
        ).fetchone():
            return None
        row = conn.execute(
            "SELECT ceiling FROM exposure_override WHERE customer = ? AND persona = ? AND action_class = ?",
            (customer, persona, action_class),
        ).fetchone()
    finally:
        conn.close()
    return str(row[0]) if row and str(row[0]) in LEVELS else None


def _level(action_class: str) -> str:
    """The level in force: what was written, or the client's change, never looser than the ceiling (what was written,
    where no ceiling is). ``refused`` when nothing was written."""
    path = os.environ.get(CUSTOMER_YAML_ENV) or CUSTOMER_YAML
    settings = seat_config.load(path, encoding="utf-8", on_missing="raise")
    persona = _persona(settings)
    written = _written(persona, "exposure", action_class) or "refused"
    # The gate files a client's change under the seat's name in its environment; root's has none, the settings do.
    customer = seat_config.slug(on_missing="none", alternate="first") or str(settings.get("customer_id") or "")
    change = _changed(customer, str(persona["slug"]), action_class)
    if change is None:
        return written
    return max(change, _written(persona, "exposure_ceiling", action_class) or written, key=LEVELS.index)


def refused(action_class: str) -> str:
    """Why an action of this kind may not start on this seat: ``seat_not_permitted``, ``seat_limit_unread``, or ""
    when it may. Read afresh each time it is asked."""
    try:
        level = _level(action_class)
    except Exception:  # noqa: BLE001 - whatever keeps a reader from the limit, it could not look
        return UNREAD
    return "" if level in RUNS_AT.get(action_class, ()) else NOT_PERMITTED


__all__ = ["CUSTOMER_YAML", "CUSTOMER_YAML_ENV", "NOT_PERMITTED", "STORE", "STORE_ENV", "UNREAD", "refused"]
