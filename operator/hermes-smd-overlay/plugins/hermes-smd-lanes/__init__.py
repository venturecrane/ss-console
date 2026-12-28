"""Agent-facing tools for the chronology-package runner (routine 11, ss#2614).

Three thin verbs over the capability broker's ``medchron_*`` surface
(ss-console ``operator/workspace_broker/medchron_verbs.py``):

* ``medchron_job_submit``: hand a resolved matter and its clients to the
  runner on this Machine. The broker validates the envelope, checks the
  firm's page allowance for the current billing cycle, checks that a Named
  Administrator asked and that the same package is not already running, writes
  the ledger row and the queue file,
  and answers with a job id, or with a prose reason it was not accepted. The
  agent relays that sentence; it never sees a path or a file.
* ``medchron_job_status``: one job's state and counts, or the last twenty.
* ``medchron_allowance``: the cycle's page allowance, what is used, what remains.
* ``medchron_update_files``: the documents an update for one client reads,
  computed by the broker from this turn's listing and the coverage record.

The runner itself is a root daemon the agent cannot reach; every transition it
reports is a broker-written audit row. Nothing here returns document content:
the projection is states, counts, cents, and the delivery folder id.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from shared import capabilities, seat_doc
from shared.jobs_client import JobsBrokerClient
from shared.tool_registration import register_wrapped_tool

from . import (
    allowance,
    demand,
    document_fence,
    drafting,
    library_setup,
    litigation,
    negotiation,
    records,
    staff_reassign,
)

logger = logging.getLogger(__name__)

STRING = {"type": "string"}


def _schema(properties: dict[str, Any], required: list[str] | None = None) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": properties,
        "required": required or [],
        "additionalProperties": False,
    }


_UNIT_SCHEMA = {
    "type": "object",
    "properties": {
        "client_name": {
            "type": "string",
            "description": "The client's full name as it appears on the matter.",
        },
        "surname": {
            "type": "string",
            "description": "The client's surname, for the cross-client check.",
        },
        "dob": {
            "type": "string",
            "description": (
                "Date of birth, MM/DD/YYYY, read from the matter (never guessed). Leave it out "
                "on an UPDATE for a client medchron_job_status(matter_id) lists with "
                "dob_on_record true: the broker uses the date the delivered chronology ran on. "
                "Required on a RUN."
            ),
        },
        "folder_prefix": {
            "type": "string",
            "description": "On a joint matter only: the document folder that holds this client's records.",
        },
    },
    "required": ["client_name", "surname"],
    "additionalProperties": False,
}


def _medchron_job_submit(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    envelope = {
        "matter": {
            "id": str(args.get("matter_id") or "").strip(),
            "number": str(args.get("matter_number") or "").strip(),
            "title": str(args.get("matter_title") or ""),
        },
        "units": list(args.get("units") or []),
        "incident": {
            "date": str(args.get("incident_date") or "").strip(),
            "source": str(args.get("incident_source") or "").strip(),
        },
    }
    for key in ("injuries", "requested_by", "request_ref"):
        if args.get(key):
            envelope[key] = str(args[key])
    if args.get("dob_sources"):
        # The broker refuses anything but two distinct document ids, in prose.
        envelope["dob_sources"] = [str(x) for x in args["dob_sources"]]
    # Who asked comes from the verified email that opened this turn whenever
    # there is one, never the model's arguments (2026-10-07): the completion
    # reply binds on request_ref and requested_by, and a model-written value
    # there is a recipient the model chose.
    origin = demand._origin(session_id)
    if origin is not None and origin.sender_address and origin.internet_message_id:
        envelope["requested_by"] = origin.sender_address
        envelope["request_ref"] = origin.internet_message_id
    elif demand._turn_email_id(session_id):
        # An email opened this turn and its verified origin did not bind. The
        # model's requested_by/request_ref are NOT a substitute: they would make
        # the completion reply go to a recipient and thread the model chose. And
        # without them the broker refuses an unattributed package anyway. So
        # refuse here, exactly as the demand, drafting and litigation lanes do,
        # and say so loudly (this break was silent until 2026-10-08).
        logger.warning(
            "medchron_job_submit: this turn was opened by an email but its verified origin "
            "did not bind or carries no internet message id (session=%r); refused, nothing "
            "was queued",
            session_id,
        )
        return demand._refuse(
            "the request email's sender and message id could not be verified on this turn, so "
            "the completion reply could not find the requester's thread; nothing was queued"
        )
    selection = args.get("selection")
    if isinstance(selection, dict) and selection.get("include_file_ids"):
        envelope["selection"] = {
            "include_file_ids": [str(f) for f in selection["include_file_ids"]]
        }
    # An update INTO the delivered chronology (ss-console 2026-10-13): passed
    # through in its one known shape; the broker validates it (one client, the
    # documents named, a document-id shape) and refuses anything else in prose.
    update = args.get("update")
    if isinstance(update, dict) and update.get("into"):
        envelope["update"] = {"into": str(update["into"])}
        if update.get("chronology_file_id"):
            envelope["update"]["chronology_file_id"] = str(update["chronology_file_id"])
    resp = JobsBrokerClient().submit(envelope)
    passed = demand.handed(resp, origin)
    if passed is not None:
        return passed
    if not resp.get("accepted"):
        # A duplicate refusal names the live job and, per client, which job is
        # theirs and which client no job covers: the skill words each truthfully.
        refused = {"accepted": False, "reason": resp.get("reason")}
        for key in ("job_id", "job_state", "clients", "uncovered_clients"):
            if resp.get(key) is not None:
                refused[key] = resp[key]
        return json.dumps(refused, ensure_ascii=False)
    logger.info("medchron_job_submit: queued %s", resp.get("job_id"))
    return json.dumps(
        {
            "accepted": True,
            "job_id": resp.get("job_id"),
            "state": resp.get("state"),
            "allowance_remaining_documents": resp.get("allowance_remaining_documents"),
            # A factual ticket, no timeline promise (the no-fabricated-content rule).
            "message": (
                f"Chronology package {resp.get('job_id')} is queued on this Machine. "
                "Ask for its status with this id; the delivery lands on the matter in its own dated folder."
            ),
        },
        ensure_ascii=False,
    )


def _medchron_job_status(args: dict[str, Any], **_: Any) -> str:
    """One job, one matter's cumulative coverage, or the recent list.

    The matter path exists because an UPDATE turn holds a matter id and no job
    id: the job id is written into the DELIVER memo, which is the wrong place
    to have to read a delta from, and the recent-list window is bounded, so a
    matter's delivery can fall out of it entirely.
    """
    job_id = str(args.get("job_id") or "").strip() or None
    matter_id = str(args.get("matter_id") or "").strip() or None
    resp = JobsBrokerClient().status(job_id, matter_id)
    if job_id:
        job = resp.get("job")
        out: dict[str, Any] = {"job": job}
        if isinstance(job, dict) and job.get("state") == "failed":
            # A failed chronology job is SMD's to resolve, never the firm's.
            # This shape is what the audit plugin records as a shortfall (code
            # medchron_job_failed), which raises SMD's shortfall alert, the
            # same as the demand, drafting, litigation and negotiation lanes.
            # Without it a failed job was an ordinary ok read and nobody at
            # SMD heard unless the runner itself raised the proof alert.
            out.update(
                {
                    "status": "refused",
                    "reason": "medchron_job_failed",
                    "message": (
                        "This chronology job failed on SMD's side and SMD has been alerted. "
                        "Send the firm nothing and end the turn."
                    ),
                }
            )
        return json.dumps(out, ensure_ascii=False)
    if matter_id:
        return json.dumps({"matter": resp.get("matter")}, ensure_ascii=False)
    return json.dumps({"jobs": resp.get("jobs") or []}, ensure_ascii=False)


def _medchron_update_files(args: dict[str, Any], **_: Any) -> str:
    """The documents an update for one client reads, computed by the broker
    from this turn's listing and the matter's coverage record."""
    listing = [str(x).strip() for x in args.get("listing_ids") or [] if str(x).strip()]
    resp = JobsBrokerClient().update_files(
        str(args.get("matter_id") or "").strip(),
        str(args.get("client_name") or "").strip(),
        listing,
    )
    keys = (
        "coverage_record",
        "coverage_complete",
        "coverage_note",
        "new_document_ids",
        "count",
        "previously_uncovered",
    )
    return json.dumps({k: resp.get(k) for k in keys}, ensure_ascii=False)


def _medchron_allowance(args: dict[str, Any], **_: Any) -> str:
    client = JobsBrokerClient()
    resp = client.allowance()
    out = allowance.shaped(resp, ("month", "allowance", "used", "remaining", "authored"))
    if args.get("include_recent_jobs"):
        out["recent_jobs"] = client.status().get("jobs") or []
    return json.dumps(out, ensure_ascii=False)


TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "medchron_job_submit": (
        "Queue a medical chronology package for a matter on this Machine's runner, for a Named "
        'Administrator who asked for one ("build the chronology for matter 12345", "build the '
        'chronology package on that matter", "package the new records"). Call medchron_allowance '
        "first; a spent allowance is never a reason not to submit (when it answers past_allowance, the seat "
        "proceeds and nobody approves anything), and never an operations request. The matter and its clients must already be resolved from the practice-management "
        "system, and requested_by must carry the requesting administrator's own email address: the "
        "broker refuses a package it cannot attribute, refuses one from someone who is not a Named "
        "Administrator, and refuses a second copy of a package already running. It answers with a job "
        "id, or with a prose reason to relay as it comes back.",
        _schema(
            {
                "matter_id": {
                    "type": "string",
                    "description": "The practice-management matter id.",
                },
                "matter_number": {"type": "string", "description": "The firm's matter number."},
                "matter_title": STRING,
                "units": {"type": "array", "items": _UNIT_SCHEMA, "minItems": 1},
                "incident_date": {
                    "type": "string",
                    "description": "YYYY-MM-DD, from an authored matter field.",
                },
                "incident_source": {
                    "type": "string",
                    "enum": [
                        "matter_layout",
                        "intake_document",
                        "administrator_request",
                        "record_citation",
                    ],
                },
                "injuries": {
                    "type": "string",
                    "description": "The claimed injuries in plain words, if authored.",
                },
                "requested_by": {
                    "type": "string",
                    "description": "Who asked (an address or a name).",
                },
                "dob_sources": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": (
                        "When a date of birth was read from the matter's documents: the ids of the "
                        "two labelled documents that state it, exactly two."
                    ),
                },
                "request_ref": {
                    "type": "string",
                    "description": "The thread or message this request came from.",
                },
                "selection": {
                    "type": "object",
                    "properties": {
                        "include_file_ids": {
                            "type": "array",
                            "items": {"type": "string"},
                            "description": (
                                "Updates only: the document ids to read; the runner pulls nothing else."
                            ),
                        }
                    },
                    "additionalProperties": False,
                },
                "update": {
                    "type": "object",
                    "description": (
                        "On a matter that already holds a delivered chronology: the update goes INTO it, "
                        "and the runner files one complete updated chronology in its folder."
                    ),
                    "properties": {
                        "into": {"type": "string", "enum": ["delivered_chronology"]},
                        "chronology_file_id": {
                            "type": "string",
                            "description": (
                                "The delivered chronology document's id on the matter, when known; "
                                "absent, the runner finds the newest by its file name."
                            ),
                        },
                    },
                    "required": ["into"],
                    "additionalProperties": False,
                },
            },
            ["matter_id", "matter_number", "units", "incident_date", "incident_source"],
        ),
        _medchron_job_submit,
    ),
    "medchron_job_status": (
        "Check a chronology package job by id (state, documents, pages, spend, delivery folder, "
        "the clients it is for, its kind: run or update, and the stage it has reached); "
        "or pass matter_id for that matter's cumulative delivered coverage, which is what an "
        "update measures its delta against; or list the last twenty when neither is given. "
        "Pass one or the other, never both.",
        _schema(
            {
                "job_id": STRING,
                "matter_id": {
                    "type": "string",
                    "description": (
                        "The practice-management matter id, resolved on this turn. Returns the "
                        "covered and uncovered document ids accumulated across every delivered "
                        "chronology on the matter, so an update reads only the rest, and "
                        "delivered_clients: each client a delivered chronology was for, with "
                        "dob_on_record saying whether the update can reuse its date of birth."
                    ),
                },
            }
        ),
        _medchron_job_status,
    ),
    "medchron_update_files": (
        "The documents an UPDATE for one client reads: pass the matter id, the client's name as "
        "the delivered chronology ran on, and listing_ids, every document id of the matter's file "
        "listing read this turn, paged to the end. Returns new_document_ids (the listing minus "
        "what the delivered chronologies covered, in listing order), count (documents, not "
        "pages: the record holds no page counts) and previously_uncovered (those on the matter "
        "at delivery that went unread). coverage_record false means no record exists for that "
        "client, and nothing was computed. coverage_complete false (a delivery on the matter "
        "recorded no client, so it is never subtracted) means the set cannot be trusted: name the "
        "client's records from the listing instead.",
        _schema(
            {
                "matter_id": {
                    "type": "string",
                    "description": "The practice-management matter id.",
                },
                "client_name": {"type": "string", "description": "The client the update is for."},
                "listing_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Every document id on the matter, from get_files_on_matter paged to the end.",
                },
            },
            ["matter_id", "client_name", "listing_ids"],
        ),
        _medchron_update_files,
    ),
    "medchron_allowance": (
        "The firm's chronology page allowance for the current billing cycle: authored, used so far "
        "in the cycle, remaining. Pages, not documents, and the cycle is the firm's billing period "
        "rather than the calendar month. overage 'proceed' (with past_allowance) means work past the "
        "allowance is billed as agreed and never stops or delays a request: submit the job.",
        _schema(
            {
                "include_recent_jobs": {
                    "type": "boolean",
                    "description": "Also list the last twenty jobs with their states and counts.",
                }
            }
        ),
        _medchron_allowance,
    ),
}


#: Job lane (``shared.capabilities.JOB_LANES``) -> the tools that lane offers the
#: model. Every tool belongs to exactly one lane; tests/test_lanes_plugin.py
#: fails on a tool with no owner or two.
LANE_TOOLS: dict[str, dict[str, Any]] = {
    "medchron": TOOLS,
    "demand": demand.TOOLS,
    "drafting": {**drafting.TOOLS, **library_setup.TOOLS},
    "litigation": {**litigation.TOOLS, **staff_reassign.TOOLS},
    "negotiation": negotiation.TOOLS,
    # An SMD note is sent by the broker itself (note_send), with no model turn: no tools.
    "note": {},
    "records": records.TOOLS,
}


def tools_for(doc: dict[str, Any] | None) -> dict[str, Any]:
    """The tools of every lane ``doc`` authors (ADR 0100), in lane order."""
    tools: dict[str, Any] = {}
    for lane in capabilities.authored_lanes(doc):
        tools.update(LANE_TOOLS[lane])
    return tools


def register(ctx: Any) -> None:
    """Register the tools of each job lane this seat authors (ADR 0100): a lane is
    authored when a persona enables its skill. A seat that authors no lane, or
    whose config will not read, registers none. All require the broker socket. The document fence
    (``document_fence``) is registered on every seat: it acts only on one that hands requests over."""
    ctx.register_hook("pre_tool_call", document_fence.on_pre_tool_call)
    doc = seat_doc.live_doc()
    if doc is None:
        logger.info("hermes-smd-lanes: customer.yaml unreadable; no lane tools")
        return
    lanes = capabilities.authored_lanes(doc)
    tools = demand.for_seat(drafting.for_seat(tools_for(doc)))
    for name, (description, schema, handler) in tools.items():
        register_wrapped_tool(
            ctx,
            name=name,
            toolset="lanes",
            schema=schema,
            handler=handler,
            requires_env=["SMD_WORKSPACE_BROKER_SOCKET"],
            description=description,
            emoji="",
        )
    logger.info(
        "hermes-smd-lanes registered %d tools for authored lanes: %s",
        len(tools),
        ", ".join(lanes) or "none",
    )
