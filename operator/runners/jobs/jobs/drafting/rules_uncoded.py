"""The stop before spend for a set carrying a firm rule no code applies yet.

WHY (plan 2026-12-01, "The design" C). A firm can record a rule nothing in
the lane can apply (the first: an index of exhibits with every production
response). A job that drafts a set it rides on would deliver that set without
the rule. Until rule intake stores each rule's class, the firm file names such
rules, and the set types each rides on, in one optional top-level list::

    rules_without_code:
      - {rule_id: <the recorded rule's id>, set_types: [requests_for_production, ...], met_by: index}

A rule's own ``doc_kinds`` say only which document kind it covers (every
served set of a response job is one kind, ``discovery_response``), so the set
types are named here, never derived.

Before anything is paid (``served_plan._plan_before_spend``, beside the served
and form stops), a response job whose planned set is of a listed type, when
the listed rule is frozen for this job (``wording-rules.json``), ends: failed,
``rule_uncoded``, the WHOLE job (no per-set ending, so no new sentence reaches
the firm), SMD alerted and finishing it by hand, the firm told nothing new. A
listed rule this job did not freeze stops nothing; a firm with no list, nothing.
The reason names rule ids and set types only, never rule text.

A recorded rule may name the set types it covers (its own ``set_types``, read
by ``firm_wording.covers``). A listed rule then stops only the set types the
frozen rule itself covers, and a job that froze such a rule while a planned
set is of no type code knows stops the same way, so the rule is never left off
that set in silence.

A CHANGE to filed sets (``revise/set_run.py``) stops the same way, with one
exception: an entry marked ``met_by: index`` (the exhibits rule; the only
value) is met, on a production document in scope whose filed set already
carries its index of exhibits as a paired file of its own
(``book_run.pair_indexes``), by what was filed, so that document's change is
not stopped by it (2026-12-02: two changes to a production set stopped
although the change had nothing to do with exhibits). Its change must keep the
index true: one that cites an exhibit its paired index does not list ends
``rule_uncoded`` before anything is filed. An entry without ``met_by`` stops
every change it rides on, paired index or not, so a rule an index cannot meet
is never excused by one. A first draft always stops.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from .outcome import DraftingFailed
from .set_types import SET_TYPES

KEY = "rules_without_code"
REASON = "rule_uncoded"
ENTRY_KEYS = ("rule_id", "set_types", "met_by")
#: What already filed can meet a listed rule on a change (``revise/index_cites.uncoded``).
MET_BY = ("index",)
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
        if not isinstance(st, list) or not st or any(t not in SET_TYPES for t in st):
            out.append(f"{where}.set_types: expected a non-empty list of {list(SET_TYPES)}")
        if "met_by" in e and e["met_by"] not in MET_BY:
            out.append(f"{where}.met_by: expected one of {list(MET_BY)}")
    return out


def carried(
    listed: Any, frozen: dict[str, list[dict[str, Any]]], set_types: list[str], kind: Any = None
) -> list[tuple[str, str]]:
    """(rule id, set type) for each listed rule frozen for this job on a set type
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
    """Each id the job's frozen rules answer to -> the rules answering to it.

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


def _unknown_set(run: Any) -> None:
    """A job that froze a rule scoped to set types, with a planned set whose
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


def hits(run: Any, met_by: str | None = None, *, unmet: bool = False) -> list[tuple[str, str]]:
    """(rule id, set type) for each listed rule frozen for this job that a
    planned set carries; empty for a firm with no list. ``met_by`` counts only
    the entries marked so; ``unmet`` only the entries carrying no ``met_by``."""
    listed = (getattr(getattr(run, "firm", None), "data", None) or {}).get(KEY)
    if listed and (met_by or unmet):
        listed = [e for e in listed if (e.get("met_by") == met_by if met_by else "met_by" not in e)]
    if not listed:
        return []
    from .. import firm_wording

    types = [str(getattr(u, "variant", "") or "") for u in run.units()]
    kind = (firm_wording.record(run.data) or {}).get("kind")
    return carried(listed, _frozen_by_id(run.data), types, kind)


def named(found: list[tuple[str, str]]) -> str:
    return ", ".join(f"{rid} on {t}" for rid, t in found)


def before_spend(run: Any, *, unmet: bool = False) -> None:
    """Raise ``rule_uncoded`` when a planned set carries a listed rule frozen for
    this job (``unmet``: only an entry no filed paper can meet), or a set-scoped
    rule is frozen and a planned set has no known type."""
    _unknown_set(run)
    found = hits(run, unmet=unmet)
    if found:
        raise DraftingFailed(f"{REASON}: the firm's rule(s) {named(found)} have no code yet; stopped before drafting")
