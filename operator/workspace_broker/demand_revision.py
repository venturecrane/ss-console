"""A CHANGE TO A FILED DEMAND LETTER IS A REVISION (2026-12-04), decided from
the job store and the mailbox's threads by code, never by the model.

WHY. A Named Administrator who wrote back "change the demand letter" had two
endings, both wrong: the demand tool queued a whole new demand (the matter
pulled and read again, the letter drafted from nothing, the cycle's allowance
spent), or the change went to SMD by hand. The delivered letter is a Word file
on the matter by id; a change of its wording is made IN that file and filed as
its new version, the way a filed brief is revised (``jobs.drafting.revise``),
under the revise cap, with no allowance spent.

Two halves, one decision:

* ``revision_of`` (``demand_dispatch``, before the demand verbs see the
  email): the delivered demand letter this email changes, or None. A reply in
  the thread of a delivered demand (or of a delivered revision of one) is a
  change, unless it asks for a new demand ("also a demand to the second
  carrier", "a new gap audit"). An email in a new thread is a change when it
  says so (``drafting_route._asks_change``) and every delivered letter on the
  matter is one request's. The broker then queues the drafting lane's revision
  (``document_class: demand_letter``) in place of a demand job.
* ``route`` (the drafting submit's routing step, ``drafting_route.route``):
  the same decision again inside the drafting submit, producing the runner's
  revise block: the filed letter as ``draft`` and its attorney notes, by file
  id, size and sha256 from the delivery's own read-back. A demand letter is
  never drafted afresh by the drafting lane: with no letter to revise, the
  submit is refused (SMD's, ``demand_letter_unplaced``).
"""

from __future__ import annotations

import re
from typing import Any, Callable

from .drafting_route import _CHANGE_ASK, DEMAND_UNPLACED as UNPLACED, RouteRefused as Refused, sole_delivery
from .drafting_threads import ThreadUnknown

DEMAND_LETTER = "demand_letter"
#: The roles of a demand delivery the revision takes, as the runner names them.
_ROLES = {"demand": "draft", "attorney_notes": "attorney_notes"}
#: New demand work asked in the thread: a second letter, a new gap audit.
_NEW_WORK = re.compile(
    r"(?i)\b(?:also|additional|new|another|second|separate)\b(?:\W+\w+){0,4}?\W+"
    r"(?:demands?|gap\s+audits?|missing[-\s]records?\s+lists?)\b"
)


def letters(db: Any, matter_id: str) -> list[dict[str, Any]]:
    """Every delivered demand letter on the matter, newest first: the demand
    lane's deliveries and the drafting lane's delivered revisions of them."""
    rows = list(db.delivered_demands_on_matter(matter_id)) + list(db.delivered_on_matter(matter_id, DEMAND_LETTER))
    return sorted(rows, key=lambda r: str(r.get("created_at") or ""), reverse=True)


def _prior(
    delivered: list[dict[str, Any]], thread_of: Callable[[str], str], ref: str, text: str
) -> dict[str, Any] | None:
    """The letter this email changes: the delivery in its thread, else (a new
    thread that asks for a change) the matter's letters when one request's."""
    here = thread_of(ref)
    prior = next((r for r in delivered if here and thread_of(str(r["request_ref"])) == here), None)
    if prior is not None:
        return None if _NEW_WORK.search(text or "") else prior
    return sole_delivery(delivered, thread_of, text)


def revision_of(
    db: Any, lookup: Callable[[], Callable[[str], str] | None], envelope: Any
) -> dict[str, Any] | Refused | None:
    """The delivered letter a demand submit's email changes, None for a new
    demand, or a refusal when the mailbox cannot say which (never a new paid
    letter on a guess)."""
    matter = envelope.get("matter") if isinstance(envelope, dict) else None
    mid = str((matter or {}).get("id") or "") if isinstance(matter, dict) else ""
    ref, text = str(envelope.get("request_ref") or ""), str(envelope.get("request_text") or "")
    if not (mid and ref):
        return None  # the demand verbs refuse the envelope themselves
    delivered = letters(db, mid)
    if not delivered:
        return None
    thread_of = lookup()
    if thread_of is None:
        return _unanswered() if _CHANGE_ASK.search(text) else None
    try:
        return _prior(delivered, thread_of, ref, text)
    except ThreadUnknown:
        return _unanswered()


def _unanswered() -> Refused:
    return Refused(
        "this email could not be matched to the email thread of the demand letter already filed on the matter "
        "(the mailbox did not answer), so it is not known whether it asks to change that letter; nothing was queued",
        "mailbox_unanswered",
    )


def route(
    db: Any, lookup: Callable[[], Callable[[str], str] | None], envelope: dict[str, Any], revise_of: str, peer_uid: Any
) -> dict[str, Any] | Refused:
    """The drafting runner's revise block for a demand letter, or a refusal.
    Never None: the drafting lane does not draft a demand letter."""
    delivered = letters(db, envelope["matter"]["id"])
    if revise_of:
        if peer_uid != 0:
            return Refused("revise_of is accepted from root only; nothing was queued", "revise_of_root_only")
        prior = next((r for r in delivered if r["id"] == revise_of), None)
    else:
        thread_of = lookup() if delivered else None
        try:
            prior = (
                _prior(delivered, thread_of, envelope["request_ref"], envelope["request_text"])
                if thread_of is not None
                else None
            )
        except ThreadUnknown:
            return _unanswered()
    if prior is None:
        return Refused(
            "no demand letter filed on this matter is the one this email changes, and a new demand is the demand "
            "lane's, so SMD makes the change; nothing was queued",
            UNPLACED,
        )
    return _block(db, prior)


def _block(db: Any, prior: dict[str, Any]) -> dict[str, Any] | Refused:
    lane = str(prior.get("lane") or "drafting")
    files = db.proven_files(prior["id"], lane=lane) if lane == "demand" else db.proven_files(prior["id"])
    if lane == "demand" and files:
        files = [{**f, "role": _ROLES[f["role"]]} for f in files if f.get("role") in _ROLES]
    if not files or not prior.get("folder_id") or sum(1 for f in files if f["role"] == "draft") != 1:
        return Refused(
            f"the demand letter filed as job {prior['id']} cannot be identified on the matter by file id, so it "
            "cannot be revised in place; nothing was queued",
            "prior_unidentified",
        )
    return {"prior_job_id": prior["id"], "folder_id": prior["folder_id"], "files": files}


__all__ = ["DEMAND_LETTER", "UNPLACED", "Refused", "letters", "revision_of", "route"]
