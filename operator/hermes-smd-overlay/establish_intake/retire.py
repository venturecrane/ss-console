"""Retire one installed firm rule as a duplicate of another: the root half (2026-12-02).

WHY. A firm's rule can be stored twice: the second time as a sentence that only
points at the first ("this should apply to every response"). Nothing could take
the duplicate out. ``rule_close`` refuses a committed rule, and a restatement
replaces only the same person's same words. So SMD retires it from its side:
the broker's ``rule_retire_by_smd`` (root only) checks it and spools a
``firm_retire`` run, and this module installs it the way every rule installs,
through the intake's ``_put_and_converge`` (the prior spec copied, the new one
read back, the applier converged), so the seat's live store and ``wording.json``
converge on the property without the retired rule.

ROOT RE-CHECKS. The broker's word alone deletes nothing. At the moment of the
write, both rules must be adjustments of the named property, distinct, and the
surviving rule must reach every document the retired one did: its ``doc_kinds``
a superset, its ``set_types`` none or a superset, its ``attorney`` and
``reader`` none or the same. Otherwise the whole run is refused and nothing is
written. A retired rule already gone is a retry: nothing changes, and it says so.

WHAT IS NOT TOUCHED. The surviving rule, byte for byte, and every other rule.
A job already running froze its rules when it started (``firm_wording.freeze``
in the jobs bundle writes them into the job's own data), so a retire changes
the next job's rules and never a running one's. Ids only in what this returns.
"""

from __future__ import annotations

from typing import Any

#: The broker's spool scope for a retire run (``workspace_broker/rule_retire_verbs.py``).
SCOPE = "firm_retire"
#: The fields of ``retire`` on the submission.
FIELDS = ("id", "duplicate_of", "retired_by", "at")


def _wider(survivor: dict[str, Any], retired: dict[str, Any]) -> list[str]:
    """Why ``survivor`` does not reach every document ``retired`` does; empty if it does."""
    sid, rid = survivor.get("id"), retired.get("id")
    kinds, gone = set(survivor.get("doc_kinds") or ()), set(retired.get("doc_kinds") or ())
    out = []
    if not kinds or not gone:
        out.append(f"rules {sid} and {rid} must both name the document kinds they cover")
    elif not gone <= kinds:
        out.append(
            f"rule {sid} does not cover the document kinds {sorted(gone - kinds)} rule {rid} covers"
        )
    sets, gone_sets = survivor.get("set_types"), retired.get("set_types")
    if sets and (not gone_sets or not set(gone_sets) <= set(sets)):
        out.append(f"rule {sid} covers fewer kinds of set than rule {rid}")
    for key in ("attorney", "reader"):
        if survivor.get(key) and survivor.get(key) != retired.get(key):
            out.append(
                f"rule {sid} is limited to one {key}, and rule {rid} is not limited to that one"
            )
    return out


def drop(
    adjustments: list[Any], rule_id: str, survivor_id: str
) -> tuple[list[Any] | None, list[str]]:
    """``(the property's list without ``rule_id``, notes)`` or ``(None, refusals)``."""
    by_id = {a.get("id"): a for a in adjustments if isinstance(a, dict)}
    survivor = by_id.get(survivor_id)
    if survivor is None:
        return None, [
            f"rule {survivor_id} is not an installed rule of this property; nothing was retired"
        ]
    gone = by_id.get(rule_id)
    if gone is None:
        return list(adjustments), [
            f"rule {rule_id} is already gone from this property; nothing changed"
        ]
    refused = _wider(survivor, gone)
    if refused:
        return None, refused
    return [a for a in adjustments if a is not gone], []


def check(
    sub: dict[str, Any], rule_id_pattern: Any, segment: Any
) -> tuple[dict[str, Any] | None, list[str]]:
    """The submission's class, property and ids, or the reasons it is refused."""
    retire = sub.get("retire")
    if not isinstance(retire, dict) or set(retire) != set(FIELDS):
        return None, [f"retire must be {{{', '.join(FIELDS)}}}"]
    output_class, prop = str(sub.get("output_class") or ""), str(sub.get("property") or "")
    problems = (
        []
        if segment.match(output_class)
        else [f"output_class {output_class!r} outside the charset"]
    )
    if prop not in ("voice", "format"):
        problems.append(f"property must be voice or format; got {prop!r}")
    rid, sid = retire.get("id"), retire.get("duplicate_of")
    if not all(isinstance(v, str) and rule_id_pattern.match(v) for v in (rid, sid)):
        problems.append("retire.id and retire.duplicate_of must be rule ids")
    elif rid == sid:
        problems.append("a rule cannot be retired as a duplicate of itself")
    if not all(isinstance(retire.get(k), str) and retire[k].strip() for k in ("retired_by", "at")):
        problems.append("retire.retired_by and retire.at must be given")
    return (
        {"output_class": output_class, "property": prop, **retire} if not problems else None
    ), problems


def install(intake: Any, run_id: str, sub: dict[str, Any]) -> dict[str, Any]:
    """Remove ``retire.id`` from the property's adjustments, re-checked here."""
    from establish_intake.intake import _ADJUSTMENT_ID, _SAFE_SEGMENT, STATUS_REJECTED

    plan, problems = check(sub, _ADJUSTMENT_ID, _SAFE_SEGMENT)
    if plan is None:
        return intake._result(run_id, "install", STATUS_REJECTED, reasons=problems)

    def _merge(current: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry = dict(current)
        existing = entry.get("adjustments")
        kept, notes = drop(
            list(existing) if isinstance(existing, list) else [], plan["id"], plan["duplicate_of"]
        )
        if kept is None:
            return None, notes
        entry["adjustments"] = kept
        return entry, notes

    extra = {"scope": SCOPE, "retired_id": plan["id"], "duplicate_of": plan["duplicate_of"]}
    return intake._put_and_converge(
        run_id=run_id,
        staging_id=None,
        output_class=plan["output_class"],
        prop=plan["property"],
        merge=_merge,
        extra=extra,
    )


__all__ = ["FIELDS", "SCOPE", "check", "drop", "install"]
