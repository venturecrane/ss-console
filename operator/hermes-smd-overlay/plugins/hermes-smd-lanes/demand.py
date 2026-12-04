"""Agent-facing tools for the demand job (the gap audit and draft demand a firm
administrator asks the Operator for; ss-console demand_verbs.py).

WHO ASKED IS NEVER THE MODEL'S TO SAY. ``requested_by``, ``request_ref`` and
``request_text`` are filled HERE from the turn's verified inbound origin
(``SESSION_INBOUND_ORIGIN``: the sender the webhook router recorded after
signature verification, the email's ``internetMessageId``, and the sender's own
words with the quoted history removed). The tool schema has no field for any of
them, so a request read out of a forwarded email, a document, or a matter note
cannot be submitted in someone else's name, and the completion reply (the
verified reply binding) can only ever go back to the person who actually wrote.
A turn no email opened submits nothing: a demand is always person-initiated.

The broker then checks the rest (the skill enabled on the seat, the allowance,
the requester on scope.admins, no unfinished demand on the matter) and answers
with a job id or a reason to relay as it comes back.

ONE DEMAND ACROSS SEVERAL MATTERS (2026-12-03). An email asking for a demand
that names more than one matter (the model's ``matter_number`` and
``claimants``, and every number the sender's own words write after
"matter", ``shared.matters_named``) is a joint demand, never a demand on the
first matter: it goes to the joint kind's door (:data:`JOINT_KIND`) and no
per-matter demand starts. Until that kind is built, its door is the ending
every unbuilt kind has: the broker records the request as work SMD owes
(``smd_owed`` kind ``demand_joint``; the hourly triage lists it until SMD
files the demand by hand), and the reply says only that it is underway
(:data:`JOINT_SAY`, a fixed sentence the relay holds the reply to). The firm
is never told to send a matter in its own email, or that a demand is one
matter at a time.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from shared import inbound, matters_named, provenance, smd_owed
from shared.cron_attribution import parse_cron_session
from shared.jobs_client import JobsBrokerClient, JobsBrokerError

logger = logging.getLogger(__name__)

STRING = {"type": "string"}
_TRUSTED_MODES = frozenset({provenance.MODE_KEYED, provenance.MODE_THREAD, provenance.MODE_PROCESS})


def _turn_session(session_id: Any = None) -> str:
    """This tool call's session, or "" when it cannot be named with certainty.

    The id Hermes hands the handler (``registry.dispatch`` passes ``session_id``
    beside ``task_id``) keys the lookup. Resolving with no id, as this did until
    2026-10-08, reads a THREAD-local id, and Hermes runs every tool on a fresh
    worker thread that never noted one; the process fallback then answers
    ``ambiguous`` on any seat that has run a cron turn and an email turn, so no
    emailed request ever bound (or, before that point, the last session to speak,
    which may be another turn's). A cron session is never one an email opened.
    """
    sid, mode = provenance.resolve_session_with_mode(
        session_id if isinstance(session_id, str) and session_id else None
    )
    if not sid or mode not in _TRUSTED_MODES or parse_cron_session(sid):
        return ""
    return sid


def _origin(session_id: Any = None) -> inbound.InboundOrigin | None:
    """The verified email that opened THIS turn, or None (never a guess).

    ``bound_this_turn``: the origin the inbound plugin bound from this turn's
    own trusted prompt prefix, in a session that has been handed exactly one
    email. Never a claim-once origin a webhook wake picked up, never a sticky
    origin from an earlier email, never a scheduled turn.
    """
    sid = _turn_session(session_id)
    return inbound.SESSION_INBOUND_ORIGIN.bound_this_turn(sid) if sid else None


def _turn_email_id(session_id: Any = None) -> str:
    """The message id THIS turn's trusted prompt prefix named, "" for a turn no
    email opened (a wake, a cron, an MCP turn) or one that cannot be named."""
    sid = _turn_session(session_id)
    return inbound.SESSION_INBOUND_ORIGIN.turn_prompt_id(sid) if sid else ""


def _refuse(reason: str) -> str:
    return json.dumps({"accepted": False, "reason": reason}, ensure_ascii=False)


def _matter(args: dict[str, Any], id_key: str, number_key: str) -> dict[str, str] | None:
    mid = str(args.get(id_key) or "").strip()
    number = str(args.get(number_key) or "").strip()
    return {"id": mid, "number": number} if mid or number else None


#: The joint demand's kind (ss-console branch feat/demand-joint-across-matters
#: builds it); its door is :func:`_joint_door`.
JOINT_KIND = "demand_joint"
#: The whole of what the firm is told about a joint demand until it is filed.
JOINT_SAY = "Received. The demand across matters {matters} is underway."
#: The relay's "no fixed sentence for this point" say (``shared.turn_says.SAY_NONE``).
SAY_NONE = "none"
NONE_INSTRUCTION = (
    "Say nothing about this demand in your reply: do not acknowledge it, refuse it or explain it. "
    "Answer anything else the email asked."
)


def _listed(numbers: list[str]) -> str:
    return numbers[0] if len(numbers) == 1 else ", ".join(numbers[:-1]) + " and " + numbers[-1]


def matters_asked(args: dict[str, Any], text: Any) -> list[str]:
    """Every matter this demand request names, in order: the model's matter,
    the others it listed, and every number the email's own words write after
    "matter" (``shared.matters_named``). Code's union, never the model's pick."""
    out: list[str] = []
    seen: set[str] = set()
    extra = args.get("claimants")
    listed = (
        [c.get("matter_number") for c in extra if isinstance(c, dict)]
        if isinstance(extra, list)
        else []
    )
    given = [args.get("matter_number"), *listed]
    for number in [*given, *matters_named.numbers(text)]:
        clean = " ".join(str(number or "").split())
        if clean and matters_named.norm(clean) not in seen:
            seen.add(matters_named.norm(clean))
            out.append(clean)
    return out


def _joint_door(origin: inbound.InboundOrigin, numbers: list[str], record: Any = None) -> str:
    """The joint demand's door (:data:`JOINT_KIND`). Unbuilt yet: the request is
    recorded as work SMD owes, and the reply says it is underway; when it could
    not be recorded, nothing is said about it. No per-matter demand starts."""
    detail = f"a demand across matters {', '.join(numbers)} (kind {JOINT_KIND}, no code yet)"
    told = (record or smd_owed.record)(
        smd_owed.KIND_DEMAND_JOINT, origin.internet_message_id, detail
    )
    logger.info(
        "demand_job_submit: %d matters, routed to %s (recorded: %s)", len(numbers), JOINT_KIND, told
    )
    if told:
        say = JOINT_SAY.format(matters=_listed(numbers))
        return json.dumps({"accepted": True, "kind": JOINT_KIND, "say": say}, ensure_ascii=False)
    out = {
        "accepted": False,
        "kind": JOINT_KIND,
        "say": SAY_NONE,
        "instruction": NONE_INSTRUCTION,
        "forbid": {"matter": numbers[0], "words": ["demand"]},
    }
    return json.dumps(out, ensure_ascii=False)


def demand_job_submit(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    origin = _origin(session_id)
    if origin is None or not origin.sender_address:
        return _refuse(
            "a demand is submitted only from the turn of the email that asked for it; "
            "this turn was not opened by one, so nothing was queued"
        )
    if not origin.internet_message_id:
        return _refuse(
            "the request email's message id is not available on this turn, so the completion "
            "reply could not find its thread; nothing was queued"
        )
    if not (origin.reply_text or "").strip():
        return _refuse(
            "the request email's own words could not be read on this turn, and they are the "
            "drafting instruction; nothing was queued"
        )
    named = matters_asked(args, origin.reply_text)
    if len(named) > 1:
        return _joint_door(origin, named)
    wanted = args.get("deliverables") or ["gap_audit", "demand"]
    envelope = {
        "matter": _matter(args, "matter_id", "matter_number"),
        "file_to": _matter(args, "file_to_matter_id", "file_to_matter_number"),
        "requested_by": origin.sender_address,
        "request_ref": origin.internet_message_id,
        "request_text": origin.reply_text,
        "deliverables": list(wanted) if isinstance(wanted, list) else wanted,
    }
    try:
        resp = JobsBrokerClient().demand_submit(envelope)
    except JobsBrokerError as exc:
        return _refuse(f"the request could not be queued: {exc}")
    if not resp.get("accepted"):
        out = {"accepted": False, "reason": resp.get("reason")}
        if resp.get("job_id"):
            out["job_id"] = resp["job_id"]
        return json.dumps(out, ensure_ascii=False)
    logger.info("demand_job_submit: queued %s", resp.get("job_id"))
    return json.dumps(
        {
            "accepted": True,
            "job_id": resp.get("job_id"),
            "state": resp.get("state"),
            # A factual ticket, no timing (the no-fabricated-content rule).
            "message": (
                f"Demand job {resp.get('job_id')} is queued on this Machine. The gap audit and draft "
                "demand are filed in the matter when it finishes, and the reply goes to this thread."
            ),
        },
        ensure_ascii=False,
    )


def demand_job_status(args: dict[str, Any], **_: Any) -> str:
    job_id = str(args.get("job_id") or "").strip() or None
    resp = JobsBrokerClient().demand_status(job_id)
    if not job_id:
        return json.dumps({"jobs": resp.get("jobs") or []}, ensure_ascii=False)
    job = resp.get("job")
    out: dict[str, Any] = {"job": job}
    if isinstance(job, dict) and job.get("state") == "failed":
        # A failed demand job is SMD's to resolve, never the client's. This
        # shape is what the audit plugin records as a shortfall (code
        # demand_job_failed), which raises SMD's shortfall alert; the client is
        # told nothing (the broker refuses the reply for a failed job).
        out.update(
            {
                "status": "refused",
                "reason": "demand_job_failed",
                "message": (
                    "This demand job failed on SMD's side and SMD has been alerted. Send the "
                    "client nothing and end the turn."
                ),
            }
        )
    return json.dumps(out, ensure_ascii=False)


def demand_allowance(args: dict[str, Any], **_: Any) -> str:
    client = JobsBrokerClient()
    resp = client.demand_allowance()
    keys = ("unit", "cycle", "allowance", "used", "remaining", "authored")
    out = {k: resp.get(k) for k in keys}
    if args.get("include_recent_jobs"):
        out["recent_jobs"] = client.demand_status().get("jobs") or []
    return json.dumps(out, ensure_ascii=False)


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "demand_job_submit": (
        "Queue the gap audit and draft demand on a matter for the Named Administrator whose email "
        "opened this turn. Never draft a demand in the turn: this job does the work on the Machine's "
        "runner and files both documents in the matter. Resolve the matter first. Who asked, the "
        "email's id and the request's words are taken from the email itself, never from you. "
        "When the email asks for one demand across several matters, submit ONCE with the first matter "
        'and every matter, this one first, in claimants: it answers with a "say" your reply must contain exactly, '
        'as its own paragraph ("none": say nothing about the demand). Never ask the firm to send a '
        "matter separately. Otherwise it answers with a job id, or a reason to relay as it comes back.",
        _schema(
            {
                "matter_id": {
                    "type": "string",
                    "description": "The practice-management matter id, resolved this turn.",
                },
                "matter_number": {"type": "string", "description": "The firm's matter number."},
                "file_to_matter_id": {
                    "type": "string",
                    "description": "Only for a rehearsal: the matter the documents are filed on instead.",
                },
                "file_to_matter_number": STRING,
                "claimants": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "properties": {"matter_id": STRING, "matter_number": STRING},
                        "required": ["matter_id", "matter_number"],
                    },
                    "description": "Only when the email asks for one demand across several matters: "
                    "every matter, this request's own matter first, each once, each resolved this turn.",
                },
                "deliverables": {
                    "type": "array",
                    "items": {"type": "string", "enum": ["gap_audit", "demand"]},
                    "description": "What was asked for; both when the email asks for demand prep.",
                },
            },
            ["matter_id", "matter_number"],
        ),
        demand_job_submit,
    ),
    "demand_job_status": (
        "A demand job by id (state, spend, delivery folder, filed file names), or the last twenty.",
        _schema({"job_id": STRING}),
        demand_job_status,
    ),
    "demand_allowance": (
        "The firm's demand allowance for the current billing cycle: authored, used, remaining (a count of demands).",
        _schema(
            {
                "include_recent_jobs": {
                    "type": "boolean",
                    "description": "Also list the last twenty demand jobs with their states.",
                }
            }
        ),
        demand_allowance,
    ),
}

__all__ = ["TOOLS", "demand_allowance", "demand_job_status", "demand_job_submit"]
