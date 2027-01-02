"""What the seat's writers agree on beyond the table: the names a row's ``metadata`` is joined by, how an address
becomes a key, and the row an agent's own act makes.

The table itself is ``core.recorder.table`` and the making of a row is ``core.recorder.entry``.
"""

from __future__ import annotations

import hashlib
import unicodedata
from typing import Any

from core.recorder.entry import build_audit_params
from core.recorder.ids import iso_utc, ulid
from core.recorder.table import INSERT_SQL  # noqa: F401 - the spend brake, shared/cost_breaker.py, still reads it here

# No column names a tool call, so a row's ``metadata`` does, and every writer must spell it the same way or a query
# reaches half the rows. The other joins live there too, under these names: ``sender_key`` (below, never the address),
# ``vendor_message_id`` (the mail provider's id), ``session_id``, ``document_id``, ``memo_id``, ``draft_id`` and
# ``written_body_sha256``. The matter has its column, ``matter_ref``.
CANONICAL_TOOL_CALL_KEY = "tool_call_id"
#: What older rows call it. Still written beside it, so one query by this name reaches them all.
DEPRECATED_TOOL_CALL_KEY = "trace_id"


def canonical_address(address: str) -> str:
    """The ONE canonical form an address is reduced to before it is hashed.

    ``unicodedata.normalize("NFC", …).strip().lower()`` — a deliberate twin of
    ``operator/workspace_broker/recipient_policy.py`` ``canonicalize`` and of ``shared/recipient_classifier.py``'s
    ``_canonicalize_roster_entry``. All three must agree, because a hash is only
    a join key if both ends reduce the same human to the same bytes.

    NFC is the load-bearing part, for the same reason it is at the fence: ``é``
    has two valid encodings, they are one character to every mail system, and
    ``.lower()`` alone leaves them unequal — so the same person would produce two
    different ``sender_key`` values and the ledger would report two people.

    NOT ``casefold()``: it maps ``ß`` to ``ss``, which would collide two
    different mailboxes into one key. Under a fence a collision widens the
    allow set; under an audit key it merges two people's actions into one
    identity, which is the worse failure of the two.
    """
    return unicodedata.normalize("NFC", address).strip().lower()


def sender_key(address: object) -> str | None:
    """Hex sha256 of :func:`canonical_address`, or ``None`` when there is none.

    The audit row's answer to "which person", and the reason it is a HASH: an
    audit export is a file that leaves the Machine, and a ledger of raw client
    addresses is a disclosure surface the record does not need. A firm holding
    the address can reproduce the key and find every row that person caused; a
    reader who does not already know the address learns nothing from it.

    A rostered display name may ride alongside as a LABEL. It is never the
    identity — a display name is attacker-controlled text in every mail system.
    """
    if not isinstance(address, str):
        return None
    canonical = canonical_address(address)
    if not canonical:
        return None
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


#: ``schemas.ActorRole.AGENT`` as a row holds it.
ACTOR_AGENT = "agent"


def agent_event_params(
    *,
    action_type: str,
    metadata: dict | None = None,
    skill_name: str | None = None,
    session_id: str | None = None,
    matter_ref: str | None = None,
    now_ms: int | None = None,
    now=None,
) -> list[Any]:
    """Convenience builder for an agent-actor event row (the webhook-router /
    outbound-gate shape): fresh ULID + ISO-Z timestamp, ``actor="agent"`` /
    ``actor_role="agent"``, all digest columns NULL. ``now_ms``/``now`` are
    injectable for deterministic tests.

    ``session_id`` and ``matter_ref`` are ss-console#2497: before them every row
    this builder wrote carried neither, and a reply that cannot name the matter
    it was about is not an audit record of a reply.

    They land in different places, on purpose:

    * ``matter_ref`` goes to the **COLUMN**. It has had one since the first
      migration; leaving the value in metadata would keep it out of the only
      field the portal record filters and indexes on
      (``src/lib/portal/operator/object-audit-record.ts``).
    * ``session_id`` goes to **metadata**, because there is no column for it and
      adding one would be a schema change. ``session_id`` is already its
      spelling on the per-tool and fabrication-gate rows, so one query reaches
      all of them.

    An explicit ``session_id`` wins over one a caller also put in ``metadata`` —
    the argument is the newer, deliberate channel. Both are omitted when falsy:
    an absent join key must read as absent, never as an empty string, which the
    chain canonicalizes distinctly from NULL.

    Canonicalization is UNTOUCHED. ``metadata`` is already one of the twelve
    hashed columns (``core.recorder.chain``), so new keys change the canonical
    body of NEW rows only — every existing row keeps verifying against its own
    stored values.
    """
    if session_id:
        metadata = {**(metadata or {}), "session_id": session_id}
    return build_audit_params(
        row_id=ulid(now_ms=now_ms),
        ts=iso_utc(now),
        action_type=action_type,
        actor=ACTOR_AGENT,
        actor_role=ACTOR_AGENT,
        skill_name=skill_name,
        matter_ref=matter_ref or None,
        metadata=metadata,
    )
