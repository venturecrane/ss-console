"""Who a new-message SMD note may reach: the one rule the three readers share.

WHY ITS OWN MODULE (2026-12-09). The note is leaving the smd-note skill for a
root-only broker call (``note_send``), so the list of who a new-message note may
reach moves from the skill's entry (``personas[].skills[smd-note].settings.
scheduled_recipients``, a comma-separated string) to a seat-level key,
``scope.note_recipients`` (a list of exact addresses, each a Named
Administrator: the TS and the on-seat validators hold that, ADR 0094). Three
readers decide on it: ``note_verbs`` (the note's preview), ``reply_scheduled``
(the bound send) and ``participant_fence`` (the fence's ``skill:smd-note``
lane). Each reads EITHER home through this module, so the skill entry can be
removed only after every seat that writes notes runs this code, and no reader
can disagree with another about who is authored.

THE RULE. The seat-level key, when it is authored at all, is the list: it is
the newer home and the one the skill entry is retired into, so an authored
empty list authors nobody. When it is absent, the enabled smd-note skill's
``settings.scheduled_recipients`` is read exactly as before. A seat with
neither authors nobody.
"""

from __future__ import annotations

from typing import Any

from .recipient_policy import normalize_address

SKILL_NAME = "smd-note"
SKILL_KEY = "scheduled_recipients"
#: The seat-level home: ``scope.note_recipients``.
SEAT_KEY = "note_recipients"


def _addresses(value: Any) -> list[str]:
    if isinstance(value, str):
        value = value.split(",")
    if not isinstance(value, list):
        return []
    return [a for a in (normalize_address(v) for v in value if isinstance(v, str)) if a]


def seat_level(doc: Any) -> list[str] | None:
    """``scope.note_recipients``, canonical, or None when the seat does not author the key. The key is a
    list of exact addresses (both validators refuse anything else); a value of another shape, or an entry
    that is not a person's address, authors nobody rather than being read leniently."""
    scope = doc.get("scope") if isinstance(doc, dict) else None
    raw = scope.get(SEAT_KEY) if isinstance(scope, dict) else None
    if raw is None:  # absent or null: not authored, as both validators read it
        return None
    if not isinstance(raw, list):
        return []
    return [a for a in _addresses(raw) if "@" in a and not a.startswith("@")]


def skill_level(doc: Any) -> list[str]:
    """The enabled smd-note skill's ``settings.scheduled_recipients``, canonical.
    An unlisted or disabled skill authors nobody. Read exactly as ``note_verbs`` read it before the
    seat-level key (a persona that is not a mapping raises, as it did), so the old path is unchanged."""
    for persona in (doc.get("personas") or []) if isinstance(doc, dict) else []:
        for skill in (persona or {}).get("skills") or []:
            if not isinstance(skill, dict) or skill.get("name") != SKILL_NAME or skill.get("enabled") is not True:
                continue
            settings = skill.get("settings")
            return _addresses(settings.get(SKILL_KEY) if isinstance(settings, dict) else None)
    return []


def authored(doc: Any) -> list[str]:
    """Who a new-message note may reach on this seat: the seat-level key when
    authored, else the smd-note skill's entry (the module docstring)."""
    found = seat_level(doc)
    return skill_level(doc) if found is None else found


__all__ = ["SEAT_KEY", "SKILL_KEY", "SKILL_NAME", "authored", "seat_level", "skill_level"]
