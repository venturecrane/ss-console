"""A stored rule's kinds as another release may have written them (2026-12-23).

The applier reads every rule already in the vault's output-classes document on each install, and refuses the
whole document on a fault it does not accept (``applier._parse_adjustments``), keeping the seat's last good
install. A release can store a rule for a kind an older one does not know, so a rollback below it used to refuse
every rule install on the seat. Now a well-formed kind this release does not know (``wording_rules_store.KIND_SLUG``)
is not a fault: the rule is kept with its kinds exactly as stored and applies to no document this release makes
(``wording_rules.reach_fields`` ``stored``). A kind shaped like no kind is still a fault and still refuses the
whole document: no release's intake can write one, so it means the document is damaged.

* :func:`said`: the rules the chat's file says, without one this release knows none of the kinds of;
* :func:`report`: the ids of rules kept with a kind this release does not know, logged, and their count, which
  ``__main__`` prints as :data:`UNKNOWN_KIND_CODE` (:func:`coded_line`).
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from typing import Any

from shared import wording_rules

logger = logging.getLogger(__name__)

#: The coded line ``__main__`` prints after an install that kept such rules: a code and a number only.
UNKNOWN_KIND_CODE = "spec_applier_unknown_kind_rules"


def said(adjustments: Iterable[dict]) -> list[dict]:
    """The rules the chat's file says: not one whose kinds this release knows none of, since it applies to
    nothing this release makes; it stays in the vault and in ``wording.json`` as stored."""
    return [adj for adj in adjustments if not wording_rules.for_no_known_kind(adj)]


def report(specs: Iterable[Any]) -> dict[str, int]:
    """``{"unknown_kind_rules": n}``: the rules kept with a kind this release does not know, each logged by id."""
    unknown = sorted(
        adj["id"]
        for spec in specs
        for adj in spec.adjustments
        if [
            k
            for k in wording_rules.unknown_kinds(adj.get("doc_kinds"))
            if k != wording_rules.UNRESOLVED_KIND
        ]
    )
    if unknown:
        logger.warning(
            "spec_applier: %d rule(s) name a kind this release does not know, kept as stored: %s",
            len(unknown),
            ", ".join(unknown),
        )
    return {"unknown_kind_rules": len(unknown)}


def coded_line(metadata: Any) -> str | None:
    """``spec_applier_unknown_kind_rules count=<n>`` after an install that kept such rules, else ``None``."""
    count = metadata.get("unknown_kind_rules") if isinstance(metadata, dict) else None
    if not isinstance(count, int) or isinstance(count, bool) or count <= 0:
        return None
    return f"{UNKNOWN_KIND_CODE} count={count}"


__all__ = ["UNKNOWN_KIND_CODE", "coded_line", "report", "said"]
