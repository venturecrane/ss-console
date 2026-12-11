"""The on-box rules for two ``scope`` lists of people: ``scope.admins`` and
``scope.note_recipients`` (the console's are ``checkAdmins`` in
``sections-scope.ts`` and ``checkNoteRecipients`` in
``sections-note-recipients.ts``). Split out of ``validate.py``, which is at its
module-size ceiling; the second list is checked against the first.

``scope.admins`` (ss ADR 0085 §2), the Operator-admin allow list. Each entry
must be an EXACT person email address (``local@domain``), canonicalized
lowercase. ``@domain`` grants are rejected outright: an admin is a person, and
a domain grant would make every colleague on the firm's domain an
establishment authority, precisely the widening §2 exists to prevent.
Duplicates (after canonicalization) are rejected so the authored list stays
reviewable as the literal set of people who speak for the firm.

``scope.note_recipients``: who a new-message SMD note may reach (the broker's
``workspace_broker/note_recipients.py``), the seat-level home of what the
smd-note skill's ``settings.scheduled_recipients`` authored. The rules are
``scope.rule_requests_to``'s, for the same reason: the broker refuses a note to
anyone who is not a Named Administrator, so an entry that is not on
``scope.admins`` would author a recipient no note can reach. Exact person
addresses, no address twice, every address an admin. Absent is valid: the
skill entry, where authored, is read instead.

Each function returns ``validate.py`` error lines; ``canon`` is
``validate._canon_roster_address``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

NOTE_KEY = "note_recipients"


def admins_errors(scope: Any, canon: Callable[[str], str | None]) -> list[str]:
    """Every rule ``scope.admins`` breaks."""
    if not isinstance(scope, dict) or scope.get("admins") is None:
        return []
    raw = scope["admins"]
    if not isinstance(raw, list):
        return [f"scope.admins must be a list; got {type(raw).__name__}"]
    seen: set[str] = set()
    out: list[str] = []
    for i, entry in enumerate(raw):
        prefix = f"scope.admins[{i}]"
        address = canon(entry) if isinstance(entry, str) and entry.strip() else ""
        if address == "":
            out.append(f"{prefix}: must be a non-empty string email address")
        elif address is None:
            out.append(f"{prefix}: {entry!r} must be an exact person address (local@domain)")
        elif address.startswith("@"):
            out.append(
                f"{prefix}: {entry!r} is a domain grant; an Operator admin is a "
                "person, not a domain (ss ADR 0085 §2) — author the exact address"
            )
        elif address in seen:
            out.append(f"{prefix}: duplicate admin address {address!r}")
        else:
            seen.add(address)
    return out


def note_recipients_errors(scope: Any, canon: Callable[[str], str | None]) -> list[str]:
    """Every rule ``scope.note_recipients`` breaks."""
    if not isinstance(scope, dict) or scope.get(NOTE_KEY) is None:
        return []
    raw = scope[NOTE_KEY]
    if not isinstance(raw, list):
        return [f"scope.{NOTE_KEY} must be a list; got {type(raw).__name__}"]
    admins = {canon(a) for a in scope.get("admins") or [] if isinstance(a, str)}
    seen: set[str] = set()
    out: list[str] = []
    for i, entry in enumerate(raw):
        prefix = f"scope.{NOTE_KEY}[{i}]"
        address = canon(entry) if isinstance(entry, str) and entry.strip() else None
        if address is None or address.startswith("@"):
            out.append(f"{prefix}: {entry!r} must be an exact person address (local@domain)")
        elif address in seen:
            out.append(f"{prefix}: duplicate address {address!r}")
        elif address not in admins:
            out.append(
                f"{prefix}: {address!r} is not on scope.admins; a note reaches only a Named Administrator"
            )
        else:
            seen.add(address)
    return out


__all__ = ["NOTE_KEY", "admins_errors", "note_recipients_errors"]
