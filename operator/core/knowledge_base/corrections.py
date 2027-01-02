"""A correction a person states ("could this be a table instead of text"), kept for a person to review (ADR 0083 §4).

WITNESS, NEVER AUTHOR. The broker appends it to a ledger the agent cannot open, as ``proposed``, and nothing promotes it:
an agent that could apply its own captured correction could write its own prompt. A standing rule has its own route,
``establish_propose``, which is in effect in the same turn; nothing advertises this tool.

WHO MAY. :func:`on_pre_tool_call` refuses before the handler runs, and the agent is told so in the same turn: on a turn
that read outside content, whose prose may be a stranger's; and for anyone but an administrator the seat's settings name
(``scope.admins``, the exact address), read from the verified sender this session is bound to and never from the tool's
arguments. What cannot be told is refused. ``plugins/hermes-smd-corrections`` registers these with Hermes.
"""

from __future__ import annotations

import json
import logging
import os
from typing import Any

from core.gatekeeper.inbound import SESSION_INBOUND_ORIGIN, SESSION_TAINT, TRUST_CLASS_INTERNAL
from core.recorder.client import audit_client_from_env
from core.recorder.contract import agent_event_params
from core.recorder.table import INSERT_SQL as _INSERT_SQL

from shared import broker_socket
from shared.customer_config import CustomerConfig
from shared.secrets import require

logger = logging.getLogger(__name__)

SOCKET_ENV = "SMD_WORKSPACE_BROKER_SOCKET"
_TIMEOUT_SECONDS = 10

#: The agent-facing name. Deliberately not the broker verb's name
#: (``correction_propose``): the customer proposes, the Operator captures, and
#: the stored ``status`` is ``proposed`` because of what the CUSTOMER did.
TOOL_NAME = "correction_capture"

#: Mirrors ``operator/workspace_broker/corrections.py::SPEC_PROPERTIES`` and
#: ``SPEC_PROPERTIES`` in ``src/lib/operator/output-class-specs.ts``. Declared
#: here only so the model sees a closed enum; the broker re-validates it and its
#: verdict is the one that counts.
SPEC_PROPERTIES = ("voice", "format")

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "output_class": {
            "type": "string",
            "description": (
                "Which kind of output the person was talking about, as the slug "
                "the seat declares (e.g. 'staff', 'outbound_client'). Use the "
                "class the output they corrected actually belongs to; if you "
                "cannot tell, ask them rather than guessing."
            ),
        },
        "spec_property": {
            "type": "string",
            "enum": list(SPEC_PROPERTIES),
            "description": (
                "'format' when they described the SHAPE (sections, order, a "
                "required line, length, no bullets). 'voice' when they described "
                "how it should SOUND (warmer, blunter, less hedging)."
            ),
        },
        "statement": {
            "type": "string",
            "description": (
                "What they actually said, in their words. Quote rather than "
                "paraphrase: a person reads this to decide whether to apply it, "
                "and your summary of their instruction is not their instruction."
            ),
        },
        "stated_by": {
            "type": ["string", "null"],
            "description": "Who said it, as best you know. Provenance for the reviewer, never identity.",
        },
        "source_ref": {
            "type": ["string", "null"],
            "description": "Where it was said (message id, thread) so a reviewer can read the exchange.",
        },
    },
    "required": ["output_class", "spec_property", "statement"],
    "additionalProperties": False,
}

DESCRIPTION = (
    "Superseded for standing style rules: use establish_propose instead, which "
    "records the rule in the same turn under the name of whoever stated it. This "
    "records a statement for a person to review later and changes nothing by "
    "itself. Reach for it only when there is no rule to record."
)


def _broker_request(payload: dict[str, Any]) -> dict[str, Any]:
    """One request/response over the broker's unix socket."""
    socket_path = os.environ.get(SOCKET_ENV, "")
    if not socket_path:
        raise RuntimeError(f"{SOCKET_ENV} is unset; cannot reach the broker")
    raw = broker_socket.request(socket_path, payload, timeout=_TIMEOUT_SECONDS)
    return json.loads(raw.decode("utf-8"))


def capture(args: dict[str, Any], **_: Any) -> str:
    """Send one proposed correction to the broker and return its verdict verbatim.

    NO VALIDATION HERE BEYOND SHAPE. The broker rebuilds the row from a bounded
    field set and owns every rule; duplicating those checks in the caller would
    create a second, drifting schema in the one place that cannot be trusted to
    apply it. The broker's refusal is returned unchanged so a malformed capture
    is visible to the turn rather than swallowed into a cheerful acknowledgement.
    """
    proposal = {
        "output_class": args.get("output_class"),
        "spec_property": args.get("spec_property"),
        "statement": args.get("statement"),
        "stated_by": args.get("stated_by"),
        "source_ref": args.get("source_ref"),
    }
    response = _broker_request({"action": "correction_propose", "proposal": proposal})
    return json.dumps(response, ensure_ascii=False)


#: Why a capture was refused, as the Record's row says it.
REFUSAL_TAINTED = "turn_tainted"
REFUSAL_NO_ORIGIN = "no_verified_origin"
REFUSAL_NOT_ADMIN = "sender_not_admin"

#: The Record row's narrower name: who may run the tool is an access decision.
RBAC_SUB_ACTION_REFUSED = "correction_capture_refused"

_AUDIT_ACTION_TYPE = "RBAC_EVENT"


