"""At what level may this seat do an action of this kind? The one reader of a level.

What the seat's settings write for the Operator, then the client's own change held at or below the agreed limit. The answer is a level or ``unread``: a level that cannot be read is a word of its own, never "allowed" and never
"not allowed". Read-only, PyYAML and the standard library only: asking makes no file and no table.

The gateway reads every kind at once, and takes from here where the
change is kept, how it is read and how it is held (:data:`STORE`, :func:`changes`, :func:`held`). Everything outside the
gateway (a save by a named writer) asks the connector SDK's ``seat_limit.py``, a byte-for-byte copy of this file that
``bin/gen-skill-shared.py`` writes: their environments have no ``core``. ``operator/bin/tests/test_seat_limit_parity.py``
runs both over one table of cases."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path
from typing import Any

try:  # the SDK's own, beside its copy of this file; in core, which keeps no copy of either, the gateway's
    from . import seat_config, seat_layout  # pyright: ignore[reportAttributeAccessIssue]
except ImportError:
    from shared import seat_config, seat_layout

#: Root's copy, which the agent cannot write. Never the gate's own fallback, the copy on the volume: root asks this
#: with an empty environment.
SETTINGS = seat_layout.CUSTOMER_YAML
STORE_ENV = "SMD_EXPOSURE_OVERRIDE_DB_PATH"
STORE = "/opt/data/smd/exposure_override.db"
#: How long a client's change being written is waited out, as the gate waits.
BUSY_S = 5.0

#: What :func:`level` answers when it could not look.
UNKNOWN = "unread"
#: What :func:`refused` answers: the two reasons a save may not start.
NOT_PERMITTED = "seat_not_permitted"
UNREAD = "seat_limit_unread"

#: The level each kind of action runs at. A kind not named here is refused: this answers only for what is asked of it.
RUNS_AT = {seat_config.SAVING: "autonomous"}


class _Unread(Exception):
    """The settings name no Operator whose limit could be read."""


def held(change: str, bound: str) -> str:
    """A client's change, never looser than ``bound``. A bound that is no level permits nothing."""
    return max(change, bound if bound in seat_config.LEVELS else "refused", key=seat_config.LEVELS.index)


def changes(conn: sqlite3.Connection, customer: str, operator: str) -> dict[str, str]:
    """The client's own changes, by kind of action. One that is no level is none."""
    rows = conn.execute(
        "SELECT action_class, ceiling FROM exposure_override WHERE customer = ? AND persona = ?", (customer, operator)
    ).fetchall()
    found = {str(kind): seat_config.changed_level(str(kind), str(stored)) for kind, stored in rows}
    return {kind: level for kind, level in found.items() if level}


def _operator(settings: dict[str, Any]) -> dict[str, Any]:
    """The Operator the gateway runs as: the one the environment names, else the one the seat's boot picks
    (operator/templates/bootstrap.sh: the first active, else the first)."""
    listed = settings.get("personas") or []
    named = [p for p in listed if isinstance(p, dict) and p.get("slug")]
    slug = seat_config.persona()
    if slug:
        named = [p for p in named if p["slug"] == slug]
    else:
        named = [p for p in named if p.get("status") == "active"] or named
    if not named:
        raise _Unread
    return named[0]


def _written(operator: dict[str, Any], key: str, action_class: str) -> str | None:
    """One value in the Operator's settings; one that is no level counts as not written."""
    written = operator.get("entitlements")
    levels = written.get(key) if isinstance(written, dict) else None
    value = str(levels.get(action_class)) if isinstance(levels, dict) else None
    return value if value in seat_config.LEVELS else None


def _changed(customer: str, operator: str, action_class: str) -> str | None:
    """The client's own change, or None. No store, or one with no table yet, is a client who changed nothing. Raises
    when there is a store and it cannot be read."""
    db = os.environ.get(STORE_ENV) or STORE
    try:
        os.stat(db)  # not os.path.exists: it answers False for a file in a folder this process may not search
    except (FileNotFoundError, NotADirectoryError):
        return None
    conn = sqlite3.connect(f"{Path(db).absolute().as_uri()}?mode=ro", uri=True, timeout=BUSY_S)
    try:
        table = "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'exposure_override'"
        return changes(conn, customer, operator).get(action_class) if conn.execute(table).fetchone() else None
    finally:
        conn.close()


def _level(action_class: str) -> str:
    """The level in force: what was written, or the client's change, never looser than the limit (what was written,
    where no limit is). ``refused`` when nothing was written."""
    path = os.environ.get(seat_config.FILE_VAR) or SETTINGS
    settings = seat_config.load(path, encoding="utf-8", on_missing="raise")
    operator = _operator(settings)
    written = _written(operator, "exposure", action_class) or "refused"
    # The gate files a client's change under the seat's name in its environment; root's has none, the settings do.
    customer = seat_config.slug(on_missing="none", alternate="first") or str(settings.get("customer_id") or "")
    change = _changed(customer, str(operator["slug"]), action_class)
    if change is None:
        return written
    return held(change, _written(operator, "exposure_ceiling", action_class) or written)


def level(action_class: str) -> str:
    """The level in force for an action of this kind, or ``unread``. Read afresh each time it is asked."""
    try:
        return _level(action_class)
    except Exception:  # noqa: BLE001 - whatever keeps a reader from the limit, it could not look
        return UNKNOWN


def refused(action_class: str) -> str:
    """Why an action of this kind may not start on this seat: ``seat_not_permitted``, ``seat_limit_unread``, or ""
    when it may."""
    at = level(action_class)
    if at == UNKNOWN:
        return UNREAD
    return "" if at == RUNS_AT.get(action_class) else NOT_PERMITTED


__all__ = [
    "NOT_PERMITTED",
    "SETTINGS",
    "STORE",
    "STORE_ENV",
    "UNKNOWN",
    "UNREAD",
    "changes",
    "held",
    "level",
    "refused",
]
