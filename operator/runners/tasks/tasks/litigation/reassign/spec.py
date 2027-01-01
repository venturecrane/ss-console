"""The reassignment's request, re-validated on the runner (the broker's
package is not on the runner's venv; ``workspace_broker/litigation_reassign.py``
validates the same shape before it queues), and the staff resolution.

``approved`` is null on a first run, which only makes the list, else exactly what
an administrator said yes to, by id. It is required: a runner from before it
refuses the task, and this one refuses a task without it.

RESOLUTION, against ``GET /staff``. A name matches a staff record by its full
name (whitespace and case normalized: one record on the first client reads
"Maricela  Mendoza"), else by one of its words (a first or a last name), else,
for a single word, as the start of a first name ("Ed" is Edward). Records that
share one full name are ONE person (the first client carries two "Edward
Schade" records, one disabled): all their ids are that person's. Two different
full names is ambiguity, and the task refuses rather than guesses. The person
the cases move TO must have exactly one active record (enabled, not former).
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

STATUSES = ("Open", "Pending", "Closed")
MAX_FROM = 6
MAX_ATTORNEYS = 6
MAX_NAME = 100
ROLES = ("from", "to", "attorney")
_KEYS = frozenset(
    "from_names to_name attorney_names litigation_only statuses all_events leave keep_to approved".split()
)
_APPROVED = frozenset("from_ids to_id cases events seen".split())
_ID = re.compile(r"^[A-Za-z0-9_-]{1,80}$")


class SpecError(ValueError):
    pass


def _names(raw: Any, key: str, cap: int, allow_empty: bool) -> list[str]:
    if not isinstance(raw, list) or not all(isinstance(n, str) for n in raw):
        raise SpecError(f"reassign.{key} must be a list of names")
    names = [" ".join(n.split()) for n in raw]
    if (not names and not allow_empty) or len(names) > cap or any(not n or len(n) > MAX_NAME for n in names):
        raise SpecError(f"reassign.{key} must hold up to {cap} names of at most {MAX_NAME} characters")
    return names


def _cases(raw: Any, key: str) -> list[dict[str, str]]:
    shaped = isinstance(raw, list) and all(
        isinstance(c, dict)
        and set(c) == {"case", "words"}
        and all(isinstance(v, str) and v.strip() for v in c.values())
        for c in raw
    )
    if not shaped:
        raise SpecError(f"reassign.{key} must be a list of {{case, words}}")
    return [{"case": " ".join(c["case"].split()), "words": " ".join(c["words"].split())} for c in raw]


def _approved(raw: Any) -> dict[str, Any] | None:
    if raw is None:
        return None
    if not isinstance(raw, dict) or set(raw) != _APPROVED:
        raise SpecError(f"reassign.approved carries exactly {sorted(_APPROVED)}, or null")
    lists = {k: raw[k] for k in ("from_ids", "cases", "events", "seen")}
    if not all(isinstance(v, list) for v in lists.values()) or not lists["from_ids"]:
        raise SpecError("reassign.approved holds lists of ids")
    if not all(isinstance(i, str) and _ID.match(i) for i in [raw["to_id"], *(i for v in lists.values() for i in v)]):
        raise SpecError("reassign.approved holds ids only")
    return {"to_id": raw["to_id"], **lists}


def validate(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict) or set(raw) != _KEYS:
        raise SpecError(f"reassign carries exactly {sorted(_KEYS)}")
    to = raw["to_name"]
    if not isinstance(to, str) or not to.strip() or len(to) > MAX_NAME:
        raise SpecError("reassign.to_name must be one name")
    if not isinstance(raw["litigation_only"], bool) or not isinstance(raw["all_events"], bool):
        raise SpecError("reassign.litigation_only and reassign.all_events must be true or false")
    st = raw["statuses"]
    if not (isinstance(st, list) and st and set(st) <= set(STATUSES) and len(set(st)) == len(st)):
        raise SpecError(f"reassign.statuses must be a non-empty subset of {list(STATUSES)}")
    return {
        "from_names": _names(raw["from_names"], "from_names", MAX_FROM, False),
        "to_name": " ".join(to.split()),
        "attorney_names": _names(raw["attorney_names"], "attorney_names", MAX_ATTORNEYS, True),
        "litigation_only": raw["litigation_only"],
        "statuses": [s for s in STATUSES if s in st],
        "all_events": raw["all_events"],
        "leave": _cases(raw["leave"], "leave"),
        "keep_to": _cases(raw["keep_to"], "keep_to"),
        "approved": _approved(raw["approved"]),
    }


# ---- resolution -------------------------------------------------------------------
def norm(text: Any) -> str:
    return " ".join(str(text or "").split()).lower()


def full_name(row: dict[str, Any]) -> str:
    return " ".join(f"{row.get('firstName') or ''} {row.get('lastName') or ''}".split())


def active(row: dict[str, Any]) -> bool:
    """Enabled and not former. A record that does not say so is not active
    (the person cases move TO must be provably able to work them)."""
    return row.get("enabled") is True and row.get("former") is not True


@dataclass(frozen=True)
class Person:
    name: str
    ids: tuple[str, ...]
    active_ids: tuple[str, ...]


class Unresolved(Exception):
    """A name the staff list cannot settle. ``kind``: unknown, ambiguous,
    inactive (TO only), same (TO is also a FROM person). ``index``: which of
    the request's names in that role it is, so the reply names that one."""

    def __init__(self, role: str, kind: str, name: str, matches: int = 0, index: int = 0) -> None:
        super().__init__(f"staff_unresolved: {role} {kind} {index}")
        self.role, self.kind, self.name, self.matches = role, kind, name, matches


