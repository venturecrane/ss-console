"""A person answers a deadline digest, and each line is handled as they meant.

The digest's send raises each closable task line as a casework ``proposed`` row with
payload action ``complete`` (ss-console ``dispatch_envelope.casework_raises`` ->
:mod:`shared.casework_raises`), joined to the sent message by ``dispatch_ref`` and the
broker-stamped thread. "Done" approves that line under the replier's authored name,
which authorizes exactly one ``update_task`` write, replayed by the trust gate from the
stored payload (:mod:`shared.casework_acts`); the model supplies no id and composes no
sentence.

WHAT EACH LINE GETS, by what the person said to it (:func:`.reply_items.read_lines`):

* done, and the line is a task the digest raised: ``approved`` + the write;
* done, and the line cannot close: quieted, and told why. It is a date, or a group
  (one number over several tasks), or a task with no raise (no owner could be resolved
  at send time), or the replier has no authored name (the ledger refuses an anonymous
  approval of a complete);
* in hand: quieted for the firm's snooze window, an ``acked`` row through the broker's
  ``escalation_event_append`` as the legacy ``ack_token`` path writes it (that path
  stays, so codes already in inboxes keep working);
* hold: nothing written, and told it is left;
* unclear: nothing written, and told which line was not understood;
* not an answer: nothing written, and nothing said.

The FIRST call writes every ack and every approval and decides every sentence, so the
acks stand even if the turn never calls back; the second call (after the queued writes)
only renders.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from typing import Any

from core.gatekeeper import inbound

from shared import casework_ledger, escalation_ledger, sent_lines
from shared.casework_acts import CASEWORK_ACTS, CaseworkActs, Outcome
from shared.digest_reply_ref import valid_digest_number
from shared.reply_reader import UNCLEAR

from . import reply_items
from .casework_reply import _again, _answered, _row_event, _write_for
from .casework_rules import (
    _REPLIES,
    CONFIRMED,
    DIGEST,
    _append,
    _reply,
    answered_list,
    confirm,
    landed,
    not_for_a_list,
    queue,
    resume,
)

NOT_A_DIGEST_REPLY = "not_a_digest_reply"

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {},
    "required": [],
    "additionalProperties": False,
}

DESCRIPTION = (
    "Record a person's plain-word reply to a deadline email, in whatever words they "
    "used. Takes NO arguments: the reply, its sender, the email it answers and the "
    "numbered items are all read from the verified inbound message and the ledger. "
    "Call it once when a rostered person replies to a [Deadlines] email without an "
    "ACK- code, then send the returned confirmation_text back to them verbatim (send "
    "nothing when it is empty). A status of not_an_answer means the email is not about "
    "the list: handle it as any other email."
)

#: Said of a line whose answer was not understood.
_UNSURE = "I couldn't tell whether {lines} {are} done"

_OWNER_RE = re.compile(r";\s*owner\s+(.+?)\s*$")


def _complete_raises(
    rows: list[dict], thread_ref: str, dispatch_ref: object
) -> dict[int, list[dict]]:
    """``{n: [proposed complete rows]}`` the digest's send wrote on this thread."""
    found: dict[int, list[dict]] = {}
    for row in rows:
        payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
        if (
            row.get("event") != "proposed"
            or row.get("skill") != casework_ledger.COMPLETE_SKILL
            or (row.get("thread_ref"), row.get("dispatch_ref")) != (thread_ref, dispatch_ref)
            or row.get("kind") != "task"
            or payload.get("action") != "complete"
        ):
            continue
        number = row.get("n")
        if valid_digest_number(number) and row.get("item_key"):
            found.setdefault(number, []).append(row)
    return found


def _awaiting_write(states: dict, row: dict, message_ref: str) -> bool:
    """This line was approved and its write never landed or failed: a turn
    that lost its tools (a connector that did not come back after a restart,
    2026-10-01 on the pilot) left the authorization open. A second "done" then
    runs the same write again rather than answering "I already had your
    answer" over a task Smokeball still shows open. A repeat of the message that
    approved it is not a second "done". The broker still consumes
    the one authorization with the one outcome, so this cannot write twice."""
    state = states.get(row.get("item_key"))
    decision = state.authorized_decision if state is not None else None
    return (
        state is not None
        and state.authorization == "approved"
        and decision is not None
        and (decision.thread_ref, decision.n) == (row.get("thread_ref"), row.get("n"))
        and message_ref not in decision.answered_in
    )


