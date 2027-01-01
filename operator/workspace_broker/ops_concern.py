"""What an operations request is about, when it is about a task's document (2026-12-13).

WHY. An operations request is free text, so nothing in code knew when one was
about a document a task makes. Two harms followed on one seat (invented details in
every test): an attorney's chronology ask came back as an operations request
saying going past the page allowance had to come from SMD, on a seat whose limits
proceed (``task_measures.lifted``), where nobody has to approve anything; and an
older operations request about a chronology stayed open after that chronology was
delivered by another route, so the firm was later told it had not been started.

WHAT THIS ADDS. The Operator names the concern when it records the request:
``lane`` (a kind of work), ``matter_number`` (the matter the document is for), and
``limit`` (the ask is about a page allowance, budget or count). Each is optional;
a request that names none behaves exactly as before. With them:

1. A LIMIT ASK ON A SEAT THAT PROCEEDS is refused (:func:`refusal`): no limit
   stops a task there, so there is nothing for SMD to decide; the Operator submits
   the task instead.
2. A DOCUMENT ALREADY DELIVERED on that matter in that kind of work is refused at the ask
   (:func:`refusal`), with the delivered task named, so the Operator answers from
   it and never says the document was not started.
3. AN OPEN REQUEST WHOSE DOCUMENT IS DELIVERED LATER closes quietly as delivered
   (``ops_owed``): no letter to the firm, nothing re-asked. Only a delivered task
   of the SAME kind of work on the SAME matter, delivered after the request was recorded,
   closes it; a request that names no kind of work and matter is never closed by a task
   (the 2026-12-12 reviews: an email's other half is not SMD's to drop).

Which kinds of work make a document on a matter is read from the ledger itself: every kind
of work whose ``<kind>_jobs`` table carries a ``matter_number`` and a ``state``. No
kind of work, matter or document is named here.
"""

from __future__ import annotations

import re
import sqlite3
from typing import Any

from . import task_measures
from .work_kinds import WORK_KINDS

#: The concern's keys, as the request and the stored row carry them.
WORK_KIND, MATTER, LIMIT = "work_kind", "matter_number", "limit"
_MATTER = re.compile(r"^[0-9A-Za-z][0-9A-Za-z ._/:-]{0,63}$")
DELIVERED = "delivered"


def parse(request: dict[str, Any]) -> dict[str, Any]:
    """The concern a request names, validated; ``{}`` when it names none.

    An unknown kind of work or a malformed matter number is dropped rather than refused:
    the request itself still reaches SMD, it is only not tied to a task."""
    out: dict[str, Any] = {}
    work_kind = str(request.get(WORK_KIND) or "").strip()
    if work_kind in WORK_KINDS:
        out[WORK_KIND] = work_kind
    matter = str(request.get(MATTER) or "").strip()
    if matter and _MATTER.match(matter):
        out[MATTER] = matter
    if request.get(LIMIT) is True:
        out[LIMIT] = True
    return out


def document_work_kinds(conn: sqlite3.Connection) -> list[str]:
    """Every kind of work whose tasks table records a matter number and a state."""
    work_kinds = []
    for work_kind in WORK_KINDS:
        cols = {r[0] for r in conn.execute("SELECT name FROM pragma_table_info(?)", (f"{work_kind}_tasks",))}
        if {"matter_number", "state", "updated_at"} <= cols:
            work_kinds.append(work_kind)
    return work_kinds


def delivered_tasks(
    conn: sqlite3.Connection, work_kind: str, matter_number: str, since: str = ""
) -> list[dict[str, str]]:
    """The delivered tasks of ``lane`` on ``matter_number``, newest first, delivered
    at or after ``since`` (an ISO time as the ledgers write it) when given."""
    if work_kind not in document_work_kinds(conn):
        return []
    key = task_measures.key_column(conn, f"{work_kind}_tasks")
    sql = (
        f"SELECT {key}, updated_at FROM {work_kind}_tasks "  # noqa: S608 - the table and key are a kind's own (WORK_KINDS); every value is bound
        "WHERE state = ? AND matter_number = ? AND updated_at >= ? ORDER BY updated_at DESC LIMIT 5"
    )
    rows = conn.execute(sql, (DELIVERED, matter_number, since)).fetchall()
    return [{"task_id": str(r[0]), "delivered_at": str(r[1])} for r in rows]


def refusal(db_path: str, concern: dict[str, Any], customer_yaml: str | None = None) -> dict[str, Any] | None:
    """The reply that records nothing, or None when the request goes to SMD.

    A limit ask on a seat that proceeds, and a document already delivered on the
    matter, are not SMD's to decide; each reply tells the Operator what to do."""
    work_kind = concern.get(WORK_KIND)
    if concern.get(LIMIT) and task_measures.lifted(customer_yaml):
        return {
            "ok": True,
            "recorded": False,
            "refused": "limit_proceeds",
            "work_kind": work_kind,
            "message": (
                "Nothing was passed to SMD. This seat proceeds past its allowances: work past an allowance is "
                "billed as agreed and never stops or delays a request, so there is nothing for SMD to approve. "
                "Submit the task with the kind's submit tool now, and say nothing to the firm about an allowance."
            ),
        }
    matter = concern.get(MATTER)
    if not (work_kind and matter and db_path):
        return None
    conn = sqlite3.connect(db_path)
    try:
        tasks = delivered_tasks(conn, work_kind, matter)
    finally:
        conn.close()
    if not tasks:
        return None
    return {
        "ok": True,
        "recorded": False,
        "refused": "already_delivered",
        "work_kind": work_kind,
        "matter_number": matter,
        "delivered": tasks,
        "message": (
            f"Nothing was passed to SMD. A {work_kind} task on matter {matter} was already delivered "
            f"(task {tasks[0]['task_id']}, {tasks[0]['delivered_at']}). Read it with the kind's status tool and answer "
            "from it; never say the document was not started or is missing. If the person wants it brought "
            "current or redone, submit that task instead."
        ),
    }


__all__ = ["DELIVERED", "WORK_KIND", "LIMIT", "MATTER", "delivered_tasks", "document_work_kinds", "parse", "refusal"]
