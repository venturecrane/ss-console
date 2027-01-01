"""The stop before spend for a set carrying a firm rule no code applies yet.

WHY (plan 2026-12-01, "The design" C). A firm can record a rule nothing in
the kind of work can apply (the first: an index of exhibits with every production
response). A task that drafts a set it rides on would deliver that set without
the rule. Until rule intake stores each rule's class, the firm file names such
rules, and the set types each rides on, in one optional top-level list::

    rules_without_code:
      - {rule_id: <the recorded rule's id>, set_types: [requests_for_production, ...]}
      - {rule_id: <id>, set_types: [requests_for_production], coded_by: exhibits_build}

``coded_by`` names the code that now applies the rule: the entry stops nothing
while that code is switched on for the firm (``exhibits_build``: the exhibit
PDFs and their index, ``response_scope.exhibits.build: true``, ``exhibits.py``),
and stops the task again if the switch is turned off.

A rule's own ``doc_kinds`` say only which document kind it covers (every
served set of a response task is one kind, ``discovery_response``), so the set
types are named here, never derived.

Before anything is paid (``served_plan._plan_before_spend``, beside the served
and form stops), a response task whose planned set is of a listed type, when
the listed rule is frozen for this task (``wording-rules.json``), ends: failed,
``rule_uncoded``, the WHOLE task (no per-set ending, so no new sentence reaches
the firm), SMD alerted and finishing it by hand, the firm told nothing new. A
listed rule this task did not freeze stops nothing; a firm with no list, nothing.
The reason names rule ids and set types only, never rule text.

A recorded rule may name the set types it covers (its own ``set_types``, read
by ``firm_wording.covers``). A listed rule then stops only the set types the
frozen rule itself covers, and a task that froze such a rule while a planned
set is of no type code knows stops the same way, so the rule is never left off
that set in silence.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .outcome import DraftingFailed
from .set_types import SET_TYPES

KEY = "rules_without_code"
REASON = "rule_uncoded"
ENTRY_KEYS = ("rule_id", "set_types", "coded_by")
#: The code an entry may name as now applying its rule (``_coded`` says when it is on).
CODED_BY = ("exhibits_build",)
#: The set types each such code applies its rule to (review 2026-12-02).
CODED_SETS = {"exhibits_build": ("requests_for_production",)}
#: A recorded rule's id: one token, no spaces (the store keys rules by it).
RULE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.:-]{0,79}")


def validate(body: Any) -> list[str]:
    """The list's problems as ``rules_without_code[i].key: message``; empty means valid."""
    if not isinstance(body, list):
        return [f"{KEY}: expected a list of {{{', '.join(ENTRY_KEYS)}}}"]
    out: list[str] = []
    for i, e in enumerate(body):
        where = f"{KEY}[{i}]"
        if not isinstance(e, dict):
            out.append(f"{where}: expected a map {{{', '.join(ENTRY_KEYS)}}}")
            continue
        out += [f"{where}.{k}: unknown key (closed key set)" for k in e if k not in ENTRY_KEYS]
        rid = e.get("rule_id")
        if not isinstance(rid, str) or not RULE_ID.fullmatch(rid):
            out.append(f"{where}.rule_id: expected a recorded rule id")
        st = e.get("set_types")
        if "coded_by" in e and e["coded_by"] not in CODED_BY:
            out.append(f"{where}.coded_by: expected one of {list(CODED_BY)}")
        elif "coded_by" in e and st != list(CODED_SETS[e["coded_by"]]):
            # Another set listed would lift the stop for a set the code does not apply the rule to.
            covers = list(CODED_SETS[e["coded_by"]])
            out.append(f"{where}.set_types: coded_by {e['coded_by']} covers exactly {covers}")
        if not isinstance(st, list) or not st or any(t not in SET_TYPES for t in st):
            out.append(f"{where}.set_types: expected a non-empty list of {list(SET_TYPES)}")
    return out


def carried(
    listed: Any, frozen: dict[str, list[dict[str, Any]]], set_types: list[str], kind: Any = None
) -> list[tuple[str, str]]:
    """(rule id, set type) for each listed rule frozen for this task on a set type
    it drafts AND the frozen rule itself covers (its own ``set_types``,
    ``firm_wording.covers``): a hand-listed id whose rule was replaced by a
    narrower one stops only the sets the narrower rule covers."""
    from .. import firm_wording

    out: list[tuple[str, str]] = []
    for e in listed or []:
        rules = frozen.get(str(e.get("rule_id"))) or []
        for t in e.get("set_types") or []:
            if t in set_types and any(firm_wording.covers(r, kind, t) for r in rules) and (e["rule_id"], t) not in out:
                out.append((e["rule_id"], t))
    return out


def _frozen_by_id(data: Path) -> dict[str, list[dict[str, Any]]]:
    """Each id the task's frozen rules answer to -> the rules answering to it.

    A rule the store held twice is folded to its oldest id, the others kept as
    ``aliases`` (``firm_wording.fold``), and a rule that replaced another keeps
    the replaced id as an alias: a listed id matches any of them."""
    from .. import firm_wording

    out: dict[str, list[dict[str, Any]]] = {}
    for r in firm_wording.frozen(data):
        if isinstance(r, dict):
            for rid in {str(r.get("rule_id")), *(str(a) for a in r.get("aliases") or [])}:
                out.setdefault(rid, []).append(r)
    return out


def _coded(firm_data: dict[str, Any], entry: Any) -> bool:
    """The entry's code is on, and the entry lists only the sets that code covers."""
    from . import exhibit_stage

    if not isinstance(entry, dict) or entry.get("coded_by") != "exhibits_build":
        return False
    return entry.get("set_types") == list(CODED_SETS["exhibits_build"]) and exhibit_stage.on(firm_data)


def _unknown_set(run: Any) -> None:
    """A task that froze a rule scoped to set types, with a planned set whose
    type code does not know, stops: the rule would otherwise be silently left
    off that set. The same ending as an uncoded rule, so the firm reads nothing new."""
    from .. import firm_wording

    ids = firm_wording.scoped_ids(run.data)
    if not ids:
        return
    unknown = [u for u in run.units() if getattr(u, "variant", None) not in SET_TYPES]
    if unknown:
        raise DraftingFailed(
            f"{REASON}: the firm's rule(s) {', '.join(ids)} cover only some kinds of set, and "
            f"{len(unknown)} planned set(s) are of no kind code knows; stopped before drafting"
        )


def before_spend(run: Any) -> None:
    """Raise ``rule_uncoded`` when a planned set carries a listed rule frozen for
    this task and the code its entry names (``coded_by``) is not on, or a
    set-scoped rule is frozen and a planned set has no known type."""
    _unknown_set(run)
    firm_data = getattr(getattr(run, "firm", None), "data", None) or {}
    listed = [e for e in firm_data.get(KEY) or [] if not _coded(firm_data, e)]
    if not listed:
        return
    from .. import firm_wording

    types = [str(getattr(u, "variant", "") or "") for u in run.units()]
    kind = (firm_wording.record(run.data) or {}).get("kind")
    hits = carried(listed, _frozen_by_id(run.data), types, kind)
    if hits:
        named = ", ".join(f"{rid} on {t}" for rid, t in hits)
        raise DraftingFailed(f"{REASON}: the firm's rule(s) {named} have no code yet; stopped before drafting")
