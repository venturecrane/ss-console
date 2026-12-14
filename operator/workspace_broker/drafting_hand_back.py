"""A reply's own job hands its change back to the revision of the delivery it replied to (2026-12-13).

Why. A reply in the thread of filed discovery that may ask for more (the first cut, ``drafting_new_ask``) is queued
as a discovery job of its own, carrying the delivery it replied to (``reply_of``, ``drafting_route.FreshReply``).
That job's first step, two blind reads (packs/law_ca/documents/reply_read.py), may find the reply only changes the
filed sets ("Fix RFA 5"), or changes them AND asks for new ones ("Fix RFA 5. Also prepare FROGs for him."). The
change then belongs to the revision of that delivery, exactly as if the reply had been routed there first. Before
this, nothing turned a job's result into a revision: the work runner's driver could only stop a job or record its
delivery, and the ledger refused a second job for the same email (``_collisions``).

How. Root (the work runner's driver, workrunner_adapters/seat_hand_back.py, only on an agreed ``revision`` or
``new_and_revision``) submits the same email again through ``drafting_job_submit`` with ``revise_of`` (the
delivery the reply job carries) and ``hand_back_of`` (the reply job). ``check`` accepts it only when the reply
job is the same email, matter, class and requester, carries that ``reply_of``, and the words are the reply's own
(each line verbatim in what the reply job recorded of its request). Routed as ``revise_of``, it never meets the
first cut again. It is the attorney's request, never SMD's (``drafting_finish.smd_started``). One hand-back per
reply job: the ledger's unique index on ``handed_back_from`` holds it, and a second call answers the first's job.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from records_contract import set_names

from .drafting_route import FreshReply

#: The raw envelope's key for the reply job a revision is handed back from (root only).
HAND_BACK_KEY = "hand_back_of"

#: The delivered job a reply's own job read the reply against (``drafting_route.FreshReply``).
REPLY_COLUMN = "reply_of"
#: The reply job a revision was handed back from.
HANDED_COLUMN = "handed_back_from"
#: One live job per (request email, class), a hand-back aside: it is that email's revision, handed back.
UNIQUE_REF_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_drafting_jobs_request_ref_class_live2 "
    "ON drafting_jobs(request_ref, document_class) WHERE state != 'failed' AND handed_back_from IS NULL"
)
#: The index before hand-backs (2026-10-13), replaced by ``UNIQUE_REF_SQL``.
DROP_OLD_UNIQUE_REF_SQL = "DROP INDEX IF EXISTS uq_drafting_jobs_request_ref_class_live"
ADD_SQL = {
    REPLY_COLUMN: "ALTER TABLE drafting_jobs ADD COLUMN reply_of TEXT",
    HANDED_COLUMN: "ALTER TABLE drafting_jobs ADD COLUMN handed_back_from TEXT",
}
EXISTING_SQL = "SELECT id FROM drafting_jobs WHERE handed_back_from=? LIMIT 1"
#: At most one hand-back per reply job, whatever its state.
UNIQUE_HAND_BACK_SQL = (
    "CREATE UNIQUE INDEX IF NOT EXISTS uq_drafting_jobs_handed_back_from "
    "ON drafting_jobs(handed_back_from) WHERE handed_back_from IS NOT NULL"
)


def ensure(conn: sqlite3.Connection) -> None:
    """The two columns and the indexes that let one hand-back through and no second."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(drafting_jobs)")}
    for col, sql in ADD_SQL.items():
        if col not in cols:
            conn.execute(sql)
    conn.execute(DROP_OLD_UNIQUE_REF_SQL)
    conn.execute(UNIQUE_REF_SQL)
    conn.execute(UNIQUE_HAND_BACK_SQL)


def existing(conn: sqlite3.Connection, source: str) -> str | None:
    """The job already handed back from ``source``, if any."""
    row = conn.execute(EXISTING_SQL, (source,)).fetchone()
    return str(row[0]) if row else None


def check(source: dict[str, Any] | None, envelope: dict[str, Any], revise_of: str) -> str:
    """Why this hand-back is refused, or "". ``source``: the reply job's row; ``envelope``: the validated one."""
    if source is None:
        return "the job it is handed back from is not on this seat"
    if str(source.get(REPLY_COLUMN) or "") != revise_of or not revise_of:
        return "the job it is handed back from did not read a reply to that delivery"
    same = (
        source.get("request_ref") == envelope["request_ref"]
        and source.get("matter_id") == envelope["matter"]["id"]
        and source.get("document_class") == envelope["document_class"]
        and str(source.get("requester") or "").lower() == envelope["requested_by"]
    )
    if not same:
        return "the hand-back is not the same email, matter, class and requester as the job it comes from"
    said = set_names.norm(str(source.get("request_words") or ""))
    lines = [ln for ln in str(envelope["request_text"]).splitlines() if ln.strip()]
    if not lines or any(set_names.norm(ln) not in said for ln in lines):
        return "the hand-back's words are not the reply's own"
    return ""


def submitted(
    db: Any, raw: Any, envelope: dict[str, Any], peer_uid: int | None
) -> tuple[str, str, dict[str, Any] | None]:
    """``drafting_job_submit``'s ``revise_of`` and ``hand_back_of`` from the raw envelope, and the hand-back's
    answer: None to go on (no hand-back, or one to route as ``revise_of``), the job already handed back
    (``repeat``), or ``{"ok": False, "reason", "code"}``, why it is refused."""
    revise_of = str(raw.get("revise_of") or "") if isinstance(raw, dict) else ""
    source = str(raw.get(HAND_BACK_KEY) or "") if isinstance(raw, dict) else ""
    return revise_of, source, (_answer(db, envelope, revise_of, source, peer_uid) if source else None)


def split(routed: Any) -> tuple[Any, Any]:
    """``drafting_route.route``'s answer as (the reply job's facts, the revision): a ``FreshReply`` is a fresh
    job that reads a reply first, never a revision."""
    return (routed, None) if isinstance(routed, FreshReply) else (None, routed)


def _answer(
    db: Any, envelope: dict[str, Any], revise_of: str, source: str, peer_uid: int | None
) -> dict[str, Any] | None:
    if peer_uid != 0:
        return {"ok": False, "reason": "a hand-back is accepted from root only; nothing was queued",
                "code": "revise_of_root_only"}  # fmt: skip
    conn = db._connect()
    try:
        done = existing(conn, source)
    finally:
        conn.close()
    if done is not None:
        return {"ok": True, "accepted": True, "job_id": done, "repeat": True, "mode": "revise"}
    why = check(db.read(source), envelope, revise_of)
    return {"ok": False, "reason": f"{why}; nothing was queued", "code": "envelope_invalid"} if why else None


__all__ = ["HAND_BACK_KEY", "HANDED_COLUMN", "REPLY_COLUMN", "check", "ensure", "existing", "split", "submitted"]
