"""What a firm's email asks for, per listed drafting class: the one home of the ask-to-class table.

The model reads it in ``drafting_task_submit``'s ``document_class`` description, the one surface every seat with the
drafting kind puts in front of it. Until 2026-12-23 the same table was typed on the routing page (its class row and
bullet) and in document-drafter's own page, and a seat that hands requests to its workspace reads neither before it
submits. The classes are the kind's own list (``drafting.DOCUMENT_CLASSES``); :func:`described` refuses a list this
table does not cover, so a class added there without its ask fails at import.
"""

from __future__ import annotations

#: Each class's asks, phrase by phrase, as the firm says them (each phrase one way an email names the document).
ASKS: dict[str, tuple[str, ...]] = {
    "mediation_brief": ("a mediation brief", "a mediation statement"),
    "discovery_set": (
        "propounded discovery: special interrogatories, form interrogatories, requests for admission (RFAs), "
        "requests for production (RFPs), a set to serve",
        "the attorney's OWN sets of discovery, attached to the email as Word documents, to be put in the case "
        "caption or on pleading paper",
    ),
    "discovery_response": (
        "our responses to their discovery: objections and answers to interrogatories, RFAs or RFPs served on our "
        "client",
        "our answers and objections to a set served on our client",
        "discovery responses",
    ),
    "memo": (
        "a memo: a paper on the case, its law or the work done on it (work already delivered included) that they "
        "want to have; not a short note of something that happened or a fact they give you to record",
    ),
    "depo_outline": ("a deposition outline", "depo outline", "questions for a deposition"),
    "pleadings_chart": (
        "a pleadings chart",
        "a pleadings and parties chart: one matter's pleadings with its parties and their counsel",
    ),
    "osc_response": ("a response to an Order to Show Cause (an OSC response) on one matter",),
}


def described(classes: tuple[str, ...]) -> str:
    """The ``document_class`` description for ``classes``, one line per class with each phrase that asks for it.
    Refuses a class list this table does not cover, and a class with no ask or an empty one."""
    if set(classes) != set(ASKS):
        raise ValueError(f"drafting asks and classes differ: {sorted(set(classes) ^ set(ASKS))}")
    empty = sorted(
        k for k in classes if not ASKS[k] or not all(phrase.strip() for phrase in ASKS[k])
    )
    if empty:
        raise ValueError(f"drafting classes with no ask or an empty one: {empty}")
    table = "".join(f"\n- {klass}: {' | '.join(ASKS[klass])}" for klass in classes)
    return (
        f"Which document was asked for, by what the email asks, in the firm's own words:{table}\nOne task per "
        "document: an email asking for two is two calls."
    )


__all__ = ["ASKS", "described"]
