"""Withdraw what the seat kept itself, a rule a person stated or a lesson learned: the root half (2026-12-22).

WHY. What somebody at the firm says about how work is done, or teaches by correcting it, is kept
(``core/knowledge_base/rule_record_stated.py``), and the rule carries :data:`APPLIED_AS` as its
``applied_by``. When the firm asks for it to go, or the attorney leaves, SMD runs
``python -m workspace_broker.preference_purge``: the broker finds those rules, spools a
``firm_retire`` run whose submission carries ``withdraw`` in place of ``retire``, and this
module removes them through the intake's ``_put_and_converge``, as every rule installs, so
the vault, the live store and ``wording.json`` converge without them.

ROOT RE-CHECKS. Only a rule this property holds whose ``applied_by`` is :data:`APPLIED_AS`,
or an item learned from past work, whoever kept it, is withdrawn: a run naming any other rule (one the firm confirmed, one SMD recorded by hand)
is refused whole and nothing is written. An id already gone is a retry: it is said so.
Every other rule is left byte for byte. Ids only in what this returns.
"""

from __future__ import annotations

import re
from typing import Any

from core.knowledge_base import wording_rules_store

#: The installed rule's mark (``core/knowledge_base/preference_marker.py`` ``APPLIED_AS``).
APPLIED_AS = "operator:stated-in-revision"
FIELDS = ("ids", "withdrawn_by", "at")
MAX_IDS = 50
_SEGMENT = re.compile(r"\A[a-z0-9_]{1,64}\Z")
_ID = re.compile(r"\A[0-9a-f]{8}\Z")


def check(sub: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
    """The submission's class, property and ids, or the reasons it is refused."""
    withdraw = sub.get("withdraw")
    if not isinstance(withdraw, dict) or set(withdraw) != set(FIELDS):
        return None, [f"withdraw must be {{{', '.join(FIELDS)}}}"]
    output_class, prop = str(sub.get("output_class") or ""), str(sub.get("property") or "")
    problems = (
        []
        if _SEGMENT.match(output_class)
        else [f"output_class {output_class!r} outside the charset"]
    )
    if prop not in ("voice", "format"):
        problems.append(f"property must be voice or format; got {prop!r}")
    ids = withdraw.get("ids")
    if not (isinstance(ids, list) and 0 < len(ids) <= MAX_IDS and len(set(ids)) == len(ids)):
        problems.append(f"withdraw.ids must be 1 to {MAX_IDS} distinct rule ids")
    elif not all(isinstance(i, str) and _ID.match(i) for i in ids):
        problems.append("withdraw.ids must be rule ids")
    if not all(
        isinstance(withdraw.get(k), str) and withdraw[k].strip() for k in ("withdrawn_by", "at")
    ):
        problems.append("withdraw.withdrawn_by and withdraw.at must be given")
    return (
        {"output_class": output_class, "property": prop, "ids": ids} if not problems else None
    ), problems


def drop(adjustments: list[Any], ids: list[str]) -> tuple[list[Any] | None, list[str]]:
    """(the adjustments without ``ids``, notes), or (None, why) when one is not a rule stated in a revision."""
    by_id = {a.get("id"): a for a in adjustments if isinstance(a, dict)}
    other = [
        i
        for i in ids
        if i in by_id
        and by_id[i].get("applied_by") != APPLIED_AS
        and not wording_rules_store.learned(by_id[i])
    ]
    if other:
        return None, [
            f"rule {i} was not stated in a revision request; nothing was withdrawn" for i in other
        ]
    gone = [i for i in ids if i not in by_id]
    kept = [a for a in adjustments if not (isinstance(a, dict) and a.get("id") in ids)]
    return kept, [f"rule {i} is already gone from this property" for i in gone]


def install(intake: Any, run_id: str, sub: dict[str, Any]) -> dict[str, Any]:
    """Remove ``withdraw.ids`` from the property's adjustments, re-checked here."""
    from establish_intake.intake import STATUS_REJECTED

    plan, problems = check(sub)
    if plan is None:
        return intake._result(run_id, "install", STATUS_REJECTED, reasons=problems)

    def _merge(current: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry = dict(current)
        existing = entry.get("adjustments")
        if not isinstance(
            existing, list
        ):  # no such property, or a stored document nobody could read
            return None, ["the property's rules could not be read; nothing was withdrawn"]
        kept, notes = drop(existing, plan["ids"])
        if kept is None:
            return None, notes
        entry["adjustments"] = kept
        return entry, notes

    return intake._put_and_converge(
        run_id=run_id,
        staging_id=None,
        output_class=plan["output_class"],
        prop=plan["property"],
        merge=_merge,
        extra={"scope": "firm_retire", "withdrawn": plan["ids"]},
    )


__all__ = ["APPLIED_AS", "FIELDS", "check", "drop", "install"]
