"""The audit-ledger appenders: one pinned ``action_type`` per verb.

The broker's whole discipline on the append-only ledger is that a WRITING
verb pins exactly one ``action_type``, so a caller holding one verb cannot
forge another verb's row. Each function here is one such door. The peer gate
(who may call it) is declared on the verb table in ``verbs.py`` and enforced
there BEFORE any of these run; nothing below re-checks the caller.

Row provenance, per verb:

``suppressed_wake_append`` (ADR 0021 Stream B)
    The ONE verb reachable by cron pre_run children (agent uid, non-gateway
    PID) for the suppressed half of a gated wake. Locked to SUPPRESSED_WAKE.
``emitted_wake_append`` (ss-console #2253)
    The WAKE half of the same gate. The four gated cron skills wrote a row when
    they suppressed and nothing when they woke, so the one tick that mattered
    was the one tick with no row; on 2026-08-10 a fabricated escalation email
    was discoverable only by reading the mailbox. A SEPARATE verb rather than
    a widened suppressed_wake_append, so each still pins one action_type. The
    caller swallows this verb's failures (a wake is never gated on its own
    audit row), which is exactly why validation lives here and not there.
``webhook_suppressed_append`` (ss-console #1791)
    The webhook gate (overlay hermes-smd-webhook-gate) records
    WEBHOOK_SUPPRESSED for an excluded delivery, from the agent uid on a
    non-gateway PID, which the gateway-gated ``audit_append`` refuses.
``correction_propose`` (ss-console #2091, ADR 0083 §4)
    The Operator CAPTURES a correction a customer stated and never applies
    one. THE ROW IS REBUILT, NOT FORWARDED: ``build_correction_row`` reads a
    bounded field set off the request, so a field the caller invents is
    dropped rather than stored, and ``status`` is a broker-side constant.
    Nothing here reaches a spec; promotion is portal-side by a Named
    Administrator.
``smokeball_write_append`` (2026-09-26)
    Every write to a firm's Smokeball, recorded by the connector client
    before it is sent (intent) and after (result), by the Operator or by SMD
    directly; the client refuses a write whose intent row did not land.
    Locked to SMOKEBALL_WRITE, rebuilt from bounded fields, and an "operator"
    attribution is accepted only when the peer's parent is the gateway.
``hand_filing_none_append`` (2026-12-02)
    Root only: SMD records that a drafting task it stopped gets no hand filing,
    with a reason from a closed list. Locked to HAND_FILING_NONE and rebuilt
    from the task id and the reason only.
``audit_append`` (OP-P1-4)
    The generic append, gateway-PID-gated: only the gateway may write;
    execute_code/terminal children get a different peer PID. The broker
    stamps id/ts; there is no update/delete/drop verb in this IPC surface,
    and that absence is the append-only guarantee.

Every append flows through the hash-chained ``LedgerWriter`` (broker stamps
id/ts; chain intact).
"""

from __future__ import annotations

import json
import re
from typing import Any

from workspace_broker.broker_context import BrokerContext
from workspace_broker.corrections import PROPOSED_STATUS, build_correction_row


def _ledger(broker: BrokerContext) -> Any:
    if broker.ledger is None:
        raise ValueError("audit ledger not configured on this broker")
    return broker.ledger


def _pinned_row(action: str, request: dict[str, Any], action_type: str) -> dict[str, Any]:
    row = request.get("row")
    if not isinstance(row, dict):
        raise ValueError(f"{action} requires a 'row' object")
    if row.get("action_type") != action_type:
        raise ValueError(f"{action} only accepts action_type={action_type}")
    return row


def _append_pinned(broker: BrokerContext, action: str, request: dict[str, Any], action_type: str) -> dict[str, Any]:
    ledger = _ledger(broker)
    row = _pinned_row(action, request, action_type)
    return {"ok": True, "id": ledger.append(row)}


