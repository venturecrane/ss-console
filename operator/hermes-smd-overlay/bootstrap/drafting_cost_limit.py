"""The on-box rules for ``drafting_cost_limit`` (the console's are ``sections-drafting-cost-limit.ts``): what a
firm has agreed to pay for drafting in one billing cycle. Kept out of ``validate.py``, which is at its module-size
ceiling.

Absent means no limit. The reader is the broker's ``workspace_broker/drafting_usage.py`` ``settings_of``: a block
it cannot read holds nothing and pages SMD, so what it cannot read is refused here, an authored-but-empty block
included. An unknown key is refused too, because a misspelled one would be a setting nobody reads.

So is a block on a seat with no billing-cycle day the broker can read (``medchron_ledger.py``
``cycle_from_customer_yaml``): elsewhere that means the calendar month; here it would bill the wrong days.
"""

from __future__ import annotations

import math
import re
from datetime import date
from typing import Any

from shared.work_kinds import JOB_LANES, LANE_SKILL

BLOCK = "drafting_cost_limit"
_AMOUNTS = ("per_cycle_usd", "tell_at_usd", "ask_step_usd")
_KEYS = (*_AMOUNTS, "work_kinds", "copy_to")
_CYCLE_DAY = "chronology_package_cycle_anchor_day"
_CYCLE_FROM = "chronology_package_cycle_effective_from"


def _is_amount(value: Any) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool) and 0 < value < math.inf


def _has_cycle_day(cfg: dict[str, Any]) -> bool:
    """Whether the broker would read a cycle day: the first listing of the chronology skill, as it takes it."""
    personas = cfg.get("personas")
    listed = [
        skill
        for persona in (personas if isinstance(personas, list) else [])
        if isinstance(persona, dict) and isinstance(persona.get("skills"), list)
        for skill in persona["skills"]
        if isinstance(skill, dict) and skill.get("name") == LANE_SKILL["medchron"]
    ]
    settings = listed[0].get("settings") if listed else None
    if not isinstance(settings, dict) or listed[0].get("enabled") is False:
        return False
    day = settings.get(_CYCLE_DAY)
    if isinstance(day, bool) or not isinstance(day, int) or not 1 <= day <= 31:
        return False
    return _CYCLE_FROM not in settings or _is_date(settings[_CYCLE_FROM])


def _is_date(value: Any) -> bool:
    if not isinstance(value, str) or not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def errors_for(cfg: dict[str, Any]) -> list[str]:
    """Every rule the seat's block breaks, as ``validate.py`` error lines."""
    if BLOCK not in cfg:
        return []
    raw = cfg[BLOCK]
    if not isinstance(raw, dict):
        return [f"{BLOCK}: must be a mapping when present; got {type(raw).__name__}"]
    out = [f"{BLOCK}.{key}: is not one of {', '.join(_KEYS)}" for key in raw if key not in _KEYS]
    if not _has_cycle_day(cfg):
        out.append(
            f"{BLOCK}: needs the firm's billing cycle: {LANE_SKILL['medchron']}, enabled, with {_CYCLE_DAY} a "
            f"whole number from 1 to 31 (and any {_CYCLE_FROM} a quoted 'YYYY-MM-DD')"
        )
    unread = [key for key in _AMOUNTS if not _is_amount(raw.get(key))]
    out += [f"{BLOCK}.{key}: must be an amount in dollars above zero" for key in unread]
    if not {"per_cycle_usd", "tell_at_usd"} & set(unread):
        if raw["tell_at_usd"] > raw["per_cycle_usd"]:
            out.append(f"{BLOCK}.tell_at_usd: must not be above per_cycle_usd")
    work_kinds = raw.get("work_kinds")
    if (
        not isinstance(work_kinds, list)
        or not work_kinds
        or any(k not in JOB_LANES for k in work_kinds)
    ):
        out.append(
            f"{BLOCK}.work_kinds: must list one or more kinds of work ({', '.join(JOB_LANES)})"
        )
    copy_to = raw.get("copy_to", [])
    if not isinstance(copy_to, list) or not all(
        isinstance(c, str) and c.count("@") == 1 for c in copy_to
    ):
        out.append(f"{BLOCK}.copy_to: must be a list of email addresses when present")
    return out


__all__ = ["BLOCK", "errors_for"]
