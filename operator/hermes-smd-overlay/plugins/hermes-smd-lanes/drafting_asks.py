"""What a firm's email asks for, per listed drafting class: the one home of the ask-to-class table.

The model reads it in ``drafting_job_submit``'s ``document_class`` description, the one surface every seat with the
drafting lane puts in front of it. Until 2026-12-23 the same table was typed on the routing page (its class row and
bullet) and in document-drafter's own page, and a seat that hands requests to its workspace reads neither before it
submits. The classes are the lane's own list (``drafting.DOCUMENT_CLASSES``); :func:`described` refuses a list this
table does not cover, so a class added there without its ask fails at import.
"""

from __future__ import annotations

ASKS: dict[str, str] = {
    "mediation_brief": "a mediation brief or mediation statement",
    "discovery_set": (
        "propounded discovery (special or form interrogatories, requests for admission, requests for production, a "
        "set to serve), or the attorney's OWN sets of discovery attached to the email as Word documents, to be put in "
        "the case caption or on pleading paper"
    ),
    "discovery_response": (
        "our responses to discovery served on our client: objections and answers to interrogatories, RFAs or RFPs"
    ),
    "memo": (
        "a drafted memo DOCUMENT, a case or legal memo to the file or the attorney; never a note or memo entry in the "
        "practice-management record"
    ),
    "depo_outline": "a deposition outline, depo outline, or questions for a deposition",
    "pleadings_chart": "a pleadings and parties chart: one matter's pleadings with its parties and their counsel",
    "osc_response": "a response to an Order to Show Cause (an OSC response) on one matter",
}


def described(classes: tuple[str, ...]) -> str:
    """The ``document_class`` description for ``classes``, each with what the email asks for."""
    if set(classes) != set(ASKS):
        raise ValueError(f"drafting asks and classes differ: {sorted(set(classes) ^ set(ASKS))}")
    table = "; ".join(f"{klass}: {ASKS[klass]}" for klass in classes)
    return (
        f"Which document was asked for, by what the email asks, in the firm's own words: {table}. One job per "
        "document: an email asking for two is two calls."
    )


__all__ = ["ASKS", "described"]
