"""The agent-facing tool for a matter-records request (ADR 0102 amendment 4).

A staff member emails the Operator for documents from a matter's file, named
or by kind (2026-11-24: "every parent statement in the file, attached"). The turn
does not find, read, cut or attach anything: it submits the request.

On a seat that hands requests over, the broker passes it to the firm's workspace
(workspace_broker/job_intake.py), no job is queued, and the turn says nothing
about it (``demand.handed``, every lane's one reader of that answer): the first
thing the asker gets is the reply with the papers.

A request the broker does not hand over queues a ``records`` job and the turn
relays the broker's acknowledgement. The runner parses the request once, finds
each record in each file once, cuts the pages, renders the facts from
``records_contract.facts`` and writes the reply as an SMD review row; the
gateway's review sweeper sends it once SMD releases it. No turn sends it.

WHO ASKED IS NEVER THE MODEL'S TO SAY: ``requester``,
``message_ref`` and ``request_text`` are filled HERE from the turn's verified
inbound origin; the schema has no field for any of them. ``request_text`` is
``origin.reply_text``, the sender's OWN words: on a Graph seat the poller cuts
the body above its quoted history (``shared.reply_text.strip_quoted_reply``,
called in ``shared.msgraph_client``; not Graph ``uniqueBody``), so a request
quoted under someone's "please see below" submits only "please see below". A
forward (``Fwd:`` / ``FW:`` subject) submits nothing at all: the person sending
it did not write what is below it.

``subject`` is the email's own subject (the seat reads a matter number written only there).

``message_ref`` is the Graph message id the review sweeper replies to
(``origin.message_id``), so the reply lands in the thread that asked. The broker
treats it as unique across every records job ever: a second submit for the same
email answers ``already_queued`` or ``already_done`` and the turn replies nothing.
"""

from __future__ import annotations

import json
import logging
import re
from typing import Any

from shared import lane_proofs, matter_file_reply
from shared.jobs_client import JobsBrokerClient, JobsBrokerError

from .demand import STRING, _origin, _schema, handed

logger = logging.getLogger(__name__)

MAX_MATTER_CHARS = 60
#: The broker's limit on a records envelope's subject (workspace_broker.records_ledger.MAX_SUBJECT).
MAX_SUBJECT_CHARS = 998
#: The broker's ``duplicate`` values: this email already has a job, so reply nothing.
SILENT_REASONS = frozenset({"already_queued", "already_done"})
#: A Smokeball matter id. The tool takes the matter NUMBER the colleague wrote,
#: because the acknowledgement names it back in their terms; the runner resolves it.
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
#: A subject that marks a forward (the person sending it did not write what is below).
_FORWARD = re.compile(r"^\s*(?:fwd?|fw)\s*:", re.IGNORECASE)


def _refuse(reason: str) -> str:
    return json.dumps({"accepted": False, "reason": reason}, ensure_ascii=False)


def _silent(reason: str) -> str:
    """The email already has a job: the turn sends no reply at all."""
    return json.dumps({"accepted": False, "reason": reason, "say": "none"}, ensure_ascii=False)


