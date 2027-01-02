"""What the client's rule and library stores take, for the root programs that write them and the Broker that asks first.

Each limit is here once. Standard library only: every environment of the seat reads it.
"""

from __future__ import annotations

import re

#: How many standing adjustments one property may carry. Past this the firm has a spec, not a list of afterthoughts:
#: one more refuses the whole spec document, so the Broker counts before it records.
MAX_ADJUSTMENTS = 50

#: The kinds an example may be accepted for: every slot of the document-kind registry
#: (``contracts/document-kinds.yaml``, pinned by ``tests/document-kinds-registry.test.ts``), a kind with variants one
#: slot per variant. ``tasks/library_setup/stock.py`` holds the runner's own list, pinned to the same registry.
EXAMPLE_KINDS = (
    "discovery_set",
    "discovery_response",
    # a demand's example is its variant's own (``tasks/demand/library_pick.pick_example``)
    "demand_letter.pre_suit",
    "demand_letter.litigation",
    "mediation_brief",
    "memo",
    "depo_outline",
    "letter",
    "settlement_statement",
    "separate_statement",
    "motion_package",
    "minors_compromise",
    "trial_binder",
    "production_list",
    "medical_chronology",
    "pleadings_chart",
    "osc_response",
    "complaint",
    "cross_complaint",
    "answer",
)

#: The set types an example of each discovery kind may name: the sets the drafting task writes and, for a response, the
#: sets it answers. Pinned to both by ``runners/tasks/tests/test_drafting_library_examples.py``.
EXAMPLE_SET_TYPES: dict[str, tuple[str, ...]] = {
    "discovery_set": (
        "special_interrogatories",
        "requests_for_admission",
        "requests_for_production",
    ),
    "discovery_response": (
        "special_interrogatories",
        "requests_for_production",
        "form_interrogatories",
        "requests_for_admission",
    ),
}

#: The key of a kind the registry does not name. The firm's own papers decide which kinds exist, so any such key is a
#: slot an example may go in: one path segment, and never a registry kind's own name.
OPEN_EXAMPLE_KIND = r"[a-z][a-z0-9_]{1,47}"


def example_refusal(kind: str, set_type: str | None) -> tuple[str, str] | None:
    """(code, reason) when no example of this kind and set type is taken, else None."""
    bases = {k.split(".", 1)[0] for k in EXAMPLE_KINDS}
    if kind not in EXAMPLE_KINDS and (kind in bases or not re.fullmatch(OPEN_EXAMPLE_KIND, kind or "")):
        return "kind_has_no_examples", f"no document of kind {kind!r} is drafted from an example"
    allowed = EXAMPLE_SET_TYPES.get(kind, ())
    if allowed and set_type is None:
        return "set_type_required", f"a {kind} example must say which kind of set it is"
    if set_type is not None and set_type not in allowed:
        return "set_type_not_for_kind", f"set type {set_type!r} is not one a {kind} example may name"
    return None
