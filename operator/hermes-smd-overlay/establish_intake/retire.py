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

WHAT PROVES A DUPLICATE (review r28), checked here on the vault's own copy as
the broker checks it (``workspace_broker/rule_retire_match.py``): the two
rules' words are the same once spacing and case are folded, or the retired
rule only points back at the survivor (its ``refers_to``, when it has one, is
the survivor's text; its text opens with the survivor's text; and every word
after is a pointing or scope word, or a word of the two rules' own document
kinds and set types). And a job stop the firm's drafting file
(``rules_without_code``) makes for the retired rule, or an id it replaces, must
stay with the survivor on at least the same set types. A drafting file that
cannot be read refuses the run.

THE FIRM'S LATEST WORD (review r28, item 5). Jobs rank rules by when each was
said (``at``). When the retired copy is the newer one, the survivor takes its
date and its place in the list, the way the jobs' ``firm_wording.fold`` ranks
two rows of the same words, so a rule stated between the two copies never
outranks what the firm said last. A date that cannot be read refuses the run.

NOTHING CHANGED, NOTHING WRITTEN. A retire whose rule is already gone (a retry)
writes no new spec, so the vault's recovery copy keeps the spec from before the
retire.

WHAT IS NOT TOUCHED. Every other rule, byte for byte, and the surviving rule's
words and reach (only its date and place, as above).
A job already running froze its rules when it started (``firm_wording.freeze``
in the jobs bundle writes them into the job's own data), so a retire changes
the next job's rules and never a running one's. Ids only in what this returns.
"""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any

from shared import seat_layout
from shared.wording_rules import fold_text

#: The broker's spool scope for a retire run (``workspace_broker/rule_retire_verbs.py``).
SCOPE = "firm_retire"
#: The fields of ``retire`` on the submission.
FIELDS = ("id", "duplicate_of", "retired_by", "at")
#: Words that point at or scope an earlier sentence and give no instruction.
#: The broker's ``rule_retire_match.POINTER_WORDS``; a parity test keeps them one list.
POINTER_WORDS = frozenset(
    "a above all also always an and any applied applies apply applying are as be both case cases discovery "
    "document documents draft drafts each every forward from go goes going here include included includes "
    "including is it its kind kinds matter matters now of on one ones or other our please response responses "
    "rule rules same send sent serve served serving set sets shall should so that the these this those to too "
    "type types us we well will".split()
)
_WORDS = re.compile(r"[a-z]+")
#: The firm's drafting file (root:jobs 0640; the intake runs as root).
DRAFTING_FIRM_NAME = "drafting-firm.yaml"


def same_or_pointer(retired: dict[str, Any], survivor: dict[str, Any]) -> bool:
    """The retired rule says what the survivor says, or only points back at it."""
    gone, kept = fold_text(retired.get("text")), fold_text(survivor.get("text"))
    if not gone or not kept or gone == kept:
        return bool(gone) and gone == kept
    refers_to = retired.get("refers_to")
    if refers_to and fold_text(refers_to) != kept:
        return False
    if not gone.startswith(kept + " "):
        return False
    named = [
        v for r in (retired, survivor) for k in ("doc_kinds", "set_types") for v in (r.get(k) or ())
    ]
    allowed = POINTER_WORDS | {w for v in named for w in str(v).split("_")}
    rest = set(_WORDS.findall(gone[len(kept) + 1 :]))
    return bool(rest) and rest <= allowed


def listed_uncoded(directory: str | None = None) -> list[Any]:
    """The drafting file's ``rules_without_code``; empty when the seat has no
    drafting file. Raises ``ValueError`` when it cannot be read."""
    import yaml

    base = directory or seat_layout.DRAFTING_INPUTS
    path = os.path.join(base, DRAFTING_FIRM_NAME)
    if not os.path.exists(path):
        return []
    try:
        with open(path, encoding="utf-8") as fh:
            data = yaml.safe_load(fh)
    except (OSError, yaml.YAMLError) as exc:
        raise ValueError(f"the firm's drafting file cannot be read ({type(exc).__name__})") from exc
    listed = data.get("rules_without_code") if isinstance(data, dict) else None
    if listed is not None and not isinstance(listed, list):
        raise ValueError("the firm's drafting file has a rules_without_code that is not a list")
    return listed or []


def _lost_stops(listed: list[Any], retired: dict[str, Any], survivor: dict[str, Any]) -> list[str]:
    entries = [e for e in listed if isinstance(e, dict)]

    def stops(rule: dict[str, Any]) -> set[str]:
        ids = {str(rule.get("id") or ""), *map(str, rule.get("replaces") or ())}
        return {
            str(t)
            for e in entries
            if str(e.get("rule_id")) in ids
            for t in e.get("set_types") or ()
        }

    return sorted(stops(retired) - stops(survivor))


def _when(at: Any) -> datetime | None:
    try:
        got = datetime.fromisoformat(str(at or "").strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    return got if got.tzinfo else got.replace(tzinfo=timezone.utc)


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
    adjustments: list[Any], rule_id: str, survivor_id: str, listed: list[Any] | None = None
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
    if not refused and not same_or_pointer(gone, survivor):
        refused = [
            f"rule {rule_id} neither says what rule {survivor_id} says nor only points back at it"
        ]
    lost = _lost_stops(listed or [], gone, survivor)
    if not refused and lost:
        refused = [
            f"the firm's drafting file stops jobs for rule {rule_id} on {lost} and not for rule {survivor_id}"
        ]
    said, kept_said = _when(gone.get("at")), _when(survivor.get("at"))
    if not refused and (said is None or kept_said is None):
        refused = [f"when rule {rule_id} or rule {survivor_id} was stated cannot be read"]
    if refused:
        return None, refused
    if said is not None and kept_said is not None and said > kept_said:
        # The retired copy is the firm's latest word: the survivor stands there.
        restated = {**survivor, "at": gone["at"]}
        out = [restated if a is gone else a for a in adjustments if a is not survivor]
        return out, [f"rule {survivor_id} now carries rule {rule_id}'s date, the later one"]
    return [a for a in adjustments if a is not gone], []


def _already_gone(intake: Any, plan: dict[str, Any]) -> bool:
    """The vault's property holds the survivor and not the retired rule.
    Unreadable reads as not known (False): the write path then decides."""
    from establish_intake.intake import spec_object_key

    try:
        raw = intake._get_object(spec_object_key(intake.slug))
        entry = json.loads(raw or b"{}")["classes"][plan["output_class"]][plan["property"]]
        ids = {a.get("id") for a in entry.get("adjustments") or () if isinstance(a, dict)}
    except Exception:  # noqa: BLE001 - not known; the write path reads it again and decides
        return False
    return plan["duplicate_of"] in ids and plan["id"] not in ids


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
    from establish_intake.intake import (
        _ADJUSTMENT_ID,
        _SAFE_SEGMENT,
        STATUS_INSTALLED,
        STATUS_REJECTED,
    )

    plan, problems = check(sub, _ADJUSTMENT_ID, _SAFE_SEGMENT)
    if plan is None:
        return intake._result(run_id, "install", STATUS_REJECTED, reasons=problems)
    try:
        listed = listed_uncoded()
    except ValueError as exc:
        return intake._result(run_id, "install", STATUS_REJECTED, reasons=[str(exc)])
    extra = {"scope": SCOPE, "retired_id": plan["id"], "duplicate_of": plan["duplicate_of"]}
    if _already_gone(intake, plan):
        note = f"rule {plan['id']} is already gone from this property; nothing changed"
        return intake._result(run_id, "install", STATUS_INSTALLED, warnings=[note], extra=extra)

    def _merge(current: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        entry = dict(current)
        existing = entry.get("adjustments")
        kept, notes = drop(
            list(existing) if isinstance(existing, list) else [],
            plan["id"],
            plan["duplicate_of"],
            listed,
        )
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
        extra=extra,
    )


__all__ = [
    "FIELDS",
    "POINTER_WORDS",
    "SCOPE",
    "check",
    "drop",
    "install",
    "listed_uncoded",
    "same_or_pointer",
]
