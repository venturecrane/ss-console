"""Proven delivery, the broker's half: the alert row and the reply's proof.

Two root-only verbs (the runner daemon is uid 0; nothing on the agent side can
raise or read these):

    delivery_proof_alert    one ``DELIVERY_PROOF_FAILED`` audit row: a task's
                            delivery could not be proven (its review held it,
                            its read-back failed, a dry run reached the ledger,
                            the DELIVER turn could not be started, or the
                            requester's reply was not seen in Sent Items). The
                            overlay heartbeat counts the row as a ``failed``
                            shortfall, which pages team@ within minutes. The
                            wire carries the code token only; the detail stays
                            in this seat's own audit row.
    delivery_reply_status   the bound-reply rows of one task: claimed, sent or
                            unknown, and whether the send's own Sent Items
                            lookup found the message. The daemon's reply watch
                            reads it; "the DELIVER turn ran" was never proof the
                            requester got anything (daemon.py consumed a wake
                            on a timeout after send).

WHY AN AUDIT ROW AND NOT A NEW PAGER. The shortfall pipe already reaches SMD
from every seat (heartbeat -> D1 operator_shortfalls -> fleet-alerts email),
and it is the only alert path a root process can feed without the agent: the
status-tool shims page only when a DELIVER turn runs and asks, which is exactly
the turn a lost wake never starts.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from typing import Any

from records_contract import both_names

from .broker_context import BrokerContext
from . import bound_replies, work_kinds

AUDIT_TYPE = "DELIVERY_PROOF_FAILED"
PROVEN_TYPE = "DELIVERY_PROVEN"
#: Every kind of work writes a delivery-proof row (operator/contracts/work-kinds.yaml).
WORK_KINDS = frozenset(work_kinds.WORK_KINDS)
#: Mirrors ``tasks/proof/gate.py`` CODES: the wire vocabulary.
CODES = frozenset(
    {
        "proof_missing",
        "readback_unproven",
        "readback_mismatch",
        "review_missing",
        "review_held",
        "dry_run_reported",
        "wake_lost",
        "reply_unproven",
        "reply_not_in_sent_items",
        "rule_store_unusable",
        "rule_value_refused",
        "gate_held",
        "update_held",
        "upload_held",
        "stage_refused",
        "redo_held",
        "limit_held",
        "identity_held",
        "repair_unconverged",
        "task_stopped",
        "library_edit_refused",
        "layout_rule_unplaced",
        "spend_unrecorded",
        "ending_unrecorded",
        "served_owed",
        "smd_owed",
        # 2026-12-30: a firm's drafting cost limit cannot be read, or an email about it did not go or may not
        # have (workspace_broker/drafting_usage_seat.py). SMD only.
        "drafting_limit_unread",
        "drafting_email_failed",
    }
)
REPLY_KINDS = frozenset(
    {
        "demand_task",
        "drafting_task",
        "handed_task",
        "litigation_task",
        "medchron_task",
        "negotiation_task",
        "note_task",
    }
)
_IDENT = re.compile(r"^[0-9A-Za-z_-]{1,64}$")
DETAIL_MAX = 300
logger = logging.getLogger(__name__)

VERBS: tuple[str, ...] = ("delivery_proof_alert", "delivery_proof_record", "delivery_reply_status")


def _ident(request: dict[str, Any], field: str) -> str:
    v = request.get(field)
    if not isinstance(v, str) or not _IDENT.match(v):
        raise ValueError(f"{field} must be an id")
    return v


def append_alert(
    broker: BrokerContext, *, work_kind: str, task_id: str, code: str, attempt: int = 1, detail: str = ""
) -> str:
    """Write one DELIVERY_PROOF_FAILED row; returns its id ("" without a ledger).
    Also the broker's own entry point (a bound reply its send could not find)."""
    if work_kind not in WORK_KINDS:
        raise ValueError(f"kind of work must be one of {sorted(WORK_KINDS)}")
    if code not in CODES:
        raise ValueError(f"code must be one of {sorted(CODES)}")
    if broker.ledger is None:
        return ""
    meta = {
        "work_kind": work_kind,
        "task_id": task_id,
        "attempt": int(attempt),
        "code": code,
        "detail": str(detail or "")[:DETAIL_MAX],
    }
    return broker.ledger.append(
        {
            "action_type": AUDIT_TYPE,
            "actor": "workspace-broker",
            "actor_role": "broker",
            "metadata": json.dumps(meta, sort_keys=True, separators=(",", ":")),
        }
    )


