"""A litigation task's scope: the shapes the broker queues, normalized, and the
one key per distinct scope that keeps two tasks for the same people from
running at once; and a turn's named people, checked against the firm's rosters
(``named_scope``).

The shapes: ``{"all": true}``; staff id lists under ``attorney_staff_ids``,
``paralegal_staff_ids`` or both (a matter must match each); or, since
2026-10-24, ``{"people": {"names": [...], "requester": <email or null>}}``:
every matter the named people (and, for "my cases", the requester, found by
email) hold any staff role on, resolved by the runner against Smokeball's
staff list.
"""

from __future__ import annotations

import re
from typing import Any

from .litigation_intake import attorney_roster, named_attorneys, named_paralegals, paralegal_roster
from .litigation_report import EnvelopeError

_UUID = re.compile(r"^[0-9a-fA-F-]{32,40}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")


#: The id lists a scope may carry, in the order ``scope_key`` writes them.
SCOPE_ID_KEYS = ("attorney_staff_ids", "paralegal_staff_ids")


def _ids(raw: Any) -> list[str] | None:
    if isinstance(raw, list) and 0 < len(raw) <= 50 and all(isinstance(i, str) and _UUID.match(i) for i in raw):
        return sorted({i.strip().lower() for i in raw})
    return None


#: A people scope's caps (``{"people": {"names": [...], "requester": ...}}``).
MAX_PEOPLE = 20
MAX_PERSON_CHARS = 100


def _people(raw: Any) -> dict[str, Any] | None:
    """A people scope, normalized, or None. ``names`` are roster names (the
    broker placed each); ``requester`` is the verified sender's address when
    the request said "my cases", else null. At least one of the two."""
    if not (isinstance(raw, dict) and set(raw) == {"names", "requester"}):
        return None
    names, who = raw["names"], raw["requester"]
    if not isinstance(names, list) or len(names) > MAX_PEOPLE or not all(isinstance(n, str) for n in names):
        return None
    clean = sorted({" ".join(n.split()) for n in names})
    if any(not n or len(n) > MAX_PERSON_CHARS for n in clean):
        return None
    if who is not None and not (isinstance(who, str) and _EMAIL.match(who.strip())):
        return None
    who = who.strip().lower() if isinstance(who, str) else None
    if not clean and who is None:
        return None
    return {"names": clean, "requester": who}


def normalize(raw: Any) -> dict[str, Any]:
    if raw == {"all": True}:
        return {"all": True}
    if isinstance(raw, dict) and set(raw) == {"people"}:
        people = _people(raw["people"])
        if people is not None:
            return {"people": people}
    elif isinstance(raw, dict) and raw and set(raw) <= set(SCOPE_ID_KEYS):
        got = {k: _ids(raw[k]) for k in SCOPE_ID_KEYS if k in raw}
        if all(v is not None for v in got.values()):
            return got
    raise EnvelopeError(
        'scope must be {"all": true}, staff id lists under "attorney_staff_ids", "paralegal_staff_ids" or both, '
        'or {"people": {"names": [...], "requester": <email or null>}}'
    )


class ScopeRefused(ValueError):
    """A turn's named scope the firm's rosters do not settle; the message is the sentence to relay."""


#: A turn's named scope: each key -> (roster reader, resolver, envelope key).
_NAMED_SCOPE = {
    "attorneys": (attorney_roster, named_attorneys, "attorney_staff_ids"),
    "paralegals": (paralegal_roster, named_paralegals, "paralegal_staff_ids"),
}


