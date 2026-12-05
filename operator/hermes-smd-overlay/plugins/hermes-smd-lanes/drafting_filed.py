"""An email about drafting documents ALREADY FILED on the matter (2026-11-24).

THE DAY IT WENT WRONG. An attorney replied in the thread where five propounded
special interrogatory sets had been filed the day before ("the interrogatories
need follow-up questions": if trained, describe it; if he saw it deleted, who
and what). Those sets had been filed by SMD's hand after the Operator's own job
failed. The reply's words went only into a DIFFERENT draft still running on the
matter ("we added what you wrote to the instructions"), and nothing revised the
sets he was reading. Earlier that day another reply in the thread had started a
fresh redraft that pulled 502 files.

What this module does, all by code:

* A submit the broker answers with ``underway_job_id`` (the email revises the
  filed documents, or SMD holds it for them, and a draft of the same class is
  still running on the matter): the email's words are carried to that running
  draft too, with ``about_filed`` (``reach_underway``). The reply says what the
  submit's own sentence says; the carry is logged.
* An addition the broker answers with ``filed_in_thread`` (the model added the
  email to a running draft, but the thread also holds filed documents of that
  class): the email is submitted as well, so the filed documents are revised
  or held for SMD (``also_submit``). The reply then says the submit's sentence.
* The broker holding an email for SMD's hand (``HAND_CODES``): the one sentence
  SMD's own follow-up gets, "Let me look into that. I'll reply in this thread.",
  only when the broker recorded it as work SMD owes; else nothing about it.
* An addition to a draft whose job had already ended DELIVERED (2026-12-02,
  ``submit_delivered``): the email is about the filed document, so code submits
  it with that job's matter and class (the broker revises it in place, or holds
  it for SMD), and the reply says the submit's sentence. Until then the tool
  answered ``next: drafting_job_submit`` and the change landed only if the
  model made that second call.
* An addition that met a closed door (``compose_started``): the revise
  acknowledgment when the broker queued it as a revision of the running draft
  (``queued_job_id``) or recorded it as work SMD owes (``smd_told``), else
  nothing. Never "ask for the change then" (``queued_say``).
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

#: ss-console ``drafting_route.FILED_BY_SMD`` / ``SEVERAL_DRAFTS`` / ``EXHIBITS_BY_SMD`` and
#: ``drafting_verbs.REVISION_UNDERWAY`` / ``PARTLY_FILED``: SMD makes the change
#: to the filed documents (after a revision still running, or by resuming one).
HAND_CODES = frozenset(
    {
        "prior_filed_by_smd",
        "prior_several_drafts",
        "prior_exhibits_by_smd",
        "revision_underway",
        "revision_partly_filed",
        # ``drafting_route.DEMAND_UNPLACED``: no filed demand letter to change.
        "demand_letter_unplaced",
    }
)
#: What the Operator says when the follow-up is SMD's: it owns it, names no one.
LOOK_INTO_SAY = "Let me look into that. I'll reply in this thread."
#: An addition's results after which the email was about the running draft too.
_CARRIED = frozenset({"applied", "compose_started"})


def reach_underway(resp: dict[str, Any], add: Callable[..., str]) -> None:
    """Carry the email to the draft still running on the matter, when the broker
    named one. ``add(job_id, about_filed=True)`` is the drafting tool's own
    add-to-request; its answer is logged, never said (the submit's sentence is)."""
    job_id = str(resp.get("underway_job_id") or "").strip()
    if not job_id:
        return
    try:
        result = json.loads(add(job_id, about_filed=True)).get("result")
    except (ValueError, AttributeError):
        result = "unreadable"
    logger.info("drafting: the email about filed documents reached the running draft: %s", result)


def also_submit(
    added: dict[str, Any], resp: dict[str, Any], submit: Callable[[dict[str, Any]], str]
) -> dict[str, Any]:
    """An addition whose thread also holds filed documents of its class: the
    email is submitted too (``submit(args)``, the drafting submit with the
    broker's matter), and its sentence is the reply's. ``added`` is returned
    unchanged when nothing more was due or the submit gave nothing to say."""
    if resp.get("filed_in_thread") is not True or str(resp.get("result")) not in _CARRIED:
        return added
    if resp.get("email_kind") not in (None, ASK):
        return added  # a thank-you is nothing; anything else is SMD's (the broker owed it)
    args = {
        "matter_id": str(resp.get("matter_id") or ""),
        "matter_number": str(resp.get("matter_number") or ""),
        "document_class": str(resp.get("document_class") or ""),
    }
    try:
        sub = json.loads(submit(args))
    except ValueError:
        return added
    say = sub.get("say") if isinstance(sub, dict) else None
    if not isinstance(say, str) or not say or sub.get("code") == "underway":
        return added  # nothing of its own to say, or it met the running draft again
    out = {k: v for k, v in added.items() if k not in ("instruction", "forbid")}
    out["say"] = say
    for key in ("instruction", "forbid"):
        if key in sub:
            out[key] = sub[key]
    return out


#: ss-console ``drafting_additions`` email kinds: code submits only an ``ASK``
#: (an email naming a response or a series); nothing follows a ``THANKS``.
ASK, THANKS = "ask", "thanks"
#: What an addition to a delivered draft answered until the submit was code's.
NEXT_SUBMIT = "drafting_job_submit"


def submit_delivered(
    added: dict[str, Any],
    resp: dict[str, Any],
    job_of: Callable[[str], dict[str, Any] | None],
    submit: Callable[[dict[str, Any]], str],
) -> dict[str, Any]:
    """An addition to a draft that had ended delivered, submitted by code:
    ``job_of(job_id)`` is the broker's status row (None when unreadable) and
    ``submit(args)`` the drafting submit. The submit's answer is the reply's;
    ``added`` (``next``) is returned unchanged when the job cannot be read or
    the submit gave nothing to say."""
    if added.get("next") != NEXT_SUBMIT or resp.get("email_kind") not in (None, ASK):
        return added  # not a named response or series: the model decides, as before
    job = job_of(str(resp.get("job_id") or "").strip())
    if not isinstance(job, dict) or job.get("state") != "delivered":
        return added
    args = {k: str(job.get(k) or "") for k in ("matter_id", "matter_number", "document_class")}
    if not all(args.values()):
        return added
    try:
        sub = json.loads(submit(args))
    except ValueError:
        return added
    if not isinstance(sub, dict) or not isinstance(sub.get("say"), str) or not sub["say"]:
        return added
    logger.info(
        "drafting: an addition to a delivered draft was submitted: %s",
        sub.get("code") or "accepted",
    )
    return {"result": added.get("result"), "applied": False, **sub}


def queued_say(resp: dict[str, Any], acknowledgment: Callable[..., str], none: str) -> str | None:
    """What a closed-door addition is answered with: the revise acknowledgment
    when the broker queued it as a revision of the running draft
    (``queued_job_id``) or owed it to SMD (``smd_told``), else ``none``; None
    for any other result. The firm is never told to ask for the change again."""
    if resp.get("result") != "compose_started":
        return None
    if not str(resp.get("queued_job_id") or "").strip() and resp.get("smd_told") is not True:
        return none
    return acknowledgment(
        str(resp.get("document_class") or ""), str(resp.get("matter_number") or ""), revising=True
    )


def hand_say(code: str, smd_told: bool, none: str) -> str | None:
    """The sentence for an SMD-hand hold, ``none`` when it was not recorded as
    owed, or None for any other code."""
    if code not in HAND_CODES:
        return None
    return LOOK_INTO_SAY if smd_told else none


__all__ = [
    "HAND_CODES",
    "LOOK_INTO_SAY",
    "NEXT_SUBMIT",
    "also_submit",
    "hand_say",
    "queued_say",
    "reach_underway",
    "submit_delivered",
]
