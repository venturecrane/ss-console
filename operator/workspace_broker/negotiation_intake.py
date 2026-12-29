"""What the negotiation lane's submit reads from the seat's customer.yaml, each
reader one small, testable function. All authored, none from the model:

* the skill entry ``negotiation-watch`` (listed, enabled, ``initiation``), its
  settings (scalars, ADR 0075): ``scheduled_recipients`` (who is emailed about
  each new offer; the first entry, a Named Administrator),
  ``monthly_budget_usd`` and ``per_job_cap_usd`` (runaway guards),
  ``matter_statuses`` and ``firm_words`` (comma-separated);
* whether a persona's cron list targets the skill (the firm's enable act);
* ``smokeball_layouts.settlement_negotiations_design``, the firm's authored
  Negotiation Details design, which finds a tab that has no rows yet.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from . import seat_config

SKILL_NAME = "negotiation-watch"
RECIPIENTS_KEY = "scheduled_recipients"


def _load(path: str | Path) -> dict[str, Any]:

    doc = seat_config.load(Path(path), encoding="utf-8", on_missing="raise") or {}
    return doc if isinstance(doc, dict) else {}


def skill_entry(path: str | Path) -> dict[str, Any] | None:
    """The skill's entry, or None unless the seat LISTS it and does not disable
    it. Omission is refusal (ADR 0035)."""
    try:
        doc = _load(path)
    except Exception:  # noqa: BLE001 - an unreadable seat config enables nothing
        return None
    for persona in doc.get("personas") or []:
        for skill in (persona or {}).get("skills") or []:
            if isinstance(skill, dict) and skill.get("name") == SKILL_NAME:
                return None if skill.get("enabled") is False else skill
    return None


def settings_of(entry: dict[str, Any] | None) -> dict[str, Any]:
    settings = (entry or {}).get("settings")
    return settings if isinstance(settings, dict) else {}


def scheduled_allowed(entry: dict[str, Any] | None) -> bool:
    initiation = (entry or {}).get("initiation")
    return isinstance(initiation, dict) and initiation.get("scheduled") is True


def _csv(settings: dict[str, Any], key: str) -> list[str]:
    value = settings.get(key)
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return []
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


def scheduled_recipients(settings: dict[str, Any]) -> list[str]:
    return [v.lower() for v in _csv(settings, RECIPIENTS_KEY)]


def matter_statuses(settings: dict[str, Any]) -> list[str]:
    return _csv(settings, "matter_statuses") or ["Open"]


def firm_words(settings: dict[str, Any]) -> list[str]:
    return [w.lower() for w in _csv(settings, "firm_words") if w.isalpha() and 3 <= len(w) <= 40]


def usd(settings: dict[str, Any], key: str) -> float | None:
    value = settings.get(key)
    if isinstance(value, str):
        try:
            value = float(value)
        except ValueError:
            return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
        return None
    return float(value)


def seed_saved_before(settings: dict[str, Any]) -> str | None:
    """The authored first-run seed cutoff, normalized to ``YYYY-MM-DDTHH:MM:SSZ``;
    "" when unauthored (seed every file present); None when authored but not a
    UTC ISO timestamp (the submit refuses rather than guess)."""
    raw = settings.get("seed_saved_before")
    if raw is None or raw == "":
        return ""
    from datetime import datetime, timezone

    try:
        when = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if when.tzinfo is None:
        return None
    return when.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def cron_row_live(path: str | Path) -> bool:
    try:
        doc = _load(path)
    except Exception:  # noqa: BLE001 - unreadable is not live
        return False
    return any(
        isinstance(row, dict) and row.get("skill") == SKILL_NAME
        for persona in doc.get("personas") or []
        for row in (persona or {}).get("cron") or []
    )


def firm_domains(path: str | Path) -> list[str]:
    """The firm's own mail domains: the whole-domain grants of its organization roster
    (``scope.inbound_allow_from``, ADR 0055: ``@<the firm's domain>``), sorted. The seat decides by
    them whose message makes an offer (``tasks.negotiation.votes``: the firm's, or the other side's).
    A person's address on the roster (an SMD operator's) is not the firm's domain. Unreadable or
    unauthored is empty, and the seat's writer then refuses to decide whose any message is."""
    from .recipient_policy import split_authored

    try:
        scope = _load(path).get("scope") or {}
    except Exception:  # noqa: BLE001 - unreadable is empty; the seat refuses on it, never guesses
        return []
    _exact, domains = split_authored(scope.get("inbound_allow_from") if isinstance(scope, dict) else None)
    return sorted(domains)


def firm_names(path: str | Path) -> list[str]:
    """The firm's own names as the seat authors them (``customer_name`` and ``firm_identity.name``), each a
    phrase of two words or more: a letter shows no mail address, so the seat tells the firm's letterhead and
    a letter addressed to the firm by these (``tasks.negotiation.quotes.Firm``). A one-word name is dropped,
    never matched inside another name. Unreadable or unauthored is empty."""
    try:
        doc = _load(path)
    except Exception:  # noqa: BLE001 - unreadable is empty; a letter is then surfaced, never entered
        return []
    raw_ident = doc.get("firm_identity")
    ident: dict[str, Any] = raw_ident if isinstance(raw_ident, dict) else {}
    out: list[str] = []
    for raw in (doc.get("customer_name"), ident.get("name")):
        name = " ".join(str(raw or "").split())
        if len(name.split()) >= 2 and len(name) <= 120 and name not in out:
            out.append(name)
    return out


def negotiation_design(path: str | Path) -> str:
    try:
        block = _load(path).get("smokeball_layouts") or {}
    except Exception:  # noqa: BLE001 - unauthored is empty; the runner falls back to the tab's keys
        return ""
    value = block.get("settlement_negotiations_design") if isinstance(block, dict) else None
    return value.strip().lower() if isinstance(value, str) else ""


__all__ = [
    "SKILL_NAME",
    "cron_row_live",
    "firm_domains",
    "firm_names",
    "firm_words",
    "matter_statuses",
    "negotiation_design",
    "scheduled_allowed",
    "scheduled_recipients",
    "seed_saved_before",
    "settings_of",
    "skill_entry",
    "usd",
]