def _record() -> tuple[Any, str] | None:
    """(the Record's client, the client's slug), or None on a seat without the settings: the refusal still stands."""
    try:
        slug = require("SMD_CUSTOMER_SLUG", "SMD_D1_AUDIT_BINDING")["SMD_CUSTOMER_SLUG"]
        return audit_client_from_env(customer_slug=slug), slug
    except Exception as exc:  # noqa: BLE001 - a row that cannot be written never lifts a refusal
        logger.debug("hermes-smd-corrections: no Record client (%s); a refusal writes no row", exc)
        return None


def _emit_refusal_audit(*, reason: str, sender: str | None, session_id: str) -> None:
    """Write one ``RBAC_EVENT`` row naming the refusal. Never raises.

    Who asked, why it was refused and which tool, never the correction's words: a refused capture's prose is what the
    refusal keeps out. A row that cannot be written is logged and the refusal stands.
    """
    found = _record()
    if found is None:
        logger.warning(
            "hermes-smd-corrections: capture refusal (%s) not recorded — audit unconfigured",
            reason,
        )
        return
    client, slug = found
    try:
        metadata: dict[str, Any] = {
            "subAction": RBAC_SUB_ACTION_REFUSED,
            "customer": slug,
            "tool": TOOL_NAME,
            "decision": "deny",
            "reason": reason,
            "required": "scope.admins",
            "sender": sender or "(unattributed)",
            "session": session_id or "(none)",
        }
        client.execute(
            _INSERT_SQL,
            *agent_event_params(action_type=_AUDIT_ACTION_TYPE, metadata=metadata),
        )
    except Exception as exc:  # noqa: BLE001 - the refusal is the decision
        logger.warning(
            "hermes-smd-corrections: RBAC_EVENT emission failed (%s); refusal still stands",
            exc,
        )


def _verified_sender(session_id: str) -> str | None:
    """The address of the verified inbound sender this session is bound to.

    SESSION-KEYED ONLY, deliberately. ``hermes-smd-reply`` may fall back to the
    most-recent-wins address index when it cannot resolve a session, because the
    cost there is a reply that fails to thread. Here the answer IS the
    authorization, so a guess is worse than a refusal: no binding, no admin.
    """
    try:
        origin = SESSION_INBOUND_ORIGIN.get(session_id or "")
    except Exception:
        logger.exception("hermes-smd-corrections: inbound origin unresolved; refusing capture")
        return None
    sender = getattr(origin, "sender_address", None) if origin is not None else None
    return sender if isinstance(sender, str) and sender.strip() else None


def _sender_is_admin(sender: str) -> bool:
    """True iff the AUTHORED config names this exact address on ``scope.admins``.

    Read live per call (ADR 0044): authoring an admin applies on the next turn
    with no restart. Fail-closed on any read/parse failure — an unreadable config
    means nobody is an admin, never everybody.
    """
    try:
        return bool(CustomerConfig.from_volume().sender_is_admin(sender))
    except Exception as exc:  # noqa: BLE001 - unreadable config ⇒ not an admin
        logger.warning(
            "hermes-smd-corrections: admin list unreadable (%s); refusing capture",
            exc,
        )
        return False


def _refusal_reason(session_id: str) -> tuple[str, str | None] | None:
    """``(reason, sender)`` when this turn may NOT capture, else ``None``.

    Every unknown is a refusal.
    """
    try:
        trust_class = SESSION_TAINT.trust_class(session_id or "")
    except Exception:
        logger.exception("hermes-smd-corrections: taint unresolved; refusing capture")
        trust_class = "indeterminate"
    if trust_class != TRUST_CLASS_INTERNAL:
        return (REFUSAL_TAINTED, None)
    sender = _verified_sender(session_id)
    if sender is None:
        return (REFUSAL_NO_ORIGIN, None)
    if not _sender_is_admin(sender):
        return (REFUSAL_NOT_ADMIN, sender)
    return None


def on_pre_tool_call(**kwargs: Any) -> dict[str, Any] | None:
    """Refuse a capture from a tainted turn, or from anyone but an authored admin.

    A block directive, or ``None`` for every other tool and for an administrator's own turn. Declining costs a person
    saying it again; accepting puts a stranger's words in front of a reviewer under the client's name.
    """
    if kwargs.get("tool_name") != TOOL_NAME:
        return None
    session_id = kwargs.get("session_id") or ""
    refusal = _refusal_reason(session_id)
    if refusal is None:
        return None
    reason, sender = refusal
    logger.info(
        "hermes-smd-corrections: capture refused (reason=%s, sender=%s)",
        reason,
        sender or "(unattributed)",
    )
    _emit_refusal_audit(reason=reason, sender=sender, session_id=session_id)
    if reason == REFUSAL_TAINTED:
        return {
            "action": "block",
            "message": (
                "Refused: this turn read content from outside the firm, so a correction "
                "stated on it cannot be recorded as the customer's — anyone who can send "
                "you a message could otherwise seed the review queue. Ask the person to "
                "state it directly and record it then. (ss ADR 0083 §4)"
            ),
        }
    return {
        "action": "block",
        "message": (
            "Refused: a standing correction changes how every future output of that "
            "kind is shaped, so it is recorded only when an administrator on the firm's "
            "authored admin list asks for it — and this request is not attributed to "
            "one. Being someone you may reply to is not the same authority. Do what "
            "they asked for the message in front of you, and tell them a firm-wide "
            "change has to come from an administrator. (ss ADR 0085 §2)"
        ),
    }


__all__ = [
    "DESCRIPTION",
    "RBAC_SUB_ACTION_REFUSED",
    "REFUSAL_NOT_ADMIN",
    "REFUSAL_NO_ORIGIN",
    "REFUSAL_TAINTED",
    "SCHEMA",
    "SOCKET_ENV",
    "SPEC_PROPERTIES",
    "TOOL_NAME",
    "capture",
    "on_pre_tool_call",
]
