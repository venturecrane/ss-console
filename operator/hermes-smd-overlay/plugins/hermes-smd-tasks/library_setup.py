"""Agent-facing tool for "set up the document library" (or "refresh" it), and for
"set up our discovery responses" (any one kind the drafting task makes): the
drafting kind's second kind of task (ss-console library_setup_verbs.py).

WHO ASKED IS NEVER THE MODEL'S TO SAY. ``requested_by``, ``request_ref`` and
``request_text`` are filled HERE from the turn's verified inbound origin, as the
drafting tool fills them. The model gives only which kind and, for an attorney's
own file, the attorney's name as the request gives it: values code acts on. It gives
nothing of a choice: the email is read here, and the broker checks the reading.

THE ANSWER. ``live`` false: the seat's switch is off; the task only counts, and
the turn answers the request exactly as it does today. ``live`` true: ``say``
is the sentence to relay, as given; the task's own reply comes later, in code. A
refusal's ``reason`` is the broker's sentence, relayed as given. Every sentence
the firm reads comes from the broker (``library_setup_wording``), never this file.
"""

from __future__ import annotations

import json
import logging
from typing import Any

from core.gatekeeper import inbound_bodies

from shared import reply_reader
from shared.tasks_client import TasksBrokerClient, TasksBrokerError

from .demand import STRING, _origin, _refuse, _schema

logger = logging.getLogger(__name__)

#: ss-console library_setup_ledger.KINDS, in its order.
KINDS = ("discovery_set", "discovery_response", "mediation_brief", "memo", "depo_outline")
#: ss-console library_setup_ledger.LIBRARY: every kind at once.
LIBRARY = "library"


