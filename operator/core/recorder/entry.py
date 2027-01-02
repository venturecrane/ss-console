"""Write one entry: what a writer knows, made into a row and handed to whatever keeps it.

``write`` is the one way a row is made outside the Broker. The seat's hooks hand it to the Broker's socket or, on a seat
with no Broker, to the ledger file (``core.recorder.client``); SMD's own tools hand it to a file of theirs
(``adapter.audit_log``). In front of a client's ledger the Broker makes the id and the time again and adds the chain
(``core.recorder.ledger``).

Standard library and this package only: SMD's tools load it with no venv of ours.
"""

from __future__ import annotations

import enum
import json
from collections.abc import Callable
from datetime import datetime
from typing import Any, Protocol, TypeVar

from core.recorder.ids import iso_utc, sha256, ulid
from core.recorder.table import INSERT_SQL

Sent = TypeVar("Sent")


class Entry(Protocol):
    """What ``write`` reads of an event. The three payloads are hashed and never stored."""

    @property
    def action_type(self) -> str: ...
    @property
    def actor(self) -> str: ...
    @property
    def actor_role(self) -> Any: ...
    @property
    def skill_name(self) -> str | None: ...
    @property
    def matter_ref(self) -> str | None: ...
    @property
    def input_payload(self) -> bytes | None: ...
    @property
    def output_payload(self) -> bytes | None: ...
    @property
    def diff_payload(self) -> bytes | None: ...
    @property
    def trust_ceiling(self) -> str | None: ...
    @property
    def metadata(self) -> dict | None: ...


def stored_metadata(metadata: dict | None) -> str | None:
    """Sorted keys, no spaces, so the same facts always hash the same; nothing to say is stored as NULL."""
    if not metadata:
        return None
    return json.dumps(metadata, sort_keys=True, separators=(",", ":"))


def build_audit_params(
    *,
    row_id: str,
    ts: str,
    action_type: str,
    actor: str | None = None,
    actor_role: str | None = None,
    skill_name: str | None = None,
    matter_ref: str | None = None,
    input_digest: str | None = None,
    output_digest: str | None = None,
    diff_digest: str | None = None,
    trust_ceiling: str | None = None,
    metadata: dict | None = None,
) -> list[Any]:
    """The values for ``INSERT_SQL``, in the table's order. Every caller names every column, so no value can land in
    the wrong one."""
    return [
        row_id,
        ts,
        action_type,
        actor,
        actor_role,
        skill_name,
        matter_ref,
        input_digest,
        output_digest,
        diff_digest,
        trust_ceiling,
        stored_metadata(metadata),
    ]


def write(
    entry: Entry,
    send: Callable[[str, list[Any]], Sent],
    *,
    now: datetime | None = None,
    now_ms: int | None = None,
) -> tuple[str, Sent]:
    """Make the row, hand it to ``send``, and answer its id with whatever ``send`` answered (an awaitable, where it is
    one). What ``send`` raises is the caller's to handle: a writer that loses a row must say so in its own way."""
    role = entry.actor_role
    values = build_audit_params(
        row_id=ulid(now_ms=now_ms),
        ts=iso_utc(now),
        action_type=entry.action_type,
        actor=entry.actor,
        actor_role=role.value if isinstance(role, enum.Enum) else role,
        skill_name=entry.skill_name,
        matter_ref=entry.matter_ref,
        input_digest=sha256(entry.input_payload),
        output_digest=sha256(entry.output_payload),
        diff_digest=sha256(entry.diff_payload),
        trust_ceiling=entry.trust_ceiling,
        metadata=entry.metadata,
    )
    return values[0], send(INSERT_SQL, values)
