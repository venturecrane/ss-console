"""A litigation task's envelope: what the broker resolves a request to, checked, and the task file it becomes.

THE QUEUE FILE (``<queue>/<task_id>.json``) is the runner's input, exactly::

    {"kind": "litigation", "job_id", "trigger", "requester", "message_ref",
     "request_text", "scope", "file_to_matter_id", "file_to_matter_number",
     "folder_name"}

with ``scope`` one of ``{"all": true}``; staff id lists (the broker queues
them only when attorneys AND paralegals are named: the responsible attorney
and a Person Assisting must each match; root may queue one side alone); or
``{"people": {"names": [...], "requester": <email or null>}}``: every matter
the named people (and, for "my cases", the requester, found by email) hold any
staff role on, resolved by the runner against Smokeball's staff list.
"""

from __future__ import annotations

import hashlib
import json
import re
from typing import Any

from .litigation_report import REPORT_KEYS, EnvelopeError, report_keys
from .litigation_scope import normalize, scope_key

TRIGGERS = ("request", "scheduled")
KIND = "litigation"
MAX_REQUEST_TEXT = 20_000

_UUID = re.compile(r"^[0-9a-fA-F-]{32,40}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
_MATTER_NUMBER = re.compile(r"^[A-Za-z0-9 ._-]{1,64}$")
_MESSAGE_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")
_SCHEDULED_REF = re.compile(r"^scheduled:\d{4}-\d{2}-\d{2}$")
_FOLDER = re.compile(r"^[A-Za-z0-9 ._()-]{1,80}$")


def approved(spec: dict[str, Any] | None) -> dict[str, Any] | None:
    """The list a reassignment's yes approved; None on the run that makes the list, and on every other report."""
    return (spec or {}).get("approved")


def digest(obj: Any) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def validate_envelope(req: Any) -> dict[str, Any]:
    """The RESOLVED envelope (the broker's, after requester fill-in and
    attorney resolution), normalized, or ``EnvelopeError``."""
    keys = {
        "trigger",
        "requester",
        "message_ref",
        "request_text",
        "scope",
        "file_to_matter_id",
        "file_to_matter_number",
        "folder_name",
    }
    if not isinstance(req, dict) or set(req) - REPORT_KEYS != keys:
        raise EnvelopeError(f"a litigation envelope carries exactly {sorted(keys)}, plus a report's own keys")
    extra = report_keys(req)
    trigger = req["trigger"]
    if trigger not in TRIGGERS:
        raise EnvelopeError(f"trigger must be one of {list(TRIGGERS)}")
    who = req["requester"]
    if not (isinstance(who, str) and _EMAIL.match(who)):
        raise EnvelopeError("requester must be the requester's email address")
    ref = req["message_ref"]
    pattern = _SCHEDULED_REF if trigger == "scheduled" else _MESSAGE_ID
    if not (isinstance(ref, str) and pattern.match(ref)):
        raise EnvelopeError(
            "message_ref must be scheduled:<YYYY-MM-DD>"
            if trigger == "scheduled"
            else "message_ref must be the request email's internetMessageId"
        )
    text = req["request_text"]
    if not (isinstance(text, str) and text.strip() and len(text) <= MAX_REQUEST_TEXT):
        raise EnvelopeError(f"request_text must be the request verbatim, 1 to {MAX_REQUEST_TEXT} characters")
    mid, number = req["file_to_matter_id"], req["file_to_matter_number"]
    if not (isinstance(mid, str) and _UUID.match(mid)):
        raise EnvelopeError("file_to_matter_id must be the library matter's id")
    if not (isinstance(number, str) and _MATTER_NUMBER.match(number)):
        raise EnvelopeError("file_to_matter_number must be the library matter number")
    folder = req["folder_name"]
    if not (isinstance(folder, str) and _FOLDER.match(folder.strip())):
        raise EnvelopeError("folder_name must be the authored folder name")
    return {
        "trigger": trigger,
        "requester": who.strip().lower(),
        "message_ref": ref,
        "request_text": text,
        "scope": normalize(req["scope"]),
        "file_to_matter_id": mid.strip().lower(),
        "file_to_matter_number": number,
        "folder_name": folder.strip(),
        **extra,
    }


def key_of(env: dict[str, Any]) -> str:
    return scope_key({**env["scope"], **({"report": env["report"]} if env.get("report") else {})})


def queue_record(env: dict[str, Any], task_id: str) -> dict[str, Any]:
    """The runner's task file, from a validated envelope. Exactly these keys."""
    return {"kind": KIND, "task_id": task_id, **env}


__all__ = [
    "KIND",
    "MAX_REQUEST_TEXT",
    "TRIGGERS",
    "approved",
    "digest",
    "key_of",
    "queue_record",
    "validate_envelope",
]
