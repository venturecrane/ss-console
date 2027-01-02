"""``reply_verdicts``: a person's plain-word answer to an Operator list.

Split from ``casework.py`` (see its docstring for the three case-manager tools).
The reply's THREAD finds the list: the broker stamped each casework raise with
the ``thread_ref`` of the message that carried it, and the verified inbound
origin carries the same id. The reply is read once (``reply_items.read_lines``):
each line gets approve, hold, unclear or not an answer, and code maps each number
to its raise rows. Approved task writes are queued for replay (``shared.casework_acts``); the
model never supplies an id. A thread with no casework rows is handed to
``escalation_reply_ack`` unchanged.

Each verdict row names its line by the raise's own ``(thread_ref, n)``, which is
the slot the broker checks it against; a hold is followed by ``kept``, which
keeps the task quiet for the firm's authored number of days.
"""

from __future__ import annotations

import os
from collections.abc import Callable
from typing import Any

from core.gatekeeper import inbound

from shared import casework_ledger, digest_reply_ref, escalation_ledger, sent_lines
from shared.casework_acts import CASEWORK_ACTS, CaseworkActs, Outcome, TaskWrite
from shared.reply_reader import UNCLEAR

from . import reply_items
from .casework_rules import (
    _REPLIES,
    CONFIRMED,
    DIGEST,
    _append,
    _event,
    _reply,
    answered_list,
    confirm,
    landed,
    queue,
    resume,
)

APPROVED = "approved"
HELD = "held"


def _escalation_ledger_path() -> str:
    return os.environ.get("SMD_ESCALATION_LEDGER_PATH") or escalation_ledger.DEFAULT_LEDGER_PATH


def _thread_lists(rows: list[dict], thread_ref: str) -> dict[object, dict[int, list[dict]]]:
    """``{dispatch_ref: {n: [raise rows]}}``: each send's casework raises on this thread."""
    found: dict[object, dict[int, list[dict]]] = {}
    for row in rows:
        if row.get("event") not in digest_reply_ref.CASEWORK_RAISE_EVENTS:
            continue
        if row.get("thread_ref") != thread_ref:
            continue
        number = row.get("n")
        if digest_reply_ref.valid_digest_number(number) and row.get("item_key"):
            found.setdefault(row.get("dispatch_ref"), {}).setdefault(number, []).append(row)
    return found


def _answered(states: dict, row: dict, message_ref: str) -> bool:
    """A verdict already stands on this raise's line, or this very message gave one before
    (the ledger's own fold)."""
    state = states.get(row.get("item_key"))
    decision = state.decisions.get((row.get("thread_ref"), row.get("n"))) if state else None
    return decision is not None and (
        decision.verdict is not None or message_ref in decision.answered_in
    )


def _again(state: dict, number: int, group: list[dict], states: dict) -> None:
    """A yes to a line that has one: told so, or, when nobody can say what became of its
    write, told again that it may not have been made. Nothing is written."""
    for row in group:
        held = states[row["item_key"]]
        decision, write = held.decisions[(row["thread_ref"], row["n"])], _write_for(row)
        unknown = held.write_failed or held.authorized_decision is decision
        if write is not None and decision.verdict == APPROVED and unknown:
            state["unconfirmed"].append((number, write))
            return
    state["answered"].append(number)


def _payload(row: dict) -> dict:
    return row["payload"] if isinstance(row.get("payload"), dict) else {}


def _write_for(row: dict) -> TaskWrite | None:
    """The task write an approved line authorizes, from the raise row alone."""
    payload = _payload(row)
    action = payload.get("action")
    task_id = row.get("source_id")
    staff_id = payload.get("staff_id")
    if row.get("kind") != "task" or not (isinstance(task_id, str) and task_id):
        return None
    if not (isinstance(staff_id, str) and staff_id):
        return None
    common = {
        "task_id": task_id,
        "staff_id": staff_id,
        "item_key": str(row["item_key"]),
        "matter_id": str(row.get("matter_id") or ""),
        "skill": str(row.get("skill") or ""),
        "n": row.get("n"),
    }
    if action == "close" and payload.get("class") != "at_stake":
        return TaskWrite(is_completed=True, **common)
    if action == "complete":
        # A person's word to the deadline digest: closes on any class (the
        # broker accepted the raise only from the escalator, with an owner,
        # and the approval only under a named person).
        return TaskWrite(is_completed=True, **common)
    if action == "reassign" and isinstance(payload.get("to_staff_id"), str):
        return TaskWrite(assignee_ids=(payload["to_staff_id"],), **common)
    return None