def alert_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    attempt = request.get("attempt", 1)
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise ValueError("attempt must be a positive integer")
    row_id = append_alert(
        broker,
        work_kind=str(request.get("work_kind") or ""),
        task_id=_ident(request, "task_id"),
        code=str(request.get("code") or ""),
        attempt=attempt,
        detail=str(request.get("detail") or ""),
    )
    return {"ok": True, "audit_id": row_id}


def _proven_files(raw: Any) -> list[dict[str, Any]]:
    """Ids, sizes and hashes only: a file NAME carries the client's name and
    the audit row is no second copy of the matter."""
    out: list[dict[str, Any]] = []
    for f in raw if isinstance(raw, list) else []:
        if not isinstance(f, dict):
            continue
        sha = str(f.get("sha256") or "")
        out.append(
            {
                "file_id": str(f.get("file_id") or "")[:64],
                "size": int(f.get("size") or 0) if str(f.get("size") or "0").isdigit() else 0,
                "sha256": sha if re.fullmatch(r"[0-9a-f]{64}", sha) else "",
            }
        )
    return out[:200]


def record_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    """One ``DELIVERY_PROVEN`` row: the evidence a delivered task's claim rests
    on (the far end re-read by id, size and hash; the review's status) and what
    the review cost. The ledger row says delivered; this row says why that is
    believed."""
    work_kind = str(request.get("work_kind") or "")
    if work_kind not in WORK_KINDS:
        raise ValueError(f"kind of work must be one of {sorted(WORK_KINDS)}")
    review = str(request.get("review") or "")
    if review not in ("passed", "released", "code_only"):
        raise ValueError("review must be passed, released or code_only")
    cents = request.get("review_cents", 0)
    if not isinstance(cents, int) or isinstance(cents, bool) or cents < 0:
        raise ValueError("review_cents must be a non-negative integer")
    attempt = request.get("attempt", 1)
    if not isinstance(attempt, int) or isinstance(attempt, bool) or attempt < 1:
        raise ValueError("attempt must be a positive integer")
    rows = request.get("rows", 0)
    meta = {
        "work_kind": work_kind,
        "task_id": _ident(request, "task_id"),
        "attempt": attempt,
        "review": review,
        "review_cents": cents,
        "review_model": str(request.get("review_model") or "")[:64],
        "files": _proven_files(request.get("files")),
        "rows": rows if isinstance(rows, int) and not isinstance(rows, bool) and rows >= 0 else 0,
    }
    if broker.ledger is None:
        return {"ok": True, "audit_id": ""}
    row_id = broker.ledger.append(
        {
            "action_type": PROVEN_TYPE,
            "actor": "workspace-broker",
            "actor_role": "broker",
            "metadata": json.dumps(meta, sort_keys=True, separators=(",", ":")),
        }
    )
    return {"ok": True, "audit_id": row_id}


def resume_extras(request: dict[str, Any]) -> dict[str, Any]:
    """What a root-only ``*_task_resume`` may add to its marker for a task the
    pre-delivery review held: ``release_review`` (SMD read the findings and
    files the work as it stands, the findings in the attorney notes) or
    ``redo_review`` (review afresh after a fix). Both are SMD acts: the resume
    verbs are root only and have no agent tool, so no email can talk a turn
    into releasing a hold."""
    out: dict[str, Any] = {}
    for key in ("release_review", "redo_review"):
        v = request.get(key, False)
        if not isinstance(v, bool):
            raise ValueError(f"{key} must be true or false")
        if v:
            out[key] = True
    if len(out) == 2:
        raise ValueError("release_review and redo_review are two different decisions; name one")
    if out.pop("redo_review", False):
        out["redo"] = ["review"]
    return out


