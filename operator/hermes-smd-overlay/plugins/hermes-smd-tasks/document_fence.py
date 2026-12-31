"""On a seat that hands requests over, the seat's own email turn cannot make the document.

The gap (2026-12-23). On a seat whose ``lane-proofs.yaml`` hands a firm person's task requests to the firm's
workspace (:func:`shared.work_kind_proofs.hands_over_requests`), the request is handed only when the model calls a
kind's submit (``workspace_broker/task_intake.py``). Nothing stopped the same email turn from writing the document
itself instead: ``render_docx_draft`` is registered on every seat and any drafting skill the seat enables tells the
model to call it. The firm then got a document made outside the workspace, by a turn with none of its checks.

The rule. In an email turn on such a seat, a tool call whose arguments carry a whole document the model wrote is
refused, and the refusal names the submit. The test is the ARGUMENT, never a tool or document name: a Word draft's
``draft_markdown``, a template's ``skeleton_markdown``, a workbook's ``sheets``, a text file's ``content_text``
(the arguments ``hermes-smd-trust``'s ``outbound._DRAFT_SCAN_KEYS`` already reads as whole documents). Everything
else stays open: the reply itself (``body``/``text``), filing or copying a file a tool fetched (``content_base64``,
``download_url``, ``file_ids``), a firm form filled from the firm's own words (``render_firm_form_letter``), a
matter note, the record stores, an SMD note, and every submit. After the refusal the model can still submit the
request or send the promise, and the promise is sent only with its handed request written (the broker's
``promise_owed``), so the email is never left unanswered.

Not refused: a turn no email opened (a cron or wake turn, a call with no session, which is how root
and SMD's own tools reach the connector), and every turn on a seat that does not hand requests over.

Cost. ``pre_tool_call`` is in Hermes's fail-closed timeout set (``docs/hook-surface.md``), so nothing slow runs in
it: a call with none of the arguments returns at once, and only one that carries one reads the switch, a local file
on the seat's volume (``$SMD_KIND_PROOFS_DIR``/``lane-proofs.yaml``, the file every kind of work reader reads), and the
turn's email id, an in-process register. No broker call, no network.
"""

from __future__ import annotations

import logging
from typing import Any

from shared import inbound, work_kind_proofs

logger = logging.getLogger(__name__)

#: The arguments that carry a whole document the model wrote. A non-empty value is a document; an empty or absent
#: one is not.
DOCUMENT_ARGS: tuple[str, ...] = ("draft_markdown", "skeleton_markdown", "sheets", "content_text")

REFUSAL = (
    "Nothing was made or filed. On this seat the firm's workspace makes documents, not this email's turn. Submit "
    "this email's request with its lane's submit (drafting_task_submit for a litigation document; leave "
    "document_class out when none of its classes fits) and follow the answer's say. If no submit fits, reply only "
    '"Let me look into that. I\'ll reply in this thread." Send nothing else for this email.'
)


def carries_document(args: Any) -> bool:
    """Whether a tool call's arguments carry a whole document the model wrote."""
    if not isinstance(args, dict):
        return False
    for key in DOCUMENT_ARGS:
        value = args.get(key)
        if isinstance(value, str) and value.strip():
            return True
        if isinstance(value, (list, dict)) and value:
            return True
    return False


def on_pre_tool_call(**kwargs: Any) -> dict[str, Any] | None:
    """Refuse a document the seat's own email turn wrote, on a seat that hands requests over (module docstring)."""
    if not carries_document(kwargs.get("args")):
        return None
    if not work_kind_proofs.hands_over_requests():  # never raises; unreadable is "not switched"
        return None
    tool_name = str(kwargs.get("tool_name") or "")
    try:
        email_turn = bool(inbound.turn_email_id(kwargs.get("session_id")))
    except Exception:  # noqa: BLE001 - a switched seat that cannot tell the turn refuses the document
        logger.exception(
            "hermes-smd-tasks: document fence could not read the turn; refusing %s", tool_name
        )
        return {"action": "block", "message": REFUSAL}
    if not email_turn:
        return None
    logger.info(
        "hermes-smd-tasks: refused %s, a document made in an email turn on a seat that hands over",
        tool_name,
    )
    return {"action": "block", "message": REFUSAL}


__all__ = ["DOCUMENT_ARGS", "REFUSAL", "carries_document", "on_pre_tool_call"]