def _row_event(name: str, row: dict, session_id: str, **fields: Any) -> dict[str, Any]:
    return _event(
        name,
        skill=str(row.get("skill") or ""),
        matter_id=str(row.get("matter_id") or ""),
        kind=str(row.get("kind") or ""),
        source_id=str(row.get("source_id") or ""),
        item_key=str(row["item_key"]),
        session_id=session_id,
        **fields,
    )


def render_reply_confirmation(state: dict, outcomes: dict[str, Outcome]) -> str:
    """The sentence the seat sends back once every queued write has an outcome:
    "Got it. Closed 1 (matter 2026-PI-101: "Get client verification signed", due
    2026-09-20)."""

    def _named(values: list[int]) -> str:
        return sent_lines.name_numbers(sorted(values), state["names"])

    written, failed = landed(state, outcomes)
    closed = [n for n, write in written if write.is_completed]
    reassigned = [n for n, write in written if not write.is_completed]
    parts: list[str] = []
    if closed:
        parts.append(f"Closed {_named(closed)}.")
    if reassigned:
        parts.append(f"Reassigned {_named(reassigned)}.")
    if state["steps_handles"]:
        parts.append(f"Starting on {_named(state['steps_handles'])} now.")
    if state["steps_prep"]:
        verb = "it" if len(state["steps_prep"]) == 1 else "them"
        parts.append(
            f"I'll prepare {_named(state['steps_prep'])} and send {verb} to you for review."
        )
    return confirm(state, parts, failed, "I couldn't tell whether to go ahead with {lines}")


#: What a yes to a line does, by the action its raise carries.
_ACT_WORDS = {
    "close": "Close the task",
    "complete": "Close the task",
    "reassign": "Reassign the task",
    "keep": "Keep the task open",
    "step": "Go ahead with it",
}


def _start_steps(
    append: Callable[[dict], Any], group: list[dict], session_id: str, number: int, thread: str
) -> None:
    """An approved step line starts now: this turn runs the step's skill, so the
    ledger records ``step_started`` on the same line (thread and number). A step
    at level surfaces is never offered, so it never starts here either."""
    for row in group:
        step = _payload(row).get("step")
        if _payload(row).get("action") != "step" or not isinstance(step, dict):
            continue
        if step.get("level") in ("prepares", "handles"):
            _append(
                append, _row_event("step_started", row, session_id, n=number, thread_ref=thread)
            )


def _act_on_approval(state: dict, number: int, group: list[dict]) -> None:
    for row in group:
        payload = _payload(row)
        action = payload.get("action")
        if action == "step" and isinstance(payload.get("step"), dict):
            step = payload["step"]
            state["steps"].append(
                {
                    "n": number,
                    "catalog_id": step.get("catalog_id"),
                    "skill": step.get("skill"),
                    "level": step.get("level"),
                    "matter_id": row.get("matter_id"),
                    "params": step.get("params") or {},
                }
            )
            bucket = "steps_handles" if step.get("level") == "handles" else "steps_prep"
            if number not in state[bucket]:
                state[bucket].append(number)
        elif action == "keep":
            if number not in state["left"]:
                state["left"].append(number)
        else:
            write = _write_for(row)
            if write is None:
                state["not_recorded"].append(number)
            else:
                state["writes"].append((number, write))


