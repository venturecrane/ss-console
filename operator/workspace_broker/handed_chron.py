"""A chronology delivered through a handed request (workspace_broker/handed_return.py ``deliver``): its page debit
and covered set, recorded as the chronology recipe's delivery records them, in the delivery's own transaction.
"""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Collection
from typing import Any

from records_contract import both_names


class Bad(ValueError):
    """A chronology record that cannot be debited; ``code`` is the delivery's refusal."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


#: The kind of work of a firm task request whose delivery debits the chronology page allowance (task_intake
#: ``WORK_KINDS``).
WORK_KIND = "medchron"
#: Who wrote the debit row in ``medchron_tasks``: a chronology delivered through a handed request.
HANDED_REQUESTER = "workspace-handed"


def pages(chron: Any) -> tuple[dict[str, Any], dict[str, list[int]], list[str]]:
    """(covered sets, pages read per covered file, covered files none of whose pages was read) of a handed request's
    chronology record, checked as the recipe's delivery checks them (tasks/medchron/deliver_by_smd.py
    ``_read_pages``): every covered file read on a page or named unread, every file read covered."""
    if not isinstance(chron, dict) or not isinstance(chron.get("covered"), dict):
        raise Bad("chronology_not_recorded", "a chronology's delivery carries its covered set and pages read")
    covered = chron["covered"]
    read: dict[str, list[int]] = {}
    for item in chron.get("read") or []:
        fid = str((item or {}).get("file_id") or "") if isinstance(item, dict) else ""
        pages = item.get("pages") if isinstance(item, dict) else None
        ok = (
            isinstance(pages, list)
            and pages
            and all(isinstance(p, int) and not isinstance(p, bool) and p > 0 for p in pages)
        )
        if not fid or not ok or fid in read or not isinstance(pages, list):
            raise Bad("chronology_bad_record", "each read file is named once with its pages")
        read[fid] = sorted({int(p) for p in pages})
    unread = [str(x) for x in chron.get("covered_unread") or []]
    want = {str(x) for x in covered.get("covered") or []}
    if set(read) - want or want - set(read) - set(unread) or set(unread) & set(read):
        raise Bad("chronology_bad_record", "the pages read and the covered set name different files")
    return covered, read, unread


def task(tasks: list[dict[str, Any]], filed: Collection[str]) -> dict[str, Any] | None:
    """The chronology this delivery filed, whatever else its request asked for; one record debits one of them."""
    found = [t for t in tasks if t["work_kind"] == WORK_KIND and t["id"] in filed]
    if len({t["matter_id"] for t in found}) > 1:
        raise Bad("chronology_one_only", "one delivery records one matter's chronology")
    return found[0] if found else None


def debit(
    conn: sqlite3.Connection, db_path: str, row: dict[str, Any], owed_id: str, now: str, chron: Any, matter: str
) -> None:
    """The chronology's page debit and covered set, as the recipe's delivery records them: one ``delivered`` row
    in ``medchron_tasks`` with ``pages_debit`` (``medchron_debits._DEBITS_SQL``: its pages use the cycle it is
    delivered in) and this delivery's covered set (``covered_json``, which the next update reads its delta
    from). What an earlier delivery on the matter already covered is dropped, so it is never paid twice. Once
    per handed request row: its digest names the row."""
    from .medchron_coverage import validate_covered
    from .medchron_ledger import MedchronLedger, digest

    covered, read, unread = pages(chron)
    if not matter:
        raise Bad("chronology_no_matter", "a chronology is debited on its matter")
    ledger = MedchronLedger(db_path)
    before = set((ledger.delivered_coverage(matter) or {}).get("covered_document_ids") or [])
    sets = {k: sorted(str(x) for x in covered.get(k) or [] if str(x) not in before) for k in ("covered", "uncovered")}
    read = {k: v for k, v in read.items() if k not in before}
    unread = [x for x in unread if x not in before]
    try:
        payload = validate_covered({**sets, "pulled": len(sets["covered"]) + len(sets["uncovered"])})
    except ValueError as exc:
        raise Bad("chronology_bad_record", str(exc)) from exc
    descriptor = digest({"handover": owed_id})  # what says a row was debited once: never respelled
    delivery = {"by": "workrunner", "handover": owed_id, "pages_read": {k: len(v) for k, v in read.items()}}
    if unread:
        delivery["covered_unread"] = sorted(unread)
    conn.execute(
        "INSERT INTO medchron_tasks (id, created_at, updated_at, state, matter_id, matter_number, requester, "
        "request_ref, envelope_digest, work_digest, documents, pages, cents, reason, delivery_json, covered_json, "
        "pages_debit) SELECT ?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1 "
        "WHERE NOT EXISTS (SELECT 1 FROM medchron_tasks WHERE envelope_digest = ?)",
        (
            _ulid_new(),
            now,
            now,
            "delivered",
            matter,
            str(row["matter_number"] or ""),
            HANDED_REQUESTER,
            str(row["request_ref"] or ""),
            descriptor,
            descriptor,
            len(read),
            sum(len(v) for v in read.values()),
            0,
            both_names.stored_word(f"handed_delivered:{owed_id}"),
            json.dumps(delivery, sort_keys=True),
            payload,
            descriptor,
        ),
    )


def _ulid_new() -> str:
    from core.recorder.ids import ulid as _ulid

    return _ulid()


__all__ = ["HANDED_REQUESTER", "WORK_KIND", "Bad", "debit", "pages", "task"]