def _hits(q: str, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    exact = [r for r in rows if norm(full_name(r)) == q]
    if exact:
        return exact
    words = [r for r in rows if q in norm(full_name(r)).split(" ")]
    if words or " " in q or len(q) < 2:
        return words
    return [r for r in rows if norm(r.get("firstName")).startswith(q)]


def resolve(name: str, rows: list[dict[str, Any]], role: str, index: int = 0) -> Person:
    q = norm(re.sub(r"['’]s$", "", name.strip()))
    staff = [r for r in rows if isinstance(r, dict) and isinstance(r.get("id"), str) and r["id"].strip()]
    hits = _hits(q, staff) if q else []
    if not hits:
        raise Unresolved(role, "unknown", name, 0, index)
    people = {norm(full_name(r)) for r in hits}
    if len(people) > 1:
        raise Unresolved(role, "ambiguous", name, len(people), index)
    ids = tuple(sorted({r["id"].strip().lower() for r in hits}))
    act = tuple(sorted({r["id"].strip().lower() for r in hits if active(r)}))
    return Person(full_name(hits[0]), ids, act)


def _people(names: list[str], rows: list[dict[str, Any]], role: str) -> list[Person]:
    """Each person once, however many ways the request names them."""
    return list(dict.fromkeys(resolve(n, rows, role, i) for i, n in enumerate(names)))


def resolve_all(spec: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """{"from": [Person], "to": Person, "to_id": str, "attorneys": [Person]}
    or ``Unresolved``."""
    frm = _people(spec["from_names"], rows, "from")
    to = resolve(spec["to_name"], rows, "to")
    if len(to.active_ids) != 1:
        raise Unresolved("to", "inactive" if not to.active_ids else "ambiguous", spec["to_name"], len(to.active_ids))
    if set(to.ids) & {i for p in frm for i in p.ids}:
        raise Unresolved("to", "same", spec["to_name"])
    attorneys = _people(spec["attorney_names"], rows, "attorney")
    return {"from": frm, "to": to, "to_id": to.active_ids[0], "attorneys": attorneys}


def of_approved(spec: dict[str, Any], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """The people of an approved list, by the ids it was approved with: a name is never resolved a second time.
    The person the cases go to must still be active, or ``Unresolved``."""
    ok = spec["approved"]
    by_id = {str(r.get("id") or "").strip().lower(): r for r in rows if isinstance(r, dict)}
    if not active(by_id.get(ok["to_id"]) or {}):
        raise Unresolved("to", "inactive", spec["to_name"])
    names: dict[str, list[str]] = {}
    for i in ok["from_ids"]:
        names.setdefault(full_name(by_id.get(i) or {}) or " and ".join(spec["from_names"]), []).append(i)
    frm = [Person(n, tuple(ids), ()) for n, ids in names.items()]
    to = Person(full_name(by_id[ok["to_id"]]), (ok["to_id"],), (ok["to_id"],))
    return {
        "from": frm,
        "to": to,
        "to_id": ok["to_id"],
        "attorneys": [Person(n, (), ()) for n in spec["attorney_names"]],
    }


__all__ = [
    "Person",
    "SpecError",
    "Unresolved",
    "active",
    "full_name",
    "norm",
    "of_approved",
    "resolve",
    "resolve_all",
    "validate",
]