def _owner_name(row: dict) -> str:
    payload = row.get("payload") if isinstance(row.get("payload"), dict) else {}
    match = _OWNER_RE.search(str(payload.get("reason") or ""))
    return match.group(1) if match else ""


# ---------------------------------------------------------------------------
# The sentences (authored constants; values from the ledger and the sent lines)
# ---------------------------------------------------------------------------


def _period(snooze_days: int | None) -> str:
    if snooze_days is None:
        return "for now"
    return f"for {snooze_days} day" + ("" if snooze_days == 1 else "s")


def _explain(kind: str | None, group: bool, number: int, names: dict, period: str) -> str:
    """Why a completion could not close this line, and what happened instead."""
    who = sent_lines.name_numbers([number], names)
    if kind == "date":
        return f"{who} is a date; it clears when it passes. Quiet {period}."
    if group:
        return (
            f"{who} covers several items; I can't close a group from a reply. "
            f"Quiet {period}; close the finished ones in Smokeball."
        )
    return (
        f"I can't close {who} from here: nobody is set on the matter in Smokeball and I "
        f"have no staff record for you. Quiet {period}."
    )


_NO_NAME = "I have no authored name for you on this seat, so I can't close {who} from a reply; it is quiet {period}."


def render_digest_confirmation(state: dict, outcomes: dict[str, Outcome]) -> str:
    """What closed, what could not and why, what went quiet, then the rest
    (:func:`.casework_rules.confirm`). Every value is a sent label or a ledger fact."""
    names = state["names"]
    written, failed = landed(state, outcomes)
    parts: list[str] = []
    if written:
        closed = sorted(n for n, _ in written)
        parts.append(f"Closed {sent_lines.name_numbers(closed, names)}.")
        owners = {state["owners"].get(n) for n in closed} - {None, "", state["acker_name"]}
        parts += [f"Recorded in Smokeball under {owner}." for owner in sorted(owners)]
    parts += [state["explained"][n] for n in sorted(state["explained"])]
    if state["acked"]:
        verb = "is" if len(state["acked"]) == 1 else "are"
        quiet = sent_lines.name_numbers(state["acked"], names)
        parts.append(f"{quiet} {verb} quiet {state['period']}.")
    return confirm(state, parts, failed, _UNSURE)


def _confirmed(session_id: str, state: dict, outcomes: dict[str, Outcome]) -> str:
    text = render_digest_confirmation(state, outcomes)
    sent_lines.seed_provenance(session_id, text, state["names"])
    return _reply(CONFIRMED, text)


# ---------------------------------------------------------------------------
# The tool
# ---------------------------------------------------------------------------


def _close(
    state: dict,
    number: int,
    raised: list[dict],
    cw_states: dict,
    *,
    session_id: str,
    message_ref: str,
    acker: dict[str, str],
    append: Callable[[dict], Any],
) -> None:
    """Approve one finished line once, and queue the write that approval authorizes."""
    if not all(_awaiting_write(cw_states, row, message_ref) for row in raised):
        if all(_answered(cw_states, row, message_ref) for row in raised):
            _again(state, number, raised, cw_states)
            return
        recorded = True
        for row in raised:
            event = _row_event(
                "approved",
                row,
                session_id,
                n=number,
                thread_ref=row["thread_ref"],
                decided_by=acker,
                message_ref=message_ref,
            )
            recorded = _append(append, event) and recorded
        if not recorded:
            state["not_recorded"].append(number)
            return
    for row in raised:
        write = _write_for(row)
        if write is None:
            state["not_recorded"].append(number)
        else:
            state["writes"].append((number, write))
            state["owners"][number] = _owner_name(row)


