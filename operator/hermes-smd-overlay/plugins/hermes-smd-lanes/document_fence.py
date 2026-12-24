"""On a seat that hands requests over, the seat's own email turn cannot make the document.

The gap (2026-12-23). On a seat whose ``lane-proofs.yaml`` hands a firm person's job requests to the firm's
workspace (:func:`shared.lane_proofs.hands_over_requests`), the request is handed over only when the model calls a
lane's submit (``workspace_broker/job_intake.py``). Nothing stopped the same email turn from writing the document
itself instead: ``render_docx_draft`` is registered on every seat and any drafting skill the seat enables tells the
model to call it. The firm then got a document made outside the workspace, by a turn with none of its checks.

The rule. In an email turn on such a seat, a tool call whose arguments carry a whole document the model wrote is
refused, and the refusal names the submit. Which calls carry one is the TOOL'S OWN DECLARATION
(``shared.tool_documents``: a connector tool's ``manifest.toml`` ``tool_documents``, an overlay tool's entry there),
never a list of argument names: every registered tool that takes free text declares the argument carrying the whole
document it makes, or that it makes none, and a new tool fails CI until it does. A tool no repo surface declares (a
vendored server, a Hermes built-in) carries one when its text runs to about a page. Everything else stays open: the
reply itself, filing or copying a file a tool fetched, a firm form filled from the firm's own words, a matter note,
the record stores, an SMD note, and every submit.

THE REPLY AFTER A REFUSAL (review of #4867). The refused turn could still paste the draft into its email. So the
refusal also binds this email's reply (``shared.turn_says.ONLY_ENTRY``, read by the relay's step 5a): it may be only
the fixed sentences this turn's tools returned (a submit's ``say``), or, when there are none, exactly the promise
(``reply_could_not.LOOK_INTO``), with nothing else; anything else is held and redrafted, and after the redraft cap
nothing is sent, which leaves the email to the seat's NO REPLY hand-over. A promise is sent only with its hand-over
written (the broker's ``promise_owed``), so the email is never left unanswered. A turn with no refusal is untouched:
its reply, short or long, is read as before.

Not refused: a turn no email opened (a job segment, a cron or wake turn, a call with no session, which is how root
and SMD's own tools reach the connector), and every turn on a seat that does not hand requests over.

Cost. ``pre_tool_call`` is in Hermes's fail-closed timeout set (``docs/hook-surface.md``), so nothing slow runs in
it: a call with none of the arguments returns at once, and only one that carries one reads the switch, a local file
on the seat's volume (``$SMD_LANE_PROOFS_DIR``/``lane-proofs.yaml``, the file every lane reader reads), and the
turn's email id, an in-process register. No broker call, no network.
"""

from __future__ import annotations

import logging
from typing import Any

from shared import inbound, lane_proofs, tool_documents, turn_says

logger = logging.getLogger(__name__)

REFUSAL = (
    "Nothing was made or filed. On this seat the firm's workspace makes documents, not this email's turn. Submit "
    "this email's request with its lane's submit (drafting_job_submit for a litigation document; leave "
    "document_class out when none of its classes fits) and follow the answer's say. If no submit fits, reply only "
    '"Let me look into that. I\'ll reply in this thread." Send nothing else for this email.'
)


def _bind_reply(session_id: Any) -> bool:
    """Bind this email's reply to the fixed sentences or the promise (module docstring). True when bound."""
    sid = inbound.turn_session(session_id)
    email_id = inbound.turn_email_id(session_id)
    return bool(sid and email_id) and turn_says.note(sid, email_id, turn_says.ONLY_ENTRY)


def on_pre_tool_call(**kwargs: Any) -> dict[str, Any] | None:
    """Refuse a document the seat's own email turn wrote, on a seat that hands requests over (module docstring)."""
    tool_name = str(kwargs.get("tool_name") or "")
    if not tool_documents.carries_document(tool_name, kwargs.get("args")):
        return None
    if not lane_proofs.hands_over_requests():  # never raises; unreadable is "not switched"
        return None
    try:
        email_turn = bool(inbound.turn_email_id(kwargs.get("session_id")))
    except Exception:  # noqa: BLE001 - a switched seat that cannot tell the turn refuses the document
        logger.exception(
            "hermes-smd-lanes: document fence could not read the turn; refusing %s", tool_name
        )
        return {"action": "block", "message": REFUSAL}
    if not email_turn:
        return None
    try:
        bound = _bind_reply(kwargs.get("session_id"))
    except Exception:  # noqa: BLE001 - the refusal stands whether or not the reply could be bound
        bound = False
    logger.info(
        "hermes-smd-lanes: refused %s, a document made in an email turn on a seat that hands over (reply bound: %s)",
        tool_name,
        bound,
    )
    return {"action": "block", "message": REFUSAL}


__all__ = ["REFUSAL", "on_pre_tool_call"]