def suppressed_wake_append(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    return _append_pinned(broker, action, request, "SUPPRESSED_WAKE")


def emitted_wake_append(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    return _append_pinned(broker, action, request, "EMITTED_WAKE")


def webhook_suppressed_append(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    return _append_pinned(broker, action, request, "WEBHOOK_SUPPRESSED")


def config_write_append(
    broker: BrokerContext, action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """CONFIG_WRITE from the root config and skills appliers (2026-10-20).

    They run as root pollers, never as the gateway, so the generic
    ``audit_append`` refused every row they wrote: every live customer.yaml
    apply and every skills release landed with no record. Root-only at the
    table, action_type pinned here, so no caller can mint any other row.
    """
    return _append_pinned(broker, action, request, "CONFIG_WRITE")


#: Why a stopped drafting task gets no hand filing (``hand_filing_none_append``).
HAND_FILING_NONE_REASONS = ("withdrawn", "answered_by_email", "redone_by_operator")
_TASK_ID = re.compile(r"^[0-9A-Za-z_-]{1,64}$")


def hand_filing_none_append(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """HAND_FILING_NONE (2026-12-02): SMD records that a drafting task it stopped
    gets no hand filing, and why, from the closed list. Root only (a person on
    the seat, ``tasks.drafting.deliver_by_smd --no-hand-filing``). THE ROW IS
    REBUILT: only the task id and the reason are read off the request, so the
    note gate (``note_hand_filing.py``) reads exactly these fields."""
    task_id = str(request.get("task_id") or "")
    reason = str(request.get("reason") or "")
    if not _TASK_ID.match(task_id):
        raise ValueError("hand_filing_none_append requires a task_id")
    if reason not in HAND_FILING_NONE_REASONS:
        raise ValueError(f"hand_filing_none_append: reason must be one of {list(HAND_FILING_NONE_REASONS)}")
    meta = {"work_kind": "drafting", "task_id": task_id, "reason": reason}
    row = {
        "action_type": "HAND_FILING_NONE",
        "actor": "smd",
        "actor_role": "root",
        "metadata": json.dumps(meta, sort_keys=True, separators=(",", ":")),
    }
    return {"ok": True, "id": _ledger(broker).append(row)}


def correction_propose(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    ledger = _ledger(broker)
    row = build_correction_row(request.get("proposal"))
    return {"ok": True, "id": ledger.append(row), "status": PROPOSED_STATUS}


def audit_append(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    ledger = _ledger(broker)
    row = request.get("row")
    if not isinstance(row, dict):
        raise ValueError("audit_append requires a 'row' object")
    return {"ok": True, "id": ledger.append(row)}


# ``smokeball_write_append`` (2026-09-26)
#     Every write to a firm's Smokeball is recorded here BEFORE it is sent, by the
#     connector client itself (operator/connectors/smokeball/smokeball_connector/
#     write_record.py), whichever process holds it: the Operator's MCP server, a
#     script run over seat-probe, the boot/connect webhook reconciler. On
#     2026-09-25 SMD filed 52 documents on 31 of the firm's matters by hand with
#     no row at all; this verb is how that becomes impossible, because the client
#     refuses a write whose intent row did not land. REBUILT, NOT FORWARDED, like
#     correction_propose: only the bounded fields below are read off the request,
#     and the peer's uid and pid are stamped by the broker. The one attribution
#     that matters most, "the Operator did this", is verified here from the
#     peer's parent pid, not taken from the caller (see build_smokeball_write_row).
_SMOKEBALL_WRITE_PHASES = frozenset({"intent", "result"})
_SMOKEBALL_WRITE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def _bounded(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:limit] if text else None


def peer_parent_pid(pid: int) -> int | None:
    """The parent of the process on the other end of the socket, read by the
    broker itself from /proc/<pid>/stat (field 4, after the comm in parens)."""
    try:
        with open(f"/proc/{pid}/stat", encoding="utf-8", errors="replace") as f:
            stat = f.read()
        return int(stat.rsplit(")", 1)[1].split()[1])
    except (OSError, ValueError, IndexError):
        return None


#: ``would_refuse`` (2026-11-04): a gated write the matter-resolution gate would
#: have refused, recorded while the gate runs in observe mode
#: (operator/connectors/_sdk/operator_connector_sdk/resolution.py). No request
#: is made at that point, so the row carries the tool and a reason CODE from the
#: closed set below in place of a method and path; never a token or body text.
_WOULD_REFUSE_PHASE = "would_refuse"
_WOULD_REFUSE_REASONS = frozenset({"missing", "malformed", "unknown", "expired", "bound_elsewhere", "no_matter"})
_TOOL_NAME = re.compile(r"^[a-z][a-z0-9_]{0,79}$")


def _verified_actor(row: dict[str, Any], peer_pid: int, gateway_pid: int | None) -> str:
    actor = _bounded(row.get("actor"), 200)
    if not actor:
        raise ValueError("smokeball_write_append requires actor, path and write_id")
    # The Operator's attribution is VERIFIED here, never taken from the caller.
    # Every agent-uid process can reach this verb (seat-probe scripts, cron
    # pre_run children, an execute_code turn), so a caller's "operator" is a
    # claim; the broker accepts it only when the peer's parent is the gateway,
    # the same fact the client read from /proc. A claim it cannot confirm is
    # refused, and the client refuses the write with it.
    if actor == "operator" and (gateway_pid is None or peer_parent_pid(peer_pid) != gateway_pid):
        raise ValueError("smokeball_write_append: 'operator' is only accepted from a child of the gateway")
    return actor


def _would_refuse_row(row: dict[str, Any], actor: str, peer_pid: int, peer_uid: int | None) -> dict[str, Any]:
    tool = str(row.get("tool") or "")
    reason = row.get("reason")
    write_id = _bounded(row.get("write_id"), 64)
    if not _TOOL_NAME.match(tool) or reason not in _WOULD_REFUSE_REASONS or not write_id:
        raise ValueError(
            "smokeball_write_append: a would_refuse row needs a tool name, a write_id and a reason "
            f"from {sorted(_WOULD_REFUSE_REASONS)}"
        )
    metadata = {
        "write_id": write_id,
        "phase": _WOULD_REFUSE_PHASE,
        "tool": tool,
        "reason": reason,
        "peer_pid": peer_pid,
        "peer_uid": peer_uid,
    }
    return {
        "action_type": "SMOKEBALL_WRITE",
        "actor": actor,
        "actor_role": "agent" if actor == "operator" else "captain",
        "matter_ref": _bounded(row.get("matter_id"), 80),
        "input_digest": None,
        "metadata": json.dumps({k: v for k, v in metadata.items() if v is not None}, sort_keys=True),
    }


def build_smokeball_write_row(
    row: Any, peer_pid: int, peer_uid: int | None, *, gateway_pid: int | None = None
) -> dict[str, Any]:
    if not isinstance(row, dict) or row.get("action_type") != "SMOKEBALL_WRITE":
        raise ValueError("smokeball_write_append only accepts action_type=SMOKEBALL_WRITE")
    phase = row.get("phase")
    if phase == _WOULD_REFUSE_PHASE:
        return _would_refuse_row(row, _verified_actor(row, peer_pid, gateway_pid), peer_pid, peer_uid)
    if phase not in _SMOKEBALL_WRITE_PHASES:
        raise ValueError("smokeball_write_append requires phase 'intent', 'result' or 'would_refuse'")
    method = str(row.get("method") or "").upper()
    if method not in _SMOKEBALL_WRITE_METHODS:
        raise ValueError("smokeball_write_append records writes only (POST, PUT, PATCH, DELETE)")
    path = _bounded(row.get("path"), 300)
    write_id = _bounded(row.get("write_id"), 64)
    if not _bounded(row.get("actor"), 200) or not path or not write_id:
        raise ValueError("smokeball_write_append requires actor, path and write_id")
    actor = _verified_actor(row, peer_pid, gateway_pid)
    status = row.get("status")
    metadata = {
        "write_id": write_id,
        "phase": phase,
        "method": method,
        "path": path,
        "status": status if isinstance(status, int) else None,
        "returned_id": _bounded(row.get("returned_id"), 80),
        "folder_id": _bounded(row.get("folder_id"), 80),
        "error": _bounded(row.get("error"), 300),
        "peer_pid": peer_pid,
        "peer_uid": peer_uid,
    }
    return {
        "action_type": "SMOKEBALL_WRITE",
        "actor": actor,
        # The portal's role vocabulary (src/lib/portal/operator/audit.ts): the
        # Operator is the agent; anyone else writing directly is SMD's side.
        "actor_role": "agent" if actor == "operator" else "captain",
        "matter_ref": _bounded(row.get("matter_id"), 80),
        "input_digest": _bounded(row.get("body_sha256"), 64),
        "metadata": json.dumps({k: v for k, v in metadata.items() if v is not None}, sort_keys=True),
    }


def smokeball_write_append(
    broker: BrokerContext, _action: str, request: dict[str, Any], pid: int, uid: int | None
) -> dict[str, Any]:
    ledger = _ledger(broker)
    row = build_smokeball_write_row(request.get("row"), pid, uid, gateway_pid=getattr(broker, "gateway_pid", None))
    return {"ok": True, "id": ledger.append(row)}
