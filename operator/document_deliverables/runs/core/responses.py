"""The Operator's four responses, written by code, staged as `tell` effects.

Each is staged in the same transaction as the state change it reports, under
an idem key ``<task>:<generation>:<which>[:<wait>]``, so a kill can neither lose
one nor send one twice. A task with no ``reply_to`` (a scheduled task) gets none.

The words: "Got it." and "Here it is." are the runner's own. A question's words
are the kind's ``[questions.<code>]``, except the cost question, which is the
runner's and names no figure. A reason's words are the kind's
``[reasons.<code>]`` when it gives them, otherwise the runner's.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any

from document_deliverables.runs.core import states
from document_deliverables.runs.core.declaration import KindDecl

RESPONSES = ("got_it", "need_something", "here_it_is", "could_not")
GOT_IT = "Got it."
HERE_IT_IS = "Here it is."
NEED_PREFIX = "I need something from you: "
COULD_NOT_PREFIX = "I could not finish this: "
COST_QUESTION = "cost_limit"
COST_QUESTION_TEXT = "finishing this will cost more than the limit set for it. Shall I continue?"
DEFAULT_REASON_TEXT: dict[str, str] = {
    "cost_declined": "you chose not to go over the limit.",
    "not_approved": "the act it needed was not approved.",
    "approval_expired": "no approval came before the deadline.",
    "question_unanswered": "I asked you something and did not get an answer.",
    "step_in_unanswered": "the help it needed did not come back in time.",
    "stop_requested": "you asked me to stop.",
}


class UnknownQuestion(ValueError):
    pass


def idem_key(task_id: int, generation: int, which: str, wait_id: int | None = None) -> str:
    base = f"{task_id}:{generation}:{which}"
    return base if wait_id is None else f"{base}:{wait_id}"


def parse_idem_key(key: str) -> tuple[int, int, str]:
    """(task, generation, which) of a response's idem key."""
    task, generation, which = key.split(":")[:3]
    return int(task), int(generation), which


def question_text(decl: KindDecl | None, code: str) -> str:
    if code == COST_QUESTION:
        return COST_QUESTION_TEXT
    if decl is None or code not in decl.questions:
        raise UnknownQuestion(code)
    return decl.questions[code]


def reason_text(decl: KindDecl | None, code: str) -> str:
    if code not in states.REASON_CODES:
        raise ValueError(f"{code!r} is not a runner reason code")
    if decl is not None and code in decl.reasons:
        return decl.reasons[code]
    return DEFAULT_REASON_TEXT[code]


def message(which: str, code: str | None, text: str, task: sqlite3.Row) -> dict[str, Any]:
    return {
        "which": which,
        "code": code,
        "text": text,
        "job_id": int(task["id"]),
        "generation": int(task["generation"]),
    }


def _stage(
    conn: sqlite3.Connection,
    task: sqlite3.Row,
    which: str,
    code: str | None,
    text: str,
    *,
    now: float,
    wait_id: int | None = None,
    needs: tuple[int, ...] = (),
) -> int | None:
    """Stage one tell. None when the task has no one to reply to. At most once per key."""
    if task["reply_to"] is None:
        return None
    key = idem_key(int(task["id"]), int(task["generation"]), which, wait_id)
    found = conn.execute("SELECT id, state, attempted FROM effects WHERE idem_key = ?", (key,)).fetchone()
    if found is not None:
        # A tell that was withdrawn before it was ever sent (a re-run cancelled the act it reported
        # on) is revived for the new act. Same key, so it is still sent at most once.
        if not found["attempted"] and found["state"] in ("pending", "cancelled"):
            conn.execute(
                "UPDATE effects SET state = 'pending', needs = ?, updated_at = ? WHERE id = ?",
                (json.dumps(list(needs)), now, int(found["id"])),
            )
        return int(found["id"])
    cur = conn.execute(
        "INSERT INTO effects (job_id, generation, step, idem_key, act, verb, target, payload_json, needs, state, "
        "staged_at, updated_at) VALUES (?, ?, NULL, ?, 'tell', ?, ?, ?, ?, 'pending', ?, ?)",
        (
            int(task["id"]),
            int(task["generation"]),
            key,
            which,
            task["reply_to"],
            json.dumps(
                message(which, code, text, task) | ({} if wait_id is None else {"wait": wait_id}), sort_keys=True
            ),
            json.dumps(list(needs)),
            now,
            now,
        ),
    )
    return int(cur.lastrowid or 0)


def _task(conn: sqlite3.Connection, task_id: int) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (task_id,)).fetchone()
    if row is None:
        raise KeyError(task_id)
    return row


def stage_got_it(conn: sqlite3.Connection, task_id: int, *, now: float) -> int | None:
    """At submit and at the start of every new generation; never on a merge into the same one (D11)."""
    return _stage(conn, _task(conn, task_id), "got_it", None, GOT_IT, now=now)


def stage_question(
    conn: sqlite3.Connection, task_id: int, decl: KindDecl | None, code: str, wait_id: int, *, now: float
) -> int | None:
    text = NEED_PREFIX + question_text(decl, code)
    return _stage(conn, _task(conn, task_id), "need_something", code, text, now=now, wait_id=wait_id)


def stage_here_it_is(conn: sqlite3.Connection, task_id: int, needs: tuple[int, ...], *, now: float) -> int | None:
    """Staged with the last step's commit; not sent before every act in ``needs`` is confirmed."""
    return _stage(conn, _task(conn, task_id), "here_it_is", None, HERE_IT_IS, now=now, needs=needs)


def stage_could_not(
    conn: sqlite3.Connection, task_id: int, decl: KindDecl | None, reason: str, *, now: float
) -> int | None:
    """Staged in the transaction that ends the task could_not (D6). A stopped task is told nothing (D7)."""
    text = COULD_NOT_PREFIX + reason_text(decl, reason)
    return _stage(conn, _task(conn, task_id), "could_not", reason, text, now=now)
