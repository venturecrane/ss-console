"""The on-box rules for ``drafting_cost_limit``: what a firm agreed to pay for drafting in one billing cycle.
Absent means no limit. The console's half is ``sections-drafting-cost-limit.ts``; the parity cases hold the two
together."""

from __future__ import annotations

from typing import Any

from shared.smd_addresses import is_smd_address
from shared.work_kinds import KIND_SKILL, WORK_KINDS

BLOCK = "drafting_cost_limit"
_CYCLE_DAY = "chronology_package_cycle_anchor_day"


def errors_for(cfg: dict[str, Any]) -> list[str]:
    """Every rule the seat's block breaks."""
    if BLOCK not in cfg:
        return []
    raw = cfg[BLOCK] if isinstance(cfg[BLOCK], dict) else {}
    usd: list[Any] = [raw.get(k) for k in ("tell_at_usd", "per_cycle_usd", "ask_step_usd")]
    kinds, copy_to = raw.get("work_kinds"), raw.get("copy_to", [])
    scope = cfg.get("scope")
    admins = (scope.get("admins") if isinstance(scope, dict) else None) or []
    out = []
    if not (all(type(v) in (int, float) and v > 0 for v in usd) and usd[0] <= usd[1]):
        out.append(
            "per_cycle_usd, tell_at_usd and ask_step_usd must be dollars above zero, tell_at_usd not above "
            "per_cycle_usd"
        )
    if not (isinstance(kinds, list) and kinds and all(k in WORK_KINDS for k in kinds)):
        out.append(f"work_kinds must list one or more of {', '.join(WORK_KINDS)}")
    if not (isinstance(copy_to, list) and all(isinstance(c, str) and "@" in c for c in copy_to)):
        out.append("copy_to must be a list of email addresses")
    if not _has_cycle_day(cfg):
        out.append(f"needs the firm's billing cycle: {_CYCLE_DAY} on {KIND_SKILL['medchron']}")
    if all(is_smd_address(a) for a in admins):
        out.append(
            "needs an administrator on scope.admins who is not at SMD, to approve more drafting"
        )
    return [f"{BLOCK}: {says}" for says in out]


def _has_cycle_day(cfg: dict[str, Any]) -> bool:
    """Without the day the seat would bill the calendar month. Its reader takes the first listing of the skill."""
    for persona in cfg.get("personas") or []:
        for skill in (persona.get("skills") if isinstance(persona, dict) else None) or []:
            if isinstance(skill, dict) and skill.get("name") == KIND_SKILL["medchron"]:
                day = (skill.get("settings") or {}).get(_CYCLE_DAY)
                return skill.get("enabled") is not False and type(day) is int
    return False


__all__ = ["BLOCK", "errors_for"]
