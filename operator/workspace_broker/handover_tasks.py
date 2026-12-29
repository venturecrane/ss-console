"""A request's tasks (``handover.tasks_of``) at its row and at its delivery.

Code answers only for a task with an accepted envelope, which a program makes: it is made when a filed document names
it, and one left out is told to SMD and said in the reply. What the agents make has no such count, since which ask a
paper or a sentence answers is theirs to judge: they name what they could not make (``left``), and SMD is told in those
words. A row without tasks of its own (``env`` without :data:`handover.TASKS`) is one piece of work, all made or none.
"""

from __future__ import annotations

import sqlite3
from typing import Any

from . import delivered_wording, handover, smd_owed


def read(tasks: list[dict[str, Any]]) -> dict[str, Any]:
    """THE TASK WHOSE KIND AND MATTER THE AGENTS READ: the first with no accepted envelope (one the agents make), else
    the first. A row keeps it ahead of the rest and is on its matter (``task_intake._add_task``)."""
    return next((t for t in tasks if not t["envelope"]), tasks[0])


def filed(env: dict[str, Any], documents: list[dict[str, Any]], papers: list[dict[str, Any]]) -> frozenset[str]:
    """The ids of the tasks ``documents`` are for; one that names none is for the only task. Refused: ``unknown_task``
    (its matter, and a chronology's page charge, are its task's), and ``paper_for_built``, a paper that stands for a
    task a program makes."""
    from .handover_return import Refused

    tasks = handover.tasks_of(env)
    if handover.TASKS not in env:
        return frozenset(t["id"] for t in tasks if documents)
    if {p.get("task") for p in papers} & {t["id"] for t in tasks if t["envelope"]}:
        raise Refused("paper_for_built", "a list is handed back as the documents its run made, never as a paper")
    named = {f.get("task") or (tasks[0]["id"] if len(tasks) == 1 else "") for f in documents}
    if named - {t["id"] for t in tasks}:
        raise Refused("unknown_task", "every document names the task of this request it was made for")
    return frozenset(named)


def owe(conn: sqlite3.Connection, now: str, row: sqlite3.Row, done: frozenset[str], left: Any) -> str:
    """The reply's lines for the tasks a program makes that a delivery left out, "" when none. They and ``left`` are
    SMD's one item, written in the caller's transaction; the hourly triage lists every open one."""
    from .handover_return import _envelope

    env = _envelope(row["envelope_json"])
    if handover.TASKS not in env:
        return ""
    lines = [delivered_wording.not_made(t) for t in env[handover.TASKS] if t["envelope"] and t["id"] not in done]
    words = left.split() if isinstance(left, str) else []
    if lines or words:
        detail = " ".join(["the firm's workspace left work out.", *lines, *words])[: smd_owed.DETAIL_MAX]
        conn.execute(
            "INSERT INTO smd_owed (id, created_at, kind, request_ref, matter_number, detail) VALUES (?,?,?,?,?,?)",
            (smd_owed._ulid(), now, smd_owed.KIND_RECORDS, row["request_ref"], row["matter_number"], detail),
        )
    return "\n".join(lines)


__all__ = ["filed", "owe", "read"]
