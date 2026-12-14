"""The drafting lane's seat settings and the seat's own gates on a submission (split out of drafting_verbs.py,
2026-12-13, so the verbs and their submit stay under their size ceilings; the rules are unchanged)."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

from . import seat_config
from .cycle_window import AnchorInvalid
from .drafting_ledger import ALLOWANCE_KEY, CLASS_LABEL, CLASSES_KEY, DOCUMENT_CLASSES, SKILL_NAME
from .medchron_ledger import admins_from_customer_yaml, cycle_from_customer_yaml


def drafting_skill_settings(path: str | Path) -> dict[str, Any] | None:
    """The drafting skill's authored settings, or None unless the seat LISTS
    the skill and does not disable it. Omission is refusal (ADR 0035)."""
    try:
        doc = seat_config.load(Path(path), encoding="utf-8", on_missing="raise") or {}
    except Exception:  # noqa: BLE001 - an unreadable seat config enables nothing
        return None
    for persona in doc.get("personas") or []:
        for skill in (persona or {}).get("skills") or []:
            if not isinstance(skill, dict) or skill.get("name") != SKILL_NAME:
                continue
            if skill.get("enabled") is False:
                return None
            settings = skill.get("settings")
            return settings if isinstance(settings, dict) else {}
    return None


def allowance_of(settings: dict[str, Any] | None) -> int | None:
    value = (settings or {}).get(ALLOWANCE_KEY)
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


def enabled_classes_of(settings: dict[str, Any] | None) -> frozenset[str]:
    """The classes the seat switched on. Authored as a comma-separated string
    (skill settings are scalars, ADR 0075); a YAML list is read the same way.
    Unauthored is none; an unknown name switches nothing on."""
    value = (settings or {}).get(CLASSES_KEY)
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return frozenset()
    return frozenset(c.strip() for c in value if isinstance(c, str) and c.strip() in DOCUMENT_CLASSES)


def seat_gate(
    customer_yaml: str,
    db: Any,
    envelope: dict[str, Any],
    refused: Callable[..., dict[str, Any]],
    filing_ok: Callable[[dict[str, Any], dict[str, Any]], bool],
) -> dict[str, Any] | tuple[str, str, dict[str, Any]]:
    """The seat's own gates on a submission, before it is routed: the lane switched on, its cycle and
    allowance authored, the requester a Named Administrator, the class switched on, the filing target
    allowed. A refusal, or (cycle anchor, effective from, the allowance as it stands)."""
    klass = envelope["document_class"]
    settings = drafting_skill_settings(customer_yaml)
    if settings is None:
        return refused(
            "the drafting lane is not enabled on this seat (document-drafter is not listed); nothing was queued",
            "lane_not_enabled",
        )
    try:
        anchor, effective_from = cycle_from_customer_yaml(customer_yaml)
    except AnchorInvalid as exc:
        return refused(str(exc), "cycle_unreadable")
    state = db.allowance(allowance_of(settings), anchor_day=anchor, effective_from=effective_from)
    if not state["authored"]:
        return refused(
            f"no drafting allowance is authored for this seat ({ALLOWANCE_KEY}); nothing was queued",
            "allowance_unauthored",
        )
    admins = admins_from_customer_yaml(customer_yaml)
    if not admins:
        return refused(
            "the seat's administrator list (scope.admins) is empty or could not be read, so who may "
            "request a draft cannot be established; nothing was queued",
            "admins_unreadable",
        )
    if envelope["requested_by"] not in admins:
        return refused(
            "a draft may only be requested by one of the firm's Named Administrators, and the "
            "requester on this submission is not one of them; nothing was queued",
            "not_admin",
        )
    # After the requester check, so someone who may not ask never learns
    # which classes the firm has switched on.
    if klass not in enabled_classes_of(settings):
        label = CLASS_LABEL[klass]
        return refused(
            f"{label[0].upper()}{label[1:]} isn't switched on for your firm; nothing was queued",
            "class_not_enabled",
        )
    if not filing_ok(envelope, settings):
        return refused(
            "a draft is filed on the matter it reads, or on the firm's own authored "
            "library matter for a rehearsal; that filing target is neither, so nothing was queued",
            "filing_target",
        )
    return anchor, effective_from, state


__all__ = ["allowance_of", "drafting_skill_settings", "enabled_classes_of", "seat_gate"]
