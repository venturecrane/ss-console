"""A drafting ask naming none of the listed documents (2026-12-23).

On a seat whose ``handover_reasons`` holds ``request``, a Named Administrator's drafting ask that names none of the
seven documents (the model left the class out, or named another document) goes to the firm's workspace as a
hand-over row with class "", like any other request; every safeguard of the submit still runs first
(``drafting_verbs.DraftingVerbs._submit``). On a seat that does not, it gets the refusal it always got.
"""

from __future__ import annotations

from typing import Any

from . import handover, job_intake
from .drafting_ledger import DOCUMENT_CLASSES

#: A drafting ask naming none of the listed documents on a seat that hands requests over, whose hand-over row
#: could not be opened: SMD's (no seat job runs without a class).
UNHANDED = "class_unlisted_unhanded"
#: The same ask on a seat that does not hand requests over: the model's call to correct, every time, never owed.
UNLISTED = "class_unlisted"
UNLISTED_REFUSAL = {
    "ok": True,
    "accepted": False,
    "code": UNLISTED,
    "correct_call": True,
    "reason": f"document_class must be one of {list(DOCUMENT_CLASSES)}",
}


def unlisted(raw: Any) -> tuple[Any, dict[str, Any] | None]:
    """A drafting ask naming none of the listed documents (the model left the class out, or named another
    document) is carried with no class (""), never a stand-in a library kind could be read as. On a seat that
    does not hand requests over it gets today's refusal instead: the model's to correct, never owed."""
    if not (isinstance(raw, dict) and "document_class" in raw and raw["document_class"] not in DOCUMENT_CLASSES):
        return raw, None
    if not job_intake.handing() and handover.REQUEST not in handover.switched_on():
        return raw, dict(UNLISTED_REFUSAL)
    return {**raw, "document_class": ""}, None


def unhanded(klass: str) -> bool:
    """Every safeguard passed for a class-less ask that is not being handed over (a seat that hands requests
    over whose row could not be opened, so job_intake runs the lane again; or a submit not the gateway's): no
    seat job runs without a class, so SMD owes it."""
    return klass == "" and not job_intake.handing()