def reply_rows(db_path: str, kind: str, ident: str) -> list[dict[str, Any]]:
    conn = bound_replies._connect(db_path)
    try:
        conn.row_factory = sqlite3.Row
        # A prefix compare, not LIKE: ``_`` in every kind (``medchron_job``) is
        # a LIKE wildcard, and a task id may carry one too.
        # The kind either way: a later release's own word for it may be on the row.
        prefixes = both_names.spellings(f"{kind}:{ident}:")
        rows = conn.execute(
            "SELECT binding_key, outcome, located, claimed_at FROM bound_replies "
            "WHERE substr(binding_key, 1, ?) = ? OR substr(binding_key, 1, ?) = ? ORDER BY claimed_at",
            tuple(v for prefix in prefixes for v in (len(prefix), prefix)),
        ).fetchall()
        return [
            {
                "key": both_names.heard(r["binding_key"]),
                "outcome": r["outcome"],
                "located": None if r["located"] is None else bool(r["located"]),
                "claimed_at": r["claimed_at"],
            }
            for r in rows
        ]
    finally:
        conn.close()


def reply_status_verb(
    broker: BrokerContext, _action: str, request: dict[str, Any], _pid: int, _uid: int | None
) -> dict[str, Any]:
    kind = str(request.get("kind") or "")
    if kind not in REPLY_KINDS:
        raise ValueError(f"kind must be one of {sorted(REPLY_KINDS)}")
    ident = _ident(request, "task_id")
    out: dict[str, Any] = {
        "ok": True,
        "replies": reply_rows(str(broker.audit_db_path), kind, ident),
        "expected_key": _expected_key(broker, kind, ident),
        "channel": "msgraph" if broker.msgraph is not None else "agentmail",
        "holds": holds_for(str(broker.audit_db_path), kind, ident, str(request.get("since") or "")),
        # Named only when it is so: every other task's answer reads as it always has.
        **({"workspace_answered": True} if _workspace_answered(broker, kind, ident) else {}),
    }
    if request.get("thread") is True and out["channel"] == "msgraph":
        # Asked by ``jobs rewake`` and the drafting DELIVER wake before they
        # start a completion turn (2026-11-06): a reply already in the task's
        # thread since it finished (an SMD hand release counts) means the
        # completion would be a second email. Read from the mailbox, so it is
        # asked for only there, never on the reply watch's every tick.
        from . import hand_reply  # it imports reply_binding, which imports this module

        out["thread"] = hand_reply.thread_status(broker, kind, ident)
    if out["channel"] == "agentmail":
        out["sends_to_requester"] = sends_to(
            str(broker.audit_db_path), str(request.get("requester") or ""), str(request.get("since") or "")
        )
    return out


def sends_to(db_path: str, requester: str, since: str) -> int:
    """On an AgentMail seat: this broker's own dispatched sends to the
    requester since ``since`` (a ``CONFIRM_SEND_DISPATCHED`` row, outcome
    ``sent``, whose recipients include the address).

    WHY THIS IS THE EVIDENCE THERE. A bound reply exists only on a Microsoft
    Graph seat (``msgraph_reply_bind``/``msgraph_reply_bound``), and only Graph
    has a Sent Items folder to read the message back from. An AgentMail seat's
    DELIVER turn replies through the AgentMail transmit verbs, which write no
    bound-reply row, so a watch that required one would page every task there
    (2026-10-13 audit). The broker is the only transmit path on the Machine and
    writes this row itself, so the agent can forge none of it; it is the
    strongest proof the channel offers ("the vendor accepted a message to that
    person"), and weaker than Graph's, which is why a Graph seat never uses it.
    0 when either argument is missing: no evidence is no evidence."""
    who = requester.strip().lower()
    if "@" not in who or not since:
        return 0
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        row = conn.execute(
            "SELECT COUNT(*) FROM audit_log a, json_each(json_extract(a.metadata,'$.recipients')) r "
            "WHERE a.action_type='CONFIRM_SEND_DISPATCHED' "
            "AND json_extract(a.metadata,'$.outcome')='sent' "
            "AND substr(a.ts,1,19) >= substr(?,1,19) AND lower(trim(r.value)) = ?",
            (since, who),
        ).fetchone()
        return int(row[0] if row else 0)
    except sqlite3.Error as exc:
        logger.warning("delivery_reply_status: dispatched sends unreadable: %s", exc)
        return 0
    finally:
        conn.close()