def _record(
    listing: dict[int, list[dict]],
    read: dict[str, list[int]],
    states: dict,
    state: dict,
    *,
    session_id: str,
    message_ref: str,
    thread_ref: str,
    acker: dict[str, str] | None,
    append: Callable[[dict], Any],
) -> None:
    """Write each answered line's verdict once, and start what an approval authorizes."""
    for number in sorted([*read[reply_items.APPROVE], *read[reply_items.HOLD]]):
        group = listing[number]
        verdict = APPROVED if number in read[reply_items.APPROVE] else HELD
        if all(_answered(states, row, message_ref) for row in group):
            if verdict == APPROVED:
                _again(state, number, group, states)
            else:
                state["answered"].append(number)
            continue
        recorded = True
        for row in group:
            event = _row_event(
                verdict,
                row,
                session_id,
                n=number,
                thread_ref=thread_ref,
                decided_by=acker,
                message_ref=message_ref,
            )
            recorded = _append(append, event) and recorded
            if verdict == HELD and recorded:
                _append(append, _row_event("kept", row, session_id))
        if not recorded:
            state["not_recorded"].append(number)
        elif verdict == HELD:
            state["left"].append(number)
        else:
            _start_steps(append, group, session_id, number, thread_ref)
            _act_on_approval(state, number, group)


def _read_list(origin: Any, listing: dict[int, list[dict]], ref: Any) -> dict | None:
    does = {n: _ACT_WORDS.get(_payload(group[0]).get("action"), "") for n, group in listing.items()}
    answers = (reply_items.APPROVE, reply_items.HOLD)
    return reply_items.read_lines(origin, listing, sent_lines.labels(ref), answers, does)


def reply_verdicts(
    *,
    session_id: str,
    load_config: Callable[[], Any],
    verified_acker: Callable[[str], dict[str, str] | None],
    append: Callable[[dict], Any],
    fallthrough: Callable[[], str],
    casework_ledger_path: str,
    acts: CaseworkActs = CASEWORK_ACTS,
    escalation_ledger_path: str | None = None,
) -> str:
    """Resolve this turn's verified reply to its casework rows and act on it.

    The second call in a turn (after the queued writes) returns the final
    confirmation, rendered from the recorded outcomes. A thread that carries a
    deadline digest goes to ``escalation_reply_ack`` whole, even though it now
    also holds casework raises (the lines a person may say are done): on a
    digest "got it" quiets, and only "done" closes. A thread with no
    casework rows is handed there unchanged too."""
    state = _REPLIES.get(session_id) if session_id else None
    if state is not None:
        if state.get("kind") == DIGEST:
            return fallthrough()
        outcomes = resume(session_id, state, acts)
        return outcomes if isinstance(outcomes, str) else _confirmed(session_id, state, outcomes)

    origin = inbound.SESSION_INBOUND_ORIGIN.get(session_id) if session_id else None
    thread_ref = getattr(origin, "conversation_id", "") or ""
    if not thread_ref or reply_items.thread_has_digest(
        escalation_ledger_path or _escalation_ledger_path(), thread_ref
    ):
        return fallthrough()
    rows = casework_ledger.read_ledger(casework_ledger_path)
    lists = _thread_lists(rows, thread_ref)
    if not lists:
        return fallthrough()
    refused = reply_items.refusal(origin, load_config)
    if refused:
        return _reply(refused, "")
    found = answered_list(lists, lambda ref: _read_list(origin, lists[ref], ref), origin.message_id)
    if isinstance(found, str):
        return found
    dispatch_ref, read = found
    listing, names = lists[dispatch_ref], sent_lines.labels(dispatch_ref)
    kept = ("writes", "unconfirmed", "steps", "steps_handles", "steps_prep", "left")
    state = {
        **{key: [] for key in (*kept, "answered", "not_recorded")},
        "unclear": read[UNCLEAR],
        "names": names,
    }
    _record(
        listing,
        read,
        casework_ledger.derive_state(rows),
        state,
        session_id=session_id,
        message_ref=reply_items.message_ref(origin),
        thread_ref=thread_ref,
        acker=verified_acker(session_id),
        append=append,
    )
    if state["writes"]:
        return queue(session_id, state, acts)
    return _confirmed(session_id, state, {})


def _confirmed(session_id: str, state: dict, outcomes: dict[str, Outcome]) -> str:
    text = render_reply_confirmation(state, outcomes)
    sent_lines.seed_provenance(session_id, text, state["names"])
    return _reply(CONFIRMED, text, steps_to_run=state["steps"])


__all__ = ["render_reply_confirmation", "reply_verdicts"]