def _place(scope_in: dict[str, Any], firm: dict[str, Any] | None) -> dict[str, dict[str, str]]:
    """``{envelope id key: {roster name: staff id}}`` for every name the turn
    passed, each checked against the firm's rosters.

    A name passed on one side that is on NO roster of that side but
    names exactly one person on the other side's roster is that person,
    on that side: the rosters are authored lists of different people, so
    "Irma's files" passed as an attorney is still Irma's files. Unknown on
    both sides, or ambiguous, refuses with the passed side's sentence."""
    found: dict[str, dict[str, str]] = {}
    for key in sorted(k for k in scope_in if k in _NAMED_SCOPE):
        names = scope_in[key]
        if not isinstance(names, list) or not all(isinstance(n, str) for n in names):
            raise ScopeRefused(f"scope.{key} must be a list of names; nothing was queued")
        other = next(k for k in _NAMED_SCOPE if k != key)
        for name in names:
            side = key
            hits, why = _NAMED_SCOPE[key][1]([name], _NAMED_SCOPE[key][0](firm))
            if why and " is not a" in why:
                alt, alt_why = _NAMED_SCOPE[other][1]([name], _NAMED_SCOPE[other][0](firm))
                if not alt_why:
                    side, hits, why = other, alt, None
            if why:
                raise ScopeRefused(why)
            found.setdefault(_NAMED_SCOPE[side][2], {}).update(dict(hits))
    return found


def named_scope(scope_in: Any, firm: dict[str, Any] | None, requester: str = "") -> Any:
    """The turn's named scope, checked against the firm's rosters (a typo
    is refused here, before anything is queued), as the envelope carries it:

    * people on ONE side only, and/or ``mine`` (2026-10-24, the Captain's
      rule: one person's files are every matter that person holds ANY
      staff role on): ``{"people": {"names": [roster names], "requester":
      <the verified sender when mine, else null>}}``. The runner finds every
      Smokeball record of each person and of the requester by email.
    * attorneys AND paralegals named: their staff ids, and a matter must
      match each (``attorney_staff_ids`` + ``paralegal_staff_ids``), as before.

    ``mine`` with ``all``, or with both sides named, is refused. Any other
    scope passes through for the envelope check."""
    if not isinstance(scope_in, dict) or not scope_in or not set(scope_in) <= {*_NAMED_SCOPE, "mine"}:
        if isinstance(scope_in, dict) and "mine" in scope_in:
            raise ScopeRefused("ask for your own cases or for all of the firm's cases, not both; nothing was queued")
        return scope_in
    mine = scope_in.get("mine", False)
    if not isinstance(mine, bool):
        raise ScopeRefused("scope.mine must be true or false; nothing was queued")
    found = _place(scope_in, firm)
    if len(found) == 2:
        if mine:
            raise ScopeRefused(
                "your own cases cannot be combined with both attorneys and paralegals named; name one side "
                "with your own cases, or both sides without them; nothing was queued"
            )
        return {k: sorted(set(v.values())) for k, v in sorted(found.items())}
    names = sorted({n for side in found.values() for n in side})
    if not names and not mine:
        raise ScopeRefused(f"no {'attorney' if 'attorneys' in scope_in else 'paralegal'} was named; nothing was queued")
    return {"people": {"names": names, "requester": requester if mine else None}}


def scope_key(scope: dict[str, Any]) -> str:
    """One string per distinct scope, so a task underway for one scope never
    blocks a different one: ``all``; ``staff:<ids>`` (attorneys, the key every
    earlier row carries); ``paralegal:<ids>``; ``staff:<ids>|paralegal:<ids>``;
    ``people:<names>`` and/or ``me:<requester>`` (any staff role, 2026-10-24)."""
    report = scope.get("report")
    if report in (
        "deadlines",
        "reassign",
        "discovery12",
    ):  # never blocks (or is blocked by) a status list for the same people
        return f"{report}:" + scope_key({k: v for k, v in scope.items() if k != "report"})
    if scope.get("all") is True:
        return "all"
    people = scope.get("people")
    if isinstance(people, dict):
        named = ["people:" + ",".join(n.lower() for n in people["names"])] if people.get("names") else []
        return "|".join(named + (["me:" + str(people["requester"])] if people.get("requester") else []))
    parts = []
    if scope.get("attorney_staff_ids"):
        parts.append("staff:" + ",".join(scope["attorney_staff_ids"]))
    if scope.get("paralegal_staff_ids"):
        parts.append("paralegal:" + ",".join(scope["paralegal_staff_ids"]))
    return "|".join(parts)


__all__ = ["MAX_PEOPLE", "MAX_PERSON_CHARS", "SCOPE_ID_KEYS", "ScopeRefused", "named_scope", "normalize", "scope_key"]