#: The holds stamped with one wake, its kind and its id under either spelling.
_HOLDS_SQL = (
    "SELECT COUNT(*) FROM audit_log WHERE action_type='REPLY_HELD' "  # noqa: S608 - the names are the contract's own
    f"AND json_extract(metadata,'$.wake_kind') IN (?, ?) AND {both_names.sql('wake_task_id')} = ? "
    "AND coalesce(json_extract(metadata,'$.held_for_release'), 0) = 0 "
    "AND substr(ts,1,19) >= substr(?,1,19)"
)


def holds_for(db_path: str, kind: str, ident: str, since: str) -> int:
    """Replies the outgoing-email checks held in this task's own wake turn since
    ``since``: ``REPLY_HELD`` rows the trust plugin stamped with the wake's
    ``wake_kind``/``wake_job_id`` (overlay, 2026-10-20). A reply queued for
    automatic release (``held_for_release``) is not counted: it goes by itself.

    WHY. A held reply claims no bound-reply row, so until now the daemon's reply
    watch saw a hold only as an absence, and paged twenty minutes after the turn
    had already ended unsent (A&P 964966, 2026-10-20). 0 on an unreadable
    ledger or a missing ``since``: the deadline page still stands behind it."""
    if not since:
        return 0
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    try:
        row = conn.execute(_HOLDS_SQL, (*both_names.spellings(kind), ident, since)).fetchone()
        return int(row[0] if row else 0)
    except sqlite3.Error as exc:
        logger.warning("delivery_reply_status: held replies unreadable: %s", exc)
        return 0
    finally:
        conn.close()


def _workspace_answered(broker: BrokerContext, kind: str, ident: str) -> bool:
    """Whether the workspace answered the task's request before the task could, so the task's own reply is
    refused (``reply_binding``) and the page says why."""
    from . import reply_binding  # reply_binding imports this module

    try:
        row = reply_binding.task_ledger(broker, kind).read(ident) or {}
        ref = str(row.get("request_ref") or "")
        return bool(ref) and bound_replies.no_reply_handed_answered(str(broker.audit_db_path), ref)
    except (OSError, sqlite3.Error, ValueError, KeyError):
        return False


def _expected_key(broker: BrokerContext, kind: str, ident: str) -> str:
    """The key this task's reply is owed under NOW, from the task's own ledger
    row: the same ``reply_binding.reply_key`` the send claims. "" when the row
    is unreadable or the task is not in a replyable state, a held chronology
    included (2026-10-24: it is owed no reply, so no key is expected)."""
    from . import reply_binding  # reply_binding imports this module

    try:
        row = reply_binding.task_ledger(broker, kind).read(ident)
    except (OSError, sqlite3.Error, ValueError, KeyError) as exc:
        logger.warning("delivery_reply_status: the %s ledger row for %s is unreadable: %s", kind, ident, exc)
        return ""
    if not row or row.get("state") not in reply_binding.replyable_states(kind):
        return ""
    return reply_binding.reply_key(kind, ident, row)


__all__ = [
    "AUDIT_TYPE",
    "CODES",
    "WORK_KINDS",
    "PROVEN_TYPE",
    "VERBS",
    "alert_verb",
    "append_alert",
    "record_verb",
    "reply_rows",
    "reply_status_verb",
]