def library_setup_submit(args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    origin = _origin(session_id)
    if origin is None or not origin.sender_address or not origin.internet_message_id:
        return _refuse(
            "a setup is queued only from the turn of the email that asked for it; nothing was queued"
        )
    if not (origin.reply_text or "").strip():
        return _refuse(
            "the request email's own words could not be read on this turn; nothing was queued"
        )
    kind = str(args.get("kind") or "").strip()
    attorney = " ".join(str(args.get("attorney") or "").split()) or None
    envelope = {
        "kind": kind,
        "attorney": attorney,
        "requested_by": origin.sender_address,
        "request_ref": origin.internet_message_id,
        "request_text": origin.reply_text,
    }
    # What the request points at; the broker refuses words the email does not hold.
    for key in ("matter", "document"):
        value = " ".join(str(args.get(key) or "").split())
        if value:
            envelope[key] = value
    try:
        resp = TasksBrokerClient().library_setup_submit(envelope)
    except TasksBrokerError as exc:
        return _refuse(f"the request could not be queued: {exc}")
    if not resp.get("accepted"):
        out = {"accepted": False, "reason": resp.get("reason")}
        if resp.get("task_id"):
            out["task_id"] = resp["task_id"]
        return json.dumps(out, ensure_ascii=False)
    logger.info(
        "library_setup_submit: queued %s (live=%s)", resp.get("task_id"), bool(resp.get("live"))
    )
    out = {"accepted": True, "task_id": resp.get("task_id"), "live": bool(resp.get("live"))}
    if resp.get("live") and resp.get("say"):
        out["say"] = resp["say"]
    return json.dumps(out, ensure_ascii=False)


def _read(asked: list[dict[str, Any]], origin: Any) -> dict[str, Any]:
    """What the email that opened this turn answers to each open list, and its writer's own lines."""
    body = inbound_bodies.body_for(origin.message_id) or origin.reply_text or ""
    items = [{k: v for k, v in a.items() if k != "list"} for a in asked]
    reading = reply_reader.read(items, body, message_id=origin.message_id)
    answers = {
        a["id"]: {
            "answer": reading.answer(a["id"]),
            "said": reading.said(a["id"]).splitlines(),
            "list": a["list"],
        }
        for a in asked
    }
    return {"reply_text": "\n".join(reading.own), "answers": answers}


def library_setup_choose(_args: dict[str, Any], session_id: str = "", **_: Any) -> str:
    """The administrator's reply to the lists. The broker says which lists are open, the verified
    email is read against them (``shared.reply_reader``), and the broker checks and records it."""
    origin = _origin(session_id)
    if origin is None or not origin.sender_address or not origin.internet_message_id:
        return _refuse(
            "a choice is read only from the turn of the email that made it; nothing was made"
        )
    client = TasksBrokerClient()
    who = {"requested_by": origin.sender_address, "request_ref": origin.internet_message_id}
    try:
        resp = client.library_setup_choose(who)
        if resp.get("asked"):
            read = _read(resp["asked"], origin)
            resp = client.library_setup_choose({**who, **read})
    except TasksBrokerError as exc:
        return _refuse(f"the choice could not be recorded: {exc}")
    logger.info("library_setup_choose: queued %s (%s)", resp.get("job_ids"), resp.get("reason_key"))
    out = {"accepted": bool(resp.get("accepted")), "live": resp.get("live", True)}
    if out["accepted"]:
        out["task_id"] = resp.get("task_id")
    relayed = ("say", "reason", "point") if out["live"] else ()
    return json.dumps({**out, **{k: resp[k] for k in relayed if resp.get(k)}}, ensure_ascii=False)


TOOLS: dict[str, tuple[str, dict[str, Any], Any]] = {
    "library_setup_submit": (
        "A Named Administrator asked to set up or refresh the firm's document library (kind `library`, "
        'every kind at once; also part of "initialize yourself and set up for our firm"), or one kind '
        "of it (discovery sets, discovery responses, mediation briefs, memos, deposition outlines), for "
        "the firm or one attorney. This queues a task that reads the firm's own files across its matters "
        "and lists the best by file for each kind; it never runs in the turn. Who asked and the "
        "request's words are taken from the email itself, never from you. When `live` is false, answer "
        "the request exactly as you would have without this tool. When `live` is true, relay `say` as "
        "given and nothing else about the setup. A refusal's `reason` is relayed as given.",
        _schema(
            {
                "kind": {
                    "type": "string",
                    "enum": [*KINDS, LIBRARY],
                    "description": "Which kind of document the request asks to set up; `library` for the "
                    'whole document library ("set up the document library", "refresh the document '
                    'library").',
                },
                "attorney": {
                    **STRING,
                    "description": "Only when the request names one attorney's own documents: that "
                    "attorney's name exactly as the request gives it. Omit for the firm's own file.",
                },
                "matter": {
                    **STRING,
                    "description": "Only when the request points at the document on one matter for "
                    "one kind: that matter's number exactly as the request gives it.",
                },
                "document": {
                    **STRING,
                    "description": "Only when the request points at one document by its name for one "
                    "kind: the words of the name exactly as the request gives them.",
                },
            },
            ["kind"],
        ),
        library_setup_submit,
    ),
    "library_setup_choose": (
        "The email that opened this turn answers a list (or the document library's lists, one per kind) of "
        "the firm's own documents the Operator sent for setting up library files. Call it with nothing: the "
        "email itself is read against the lists that are open, and what it answers is recorded. When `live` "
        "is false, answer the email exactly as you would have without this tool. Otherwise relay `say` or "
        "`reason` as given. Each entry of `point` is a kind for which they named a document that is not on "
        "the list (`said` is their own words): call library_setup_submit for that `kind` and `attorney`, "
        "with the matter's number or the words of the document's name exactly as they wrote them, and relay "
        "its `say` too; when they gave neither, say that you could not tell which document they mean and "
        "that nothing was changed. With none of the three, the email did not answer a list: "
        "nothing was changed, so say nothing of a choice.",
        _schema({}),
        library_setup_choose,
    ),
}

__all__ = ["KINDS", "LIBRARY", "TOOLS", "library_setup_choose", "library_setup_submit"]
