"""Submitting a task: every request gets one, including one the Operator cannot do.

The task row, its first run and "Got it." are one transaction, so a kill right
after submit (crash point ``after_submit``) leaves either nothing or a task that
will be answered. A ``submit_key`` makes a repeated submit return the same task,
which is what lets the caller retry after a kill. A kind with no loadable
declaration is still recorded (version 0) and opens help when claimed (D16).
"""

from __future__ import annotations

from typing import Any

from document_deliverables.runs.core import crashpoint, hashing, responses, store
from document_deliverables.runs.core.registry import Registry

UNKNOWN_KIND_VERSION = 0
UNKNOWN_KIND_MAX_ATTEMPTS = 1


def submit(
    st: store.Store,
    registry: Registry,
    *,
    kind: str,
    inputs: dict[str, Any],
    routine_id: str,
    reply_to: str | None,
    now: float,
    submit_key: str | None = None,
    cost_cap_micros: int | None = None,
) -> int:
    known = registry.get(kind)
    if known is not None:
        known.decl.validate_inputs(inputs)
    with st.tx() as conn:
        # Looked up under the write lock: two submits with one key race no further than BEGIN IMMEDIATE.
        if submit_key is not None:
            found = conn.execute("SELECT id FROM jobs WHERE submit_key = ?", (submit_key,)).fetchone()
            if found is not None:
                return int(found[0])
        task_id = store.insert_task(
            conn,
            submit_key=submit_key,
            kind=kind,
            kind_version=known.decl.version if known else UNKNOWN_KIND_VERSION,
            routine_id=routine_id,
            reply_to=reply_to,
            inputs=inputs,
            inputs_hash=hashing.sha256_of(inputs),
            max_attempts=known.decl.max_attempts if known else UNKNOWN_KIND_MAX_ATTEMPTS,
            cost_cap=cost_cap_micros if cost_cap_micros is not None else (known.decl.cap_micros if known else 0),
            now=now,
        )
        responses.stage_got_it(conn, task_id, now=now)
    crashpoint.hit("after_submit", task_id)
    return task_id
