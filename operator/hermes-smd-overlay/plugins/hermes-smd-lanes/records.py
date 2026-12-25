"""The agent-facing tool for a request for papers from a matter's file (ADR 0102).

A staff member emails the Operator for documents from a matter's file, named
or by kind (2026-11-24: "every parent statement in the file, attached"). The turn
does not find, read, cut or attach anything: it submits the request. The broker
passes it to the firm's workspace (workspace_broker/job_intake.py) and the turn
says nothing about it (``demand.handed``, every lane's one reader of that answer):
the first thing the asker gets is the reply with the papers.

A request the broker could not pass on is SMD's to answer: the broker records it
for SMD (``workspace_broker/records_verbs.py``, code :data:`WITH_SMD`) and the turn
says nothing about it either. When that record could not be made (``smd_told`` is not true)
nobody has the request, so the turn relays a refusal, as for any submit that failed.

WHO ASKED IS NEVER THE MODEL'S TO SAY: ``requester``,
``message_ref`` and ``request_text`` are filled HERE from the turn's verified
inbound origin; the schema has no field for any of them. ``request_text`` is
``origin.reply_text``, the sender's OWN words: on a Graph seat the poller cuts
the body above its quoted history (``shared.reply_text.strip_quoted_reply``,
called in ``shared.msgraph_client``; not Graph ``uniqueBody``), so a request
quoted under someone's "please see below" submits only "please see below". A
forward (``Fwd:`` / ``FW:`` subject) submits nothing at all: the person sending
it did not write what is below it.
"""

from __future__ import annotations

import json
import re
from typing import Any

from shared.jobs_client import JobsBrokerClient, JobsBrokerError

from .demand import STRING, _origin, _schema, handed

MAX_MATTER_CHARS = 60
#: The broker's limit on the request's subject (workspace_broker.records_verbs.MAX_SUBJECT).
MAX_SUBJECT_CHARS = 998
#: The broker's code for a request it recorded for SMD (workspace_broker.records_verbs.WITH_SMD).
WITH_SMD = "with_smd"
#: A Smokeball matter id. The tool takes the matter NUMBER the colleague wrote,
#: and the workspace finds the matter from it.
_UUID = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$", re.IGNORECASE)
#: A subject that marks a forward (the person sending it did not write what is below).
_FORWARD = re.compile(r"^\s*(?:fwd?|fw)\s*:", re.IGNORECASE)


def _refuse(reason: str) -> str:
    return json.dumps({"accepted": False, "reason": reason}, ensure_ascii=False)


def records_job_submit(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    origin = _origin(session_id)
    if origin is None or not origin.sender_address:
        return _refuse(
            "a records request is submitted only from the turn of the email that asked for it; this "
            "turn was not opened by one, so nothing was started"
        )
    if not origin.message_id:
        return _refuse(
            "the request email's id is not available on this turn, so the reply could not find "
            "its thread; nothing was started"
        )
    if _FORWARD.match(origin.subject or ""):
        return _refuse(
            "this email forwards someone else's request; a records request is submitted only from "
            "the asker's own email, so nothing was started"
        )
    if not (origin.reply_text or "").strip():
        return _refuse(
            "the request email's own words could not be read on this turn, and they are the "
            "request; nothing was started"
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
            f"Smokeball id), at most {MAX_MATTER_CHARS} characters; nothing was started"
        )
    envelope: dict[str, Any] = {
        "trigger": "request",
        "requester": origin.sender_address,
        "message_ref": origin.message_id,
        # The RFC id the request index and the workspace's row key a request on; "" when
        # the seam did not say.
        "internet_message_id": origin.internet_message_id or "",
        "request_text": origin.reply_text,
        # The email's own subject, from the same verified origin. Cut to the broker's limit.
        "subject": (origin.subject or "")[:MAX_SUBJECT_CHARS],
    }
    if matter:
        # The broker's key is matter_id; it takes a number as written.
        envelope["matter_id"] = " ".join(matter.split())
    try:
        resp = JobsBrokerClient().records_submit(envelope)
    except JobsBrokerError as exc:
        return _refuse(f"the request could not be submitted: {exc}")
    passed = handed(resp, origin)
    if passed is not None:
        return passed
    if resp.get("code") == WITH_SMD and resp.get("smd_told") is True:
        return json.dumps(
            {
                "accepted": False,
                "reason": WITH_SMD,
                "say": "none",
                "instruction": (
                    "Say nothing about this request in your reply: do not acknowledge it, refuse it "
                    "or explain it. Answer anything else the email asked."
                ),
            },
            ensure_ascii=False,
        )
    return _refuse(
        str(resp.get("reason") or "") or "the request was not taken; nothing was started"
    )


TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "records_job_submit": (
        "Submit a matter-records request for the person whose email opened this turn: any ask for "
        "documents from one matter's file, named or by kind (every parent statement, all the "
        "adjuster's emails), PDFs or saved emails. Never search, list, read or name the matter's "
        "files in the turn, and never find, read, cut, attach or describe records in the turn: "
        "the request goes to the firm's own workspace, which finds the records and sends them in "
        "this thread. Pass the matter number exactly as the email writes it (matter_number) when "
        "it gives one, and nothing when it does not; never a Smokeball id, and look nothing up. "
        "Who asked, the email's id and its words are taken from the email itself, never from you. "
        'When it answers with "say": "none", say nothing about that request and answer the rest of '
        "the email. Any other answer is a reason to relay as it comes back.",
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


__all__ = ["TOOLS", "WITH_SMD", "records_job_submit"]