def records_job_submit(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    origin = _origin(session_id)
    if origin is None or not origin.sender_address:
        return _refuse(
            "a records request is queued only from the turn of the email that asked for it; this "
            "turn was not opened by one, so nothing was queued"
        )
    if not origin.message_id:
        return _refuse(
            "the request email's id is not available on this turn, so the reply could not find "
            "its thread; nothing was queued"
        )
    if _FORWARD.match(origin.subject or ""):
        return _refuse(
            "this email forwards someone else's request; a records request is queued only from "
            "the asker's own email, so nothing was queued"
        )
    if not (origin.reply_text or "").strip():
        return _refuse(
            "the request email's own words could not be read on this turn, and they are the "
            "request; nothing was queued"
        )
    args = args if isinstance(args, dict) else {}
    matter = args.get("matter_number")
    if matter is not None and (
        not isinstance(matter, str)
        or not matter.strip()
        or len(matter) > MAX_MATTER_CHARS
        or _UUID.match(matter.strip())
    ):
        return _refuse(
            "matter_number is the matter number exactly as the email writes it (never a "
            f"Smokeball id), at most {MAX_MATTER_CHARS} characters; nothing was queued"
        )
    envelope: dict[str, Any] = {
        "trigger": "request",
        "requester": origin.sender_address,
        "message_ref": origin.message_id,
        # The RFC id the request index and every lane ledger key a request on
        # (shared.request_cards joins request_ref on it); "" when the seam did not say.
        "internet_message_id": origin.internet_message_id or "",
        "request_text": origin.reply_text,
        # The email's own subject, from the same verified origin: the seat reads the matter
        # number from the subject and the words (jobs.records.matter.from_email), so a number
        # written only in the subject still names the matter. Cut to the broker's limit.
        "subject": (origin.subject or "")[:MAX_SUBJECT_CHARS],
        "ack": "turn",
    }
    if matter:
        # The broker's key is matter_id; it takes a number as written and echoes it.
        envelope["matter_id"] = " ".join(matter.split())
    try:
        resp = JobsBrokerClient().records_submit(envelope)
    except JobsBrokerError as exc:
        return _refuse(f"the request could not be queued: {exc}")
    passed = handed(resp, origin)
    if passed is not None:
        return passed
    if not resp.get("accepted"):
        # A duplicate is named by ``duplicate``; ``reason`` is always a sentence.
        duplicate = str(resp.get("duplicate") or "")
        if duplicate in SILENT_REASONS:
            return _silent(duplicate)
        return _refuse(str(resp.get("reason") or "") or "the request was not queued")
    ack = str(resp.get("ack") or "").strip()
    if not ack:
        # The broker owns the words; a queued job with none to relay is SMD's
        # to answer, never the model's to write.
        logger.warning("records_job_submit: %s queued with no acknowledgement", resp.get("job_id"))
        return json.dumps(
            {"accepted": True, "job_id": resp.get("job_id"), "say": "none"}, ensure_ascii=False
        )
    logger.info("records_job_submit: queued %s", resp.get("job_id"))
    return json.dumps(
        {"accepted": True, "job_id": resp.get("job_id"), "say": ack}, ensure_ascii=False
    )


#: How the records reach the asker, as the seat's ``matter_file_delivery`` has it: through SMD's review where it holds
#: files replies for review (``review: smd`` or ``review_first`` above 0), checked by code otherwise (2026-12-23).
REVIEWED = "sends them in this thread once SMD has reviewed them"
CHECKED = "checks the reply in code and sends it in this thread"
#: What the submit does with the request, before :data:`REVIEWED` or :data:`CHECKED`.
QUEUED = "this queues a job that finds the records on the Machine and "
#: The same on a seat that hands requests over. Not demand's ``HANDED_NOTE``, which has the turn resolve the
#: matter: a records turn looks nothing up. The router reads the words "the firm's own workspace".
TO_WORKSPACE = (
    "the request goes to the firm's own workspace, which finds the records and sends them in "
    "this thread"
)

TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "records_job_submit": (
        "Queue a matter-records request for the person whose email opened this turn: any ask for "
        "documents from one matter's file, named or by kind (every parent statement, all the "
        "adjuster's emails), PDFs or saved emails. Never search, list, read or name the matter's "
        "files in the turn, and never find, "
        "read, cut, attach or describe records in the turn: " + QUEUED + REVIEWED + ". Pass the "
        "matter number exactly as the email writes it (matter_number) when it gives one, and "
        "nothing when it does not; never a Smokeball id, and look nothing up. Who asked, the "
        "email's id and its words are taken from the email itself, never from you. "
        'It answers with "say": your reply must contain this sentence exactly, as its own '
        "paragraph; answer anything else the email asked in other paragraphs; never describe how "
        'the work is done. When "say" is "none", say nothing about that request; answer the rest of '
        "the email. Any other answer is a reason "
        "to relay as it comes back.",
        _schema(
            {
                "matter_number": {
                    **STRING,
                    "description": "The matter number exactly as the email writes it.",
                },
            }
        ),
        records_job_submit,
    ),
}


def for_seat(tools: dict[str, Any], doc: Any) -> dict[str, Any]:
    """``tools`` with the records submit saying how the records go on this seat: :data:`TO_WORKSPACE` where it
    hands requests over, else :data:`REVIEWED` where ``doc``'s files replies wait for SMD's review and
    :data:`CHECKED` where none does."""
    if "records_job_submit" not in tools:
        return tools
    description, schema, handler = tools["records_job_submit"]
    if lane_proofs.hands_over_requests():
        description = description.replace(QUEUED + REVIEWED, TO_WORKSPACE)
    elif not matter_file_reply.review_by_smd(doc):
        description = description.replace(REVIEWED, CHECKED)
    return {**tools, "records_job_submit": (description, schema, handler)}


__all__ = [
    "CHECKED",
    "QUEUED",
    "REVIEWED",
    "SILENT_REASONS",
    "TOOLS",
    "TO_WORKSPACE",
    "for_seat",
    "records_job_submit",
]