def escalation_reply_ack(
    *,
    session_id: str,
    load_config: Callable[[], Any],
    verified_acker: Callable[[str], dict[str, str] | None],
    broker_request: Callable[[dict], dict],
    ledger_path: str,
    casework_ledger_path: str,
    casework_append: Callable[[dict], Any],
    acts: CaseworkActs = CASEWORK_ACTS,
) -> str:
    """Resolve this turn's verified reply to its digest and act on what it says.

    Every input is injected by the plugin; nothing comes from the model. Returns
    ``{status, confirmation_text}`` as JSON, with ``writes`` while queued task
    writes run."""
    state = _REPLIES.get(session_id) if session_id else None
    if state is not None and state.get("kind") == DIGEST:
        outcomes = resume(session_id, state, acts)
        return outcomes if isinstance(outcomes, str) else _confirmed(session_id, state, outcomes)
    origin = inbound.SESSION_INBOUND_ORIGIN.get(session_id) if session_id else None
    refused = reply_items.refusal(origin, load_config)
    if refused:
        return _reply(refused, "")
    thread_ref = origin.conversation_id or ""
    events = escalation_ledger.read_ledger(ledger_path) if thread_ref else []
    lists = reply_items.digests(events, thread_ref)
    if not lists:
        return not_for_a_list(NOT_A_DIGEST_REPLY)
    answers = (reply_items.DONE, reply_items.HOLD, reply_items.IN_HAND)
    found = answered_list(
        lists,
        lambda ref: reply_items.read_lines(origin, lists[ref], sent_lines.labels(ref), answers),
        origin.message_id,
    )
    if isinstance(found, str):
        return found
    dispatch_ref, read = found
    digest, names = lists[dispatch_ref], sent_lines.labels(dispatch_ref)

    acker = verified_acker(session_id)
    quieted = [*read[reply_items.DONE], *read[reply_items.IN_HAND]]
    state = {
        "kind": DIGEST,
        "names": names,
        "period": _period(reply_items.one_snooze(digest, quieted)),
        "acker_name": (acker or {}).get("name"),
        "owners": {},
        "explained": {},
        "left": read[reply_items.HOLD],
        "unclear": read[UNCLEAR],
        **{key: [] for key in ("writes", "unconfirmed", "answered", "not_recorded")},
    }
    rows = casework_ledger.read_ledger(casework_ledger_path)
    _finish(
        state,
        read[reply_items.DONE],
        digest,
        casework_ledger.derive_state(rows),
        raises=_complete_raises(rows, thread_ref, dispatch_ref),
        kinds=sent_lines.kinds(dispatch_ref),
        session_id=session_id,
        message_ref=reply_items.message_ref(origin),
        acker=acker,
        append=casework_append,
    )
    acked, failed = reply_items.ack_numbers(
        digest,
        sorted([*read[reply_items.IN_HAND], *state["explained"]]),
        session_id=session_id,
        acker=acker,
        broker_request=broker_request,
    )
    state["acked"] = [n for n in acked if n not in state["explained"]]
    for number in failed:
        state["explained"].pop(number, None)
        state["not_recorded"].append(number)
    return queue(session_id, state, acts) if state["writes"] else _confirmed(session_id, state, {})


def _finish(
    state: dict,
    done: list[int],
    digest: dict[int, dict[str, dict]],
    cw_states: dict,
    *,
    raises: dict[int, list[dict]],
    kinds: dict[int, str],
    session_id: str,
    message_ref: str,
    acker: dict[str, str] | None,
    append: Callable[[dict], Any],
) -> None:
    """Close each finished line that can close; the others are explained, and then quieted."""
    names, period = state["names"], state["period"]
    for number in done:
        raised, group = raises.get(number, []), len(digest[number]) > 1
        if raised and not group and acker is not None:
            _close(
                state,
                number,
                raised,
                cw_states,
                session_id=session_id,
                message_ref=message_ref,
                acker=acker,
                append=append,
            )
        elif raised and acker is None:
            who = sent_lines.name_numbers([number], names)
            state["explained"][number] = _NO_NAME.format(who=who, period=period)
        else:
            state["explained"][number] = _explain(kinds.get(number), group, number, names, period)


__all__ = ["DESCRIPTION", "SCHEMA", "escalation_reply_ack", "render_digest_confirmation"]
