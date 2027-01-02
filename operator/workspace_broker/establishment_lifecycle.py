"""What the four proposal lifecycles share: the store they act on, and the claim.

Split out of ``establishment_store.py`` (2026-09-11, code review 2026-09-10,
Architecture 3). :class:`~workspace_broker.establishment_store.EstablishmentStore`
is the broker's stateful half; it owns the spool directories, the audit ledger
and the proposals table, and it used to carry every lifecycle verb as a method.
The verbs now live one lifecycle per module, each a small collaborator that
holds the store and reads its state through it, so a test that swaps
``store.pending`` or its ledger reaches every lifecycle at once:

* :mod:`.establishment_rules`   propose / lapse_notified / pending_rules
* :mod:`.establishment_notify`  notify_claim / notify_release
* :mod:`.establishment_ops`     ops_propose / ops_resolve / ops_ask_sent / ops_close_by_smd
* :mod:`.establishment_acts`    act_propose / act_claim / act_commit / act_decline

:meth:`ProposalLifecycle.claim_proposal` is here because it is the commit-side
half of every lifecycle: a stated rule's commit and the act commit both load a
pending row by name, and there is exactly one wording of each refusal.
"""

from __future__ import annotations

import time
from typing import TYPE_CHECKING, Any

from .establishment_constants import (
    OPS_REQUEST_KIND,
)
from .establishment_validation import (
    EstablishmentValidationError,
    _require_proposal_id,
)
from core.knowledge_base.pending_rule_store import PendingRuleStore

if TYPE_CHECKING:
    from .establishment_store import EstablishmentStore


#: What a taken act is told by, for each ``act_state``. A consumed act with none was recorded after it ran.
ACT_DONE = "done"
_ACT_TAKEN = {
    "running": "is already being done",
    ACT_DONE: "was already committed; it has been done",
    "unknown": "was started and it is not known whether it went through; it will not be run again",
}


def ended(sentence: str, state: str) -> EstablishmentValidationError:
    """The refusal of a proposal no longer open. ``state`` goes to the caller beside the sentence
    (``request_errors``), so nothing branches on the wording."""
    refusal = EstablishmentValidationError(sentence)
    refusal.state = state  # type: ignore[attr-defined]
    return refusal


class ProposalLifecycle:
    """One lifecycle of the pending-proposals table, acting on the store's state.

    The collaborator holds the store rather than copies of its fields: ``pending``
    may be None on a broker with no rule store, and tests replace it on the
    store to prove the refusal, so every read goes through the store.
    """

    def __init__(self, store: "EstablishmentStore") -> None:
        self._store = store

    @property
    def pending(self) -> PendingRuleStore | None:
        return self._store.pending

    @property
    def ledger(self) -> Any:
        return self._store._ledger

    def _require_pending(self) -> PendingRuleStore:
        return self._store._require_pending()

    def claim_proposal(self, request: dict[str, Any], scope: str) -> dict[str, Any]:
        """Load the pending row a submit names, and refuse it by NAME if it
        cannot be committed.

        Four refusals, deliberately distinguishable: never existed, expired,
        already committed, and proposed as something else. Collapsing them into
        one message would leave a person who said yes on Monday unable to tell
        "it is done" from "it is gone".
        """
        pending = self._require_pending()
        proposal_id = _require_proposal_id(request.get("proposal_id"))
        # The noun follows the SCOPE BEING CLAIMED, not the row: a person who
        # said yes to an act should not be told their rule expired, and the
        # refusals below are read by that person through the reply.
        noun = "act" if scope == "act" else "rule"
        restate = "ask again" if scope == "act" else "state it again"
        unknown_tail = "ask again" if scope == "act" else "state the rule again"
        row = pending.get(proposal_id)
        if row is None:
            raise EstablishmentValidationError(f"no {noun} was proposed under {proposal_id}; {unknown_tail}")
        # ss-console#2546 (the operations half). Named FIRST, and by kind rather
        # than by the scope mismatch that would catch it two checks later,
        # because the two refusals read completely differently to the person who
        # gets them: "that was proposed as 'ops', not 'firm_adjust'" sounds like
        # a bug, and this says the true thing -- nobody at the firm confirms a
        # change to how the seat runs, so there is nothing here for a yes to do.
        if row["kind"] == OPS_REQUEST_KIND:
            raise EstablishmentValidationError(
                f"{proposal_id} is an operations request, not a {noun}; SMD makes "
                "those changes and answers them, so there is nothing to confirm"
            )
        if row["consumed_at"] is not None and scope == "act":
            state = row["act_state"] or ACT_DONE
            raise ended(f"act {proposal_id} {_ACT_TAKEN[state]}", state)
        if row["consumed_at"] is not None:
            raise ended(f"{noun} {proposal_id} was already committed; it is in effect", ACT_DONE)
        # Two more distinguishable ends: a declined row must never commit later.
        if row["declined_at"] is not None:
            raise ended(f"{noun} {proposal_id} was declined; it is not in effect", "declined")
        if row["lapsed_at"] is not None or row["expires_at"] < time.time():
            raise ended(f"{noun} {proposal_id} expired; {restate}", "lapsed")
        if row["scope"] != scope:
            raise EstablishmentValidationError(
                f"{noun} {proposal_id} was proposed as {row['scope']!r}, "
                f"not {scope!r}; refusing to change what it applies to"
            )
        return row
