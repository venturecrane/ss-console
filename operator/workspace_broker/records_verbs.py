"""The ``records_job_submit`` broker verb: a staff member asked by email for papers from one matter's file.

It checks who may ask and hands the request to the firm's workspace, whose roles find the papers and send them in
their one reply (``job_intake``, ADR 0102). There is no records job, queue or ledger on the seat (deleted
2026-12-25). Gateway only: the envelope is written by the overlay from the turn's verified inbound.

THE CHECKS, in order: the envelope's exact keys; the skill LISTED, ENABLED and its initiation allowing a request;
THE RECIPIENTS RULE (not the Named Administrator list): the requester, lower-cased, is an exact address or at a
``@domain`` in ``matter_file_delivery.recipients``, read live from the seat's customer.yaml, the same list a files
reply may go to. Each refusal is a sentence the turn relays.

NOT HANDED OVER (the seat's switch is off, the email has no RFC id, or its row could not be opened): there is no
other route, so SMD owes the request. One item is recorded for it (``records_owed.owe``), once per email, and
the turn says nothing.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from . import job_intake, records_owed, seat_config
from .broker_context import BrokerContext
from .litigation_intake import initiation_allows

VERBS = ("records_job_submit",)
SKILL_NAME = "matter-records"
CONFIG_BLOCK = "matter_file_delivery"
#: The answer's code when the request was not handed to the workspace: SMD has it, and the turn says nothing.
WITH_SMD = "with_smd"
NOT_ENABLED = "matter records requests are not enabled on this seat; nothing was started"
NOT_BY_REQUEST = "matter records requests are not switched on by request for this seat; nothing was started"
NOT_STAFF = "records requests come from the firm's staff addresses; nothing was started"

MAX_REQUEST_TEXT = 20_000
MAX_SUBJECT = 998
REQUIRED = frozenset({"trigger", "requester", "message_ref", "request_text"})
#: ``ack`` is what an overlay from before 2026-12-25 still sends; it is accepted and read by nothing.
OPTIONAL = frozenset({"matter_id", "internet_message_id", "subject", "ack"})
_UUID = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[A-Za-z]{2,}$")
_NUMBER = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 ._/-]{0,63}$")
#: An internetMessageId (``<x@y>``) or a Graph message id (base64url-ish).
_MESSAGE_ID = re.compile(r"^(<?[^\s<>]{3,500}@[^\s<>]{1,250}>?|[A-Za-z0-9+/=_.-]{16,512})$")
_RFC_ID = re.compile(r"^<?[^\s<>]{3,500}@[^\s<>]{1,250}>?$")


class EnvelopeError(ValueError):
    """An envelope the submit will not take. The message names the field."""


def _checked(field: str, value: Any, ok: bool, what: str) -> str:
    if not (isinstance(value, str) and ok):
        raise EnvelopeError(f"{field} must be {what}")
    return value


def validate_envelope(req: Any) -> dict[str, str]:
    """The request's sender, email ids and matter, normalized, or :class:`EnvelopeError`."""
    if not isinstance(req, dict) or not (REQUIRED <= set(req) <= REQUIRED | OPTIONAL):
        raise EnvelopeError(f"a records envelope carries exactly {sorted(REQUIRED)}, and optionally {sorted(OPTIONAL)}")
    if req["trigger"] != "request":
        raise EnvelopeError("a records request's trigger is request")
    who, ref, text = (str(req[k] or "") for k in ("requester", "message_ref", "request_text"))
    rfc, matter, subject = (str(req.get(k) or "") for k in ("internet_message_id", "matter_id", "subject"))
    _checked("requester", req["requester"], bool(_EMAIL.match(who.strip())), "the requester's email address")
    _checked("message_ref", req["message_ref"], bool(_MESSAGE_ID.match(ref)), "the request email's message id")
    fits = bool(text.strip()) and len(text) <= MAX_REQUEST_TEXT
    _checked("request_text", req["request_text"], fits, f"the sender's own words, 1 to {MAX_REQUEST_TEXT} characters")
    _checked("internet_message_id", rfc, not rfc or bool(_RFC_ID.match(rfc)), "the request email's internetMessageId")
    named = not matter or bool(_UUID.match(matter) or _NUMBER.match(matter.strip()))
    _checked("matter_id", matter, named, "the matter's id or number")
    _checked("subject", subject, len(subject) <= MAX_SUBJECT, f"at most {MAX_SUBJECT} characters")
    return {"requester": who.strip().lower(), "message_ref": ref, "rfc": rfc, "matter": " ".join(matter.split())}


def _load(path: str | Path) -> dict[str, Any]:
    doc = seat_config.load(Path(path), encoding="utf-8", on_missing="raise")
    return doc if isinstance(doc, dict) else {}


def skill_entry(path: str | Path) -> dict[str, Any] | None:
    """The skill's entry, or None unless the seat LISTS it and does not
    disable it. Omission is refusal (ADR 0035)."""
    try:
        doc = _load(path)
    except Exception:  # noqa: BLE001 - an unreadable seat config enables nothing
        return None
    for persona in doc.get("personas") or []:
        for skill in (persona or {}).get("skills") or []:
            if isinstance(skill, dict) and skill.get("name") == SKILL_NAME:
                return None if skill.get("enabled") is False else skill
    return None


def staff_list(doc: Any) -> tuple[frozenset[str], frozenset[str]]:
    """``matter_file_delivery.recipients`` as (exact addresses, domains).
    Copied from the overlay's ``shared.matter_file_reply.staff_list`` (the broker
    cannot import the overlay); ``test_records_verbs`` pins the two read alike."""
    block = doc.get(CONFIG_BLOCK) if isinstance(doc, dict) else None
    raw = block.get("recipients") if isinstance(block, dict) else None
    exact: set[str] = set()
    domains: set[str] = set()
    for entry in raw if isinstance(raw, list) else []:
        text = str(entry or "").strip().lower()
        if text.startswith("@") and "." in text:
            domains.add(text[1:])
        elif "@" in text:
            exact.add(text)
    return frozenset(exact), frozenset(domains)


def is_staff(path: str | Path, address: str) -> bool:
    try:
        exact, domains = staff_list(_load(path))
    except Exception:  # noqa: BLE001 - unreadable authorizes nobody
        return False
    addr = str(address or "").strip().lower()
    return addr in exact or (addr.count("@") == 1 and addr.rsplit("@", 1)[1] in domains)


def _refusal(customer_yaml: str, requester: str) -> str:
    """Why this request is not taken, as the sentence to relay, or ""."""
    entry = skill_entry(customer_yaml)
    if entry is None:
        return NOT_ENABLED
    if not initiation_allows(entry, "request"):
        return NOT_BY_REQUEST
    return "" if is_staff(customer_yaml, requester) else NOT_STAFF


def records_dispatch(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    if action not in VERBS:
        raise ValueError(f"unsupported records action: {action}")
    try:
        env = validate_envelope(request.get("envelope"))
    except EnvelopeError as exc:
        return {"ok": True, "accepted": False, "reason": str(exc)}
    refused = _refusal(str(broker.customer_path), env["requester"])
    if refused:
        return {"ok": True, "accepted": False, "reason": refused}
    job_intake.at_create()  # every check passed: the request goes to the firm's workspace here
    append = broker.ledger.append if broker.ledger is not None else None
    told = records_owed.owe(broker.audit_db_path, append, env["rfc"], env["message_ref"], env["matter"])
    return {"ok": True, "accepted": False, "code": WITH_SMD, "smd_told": told}


__all__ = ["VERBS", "WITH_SMD", "EnvelopeError", "records_dispatch", "staff_list", "validate_envelope"]
