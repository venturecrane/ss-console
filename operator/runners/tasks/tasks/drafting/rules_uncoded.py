"""The firm rules no code applies yet, and the sets each rides on.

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
PDFs and their index, ``response_scope.exhibits.build: true``, ``exhibits.py``).

A rule's own ``doc_kinds`` say only which document kind it covers (every
served set of a response task is one kind, ``discovery_response``), so the set
types are named here, never derived.

This module checks the list when the firm's settings load.
"""

from __future__ import annotations

import re
from typing import Any

from .set_types import SET_TYPES

KEY = "rules_without_code"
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
