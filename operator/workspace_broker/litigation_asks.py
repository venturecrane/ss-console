"""The list of what would move, and the yes it waits for (2026-12-28).

A staff reassignment's first run writes nothing. It ends held ``awaiting_go`` with its list on the job's row
(``plan_json``). When its email goes out (``job_note_send``), the broker opens one pending act that carries that list by
id (``act_staff_move``) and writes the email from the same list: every case number that moves, each case left alone with
the request's own words, the tasks, and the events, those on another case or on none named as such. A yes queues a second
job from the act (``litigation_moves``). A no, no answer in time, or a newer list for the same outgoing person ends the
act and closes the job, and nothing moves.

THE LIST IS NEVER CUT SHORT. One too long to show whole in an email is not asked about: the email says so, and no act is
opened. The two other ways a first run can stop (a colleague, or a case to keep to, that is not exactly one) are told
here or in ``fixed_wording``, and close when they are sent. The go-ahead is the only question any of these emails asks.
"""

from __future__ import annotations

import html as html_lib
import sqlite3
import time
from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

from . import hold_class
from .act_staff_move import many, move_readback, names, payload_of, shown
from .broker_context import BrokerContext
from .delivered_wording import obj
from .establishment_validation import readback_for

#: The holds a reassignment's requester is told about, in the broker's words. Every other stop is SMD's alone.
TOLD = frozenset({hold_class.AWAITING_GO, hold_class.CASE_UNRESOLVED, hold_class.STAFF_UNRESOLVED})
#: The longest list sent. A mail reader clips a message of about 100 KB, and a clipped list is not the whole list.
MAX_LIST_BYTES = 80_000
AUDIT_TYPE = "LITIGATION_JOB_FAILED"
#: Why a list stopped waiting: the word on the audit row, and the sentence on the job's.
ENDED = {
    "approved": "an administrator said yes; the move is its own job",
    "declined": "an administrator said no; nothing was moved",
    "no_answer": "nobody answered in time; nothing was moved",
    "replaced": "a newer list for the same person replaced it; nothing was moved from this one",
    "told": "the requester was told what could not be settled; nothing was moved",
}


def hold_of(row: dict[str, Any]) -> str:
    return hold_class.classify("litigation", row.get("reason"))[0]


def asks(kind: str, row: dict[str, Any] | None) -> bool:
    """A held reassignment whose requester is written to. One that came with no list to show is an ordinary stop."""
    if kind != "litigation_job" or not row or row.get("state") != "held" or row.get("report") != "reassign":
        return False
    hold = hold_of(row)
    return hold in TOLD and (hold == hold_class.STAFF_UNRESOLVED or bool(row.get("plan_json")))


#: Why a case of theirs stays, by the runner's word for it; ``attorney`` names the attorney instead.
_WHY = {
    "kind": "not in litigation",
    "not_named": "not one of the ones named",
    "no_number": "no case number, so I cannot show you which it is",
}


# ---- the words ----------------------------------------------------------------
def _scope(spec: dict[str, Any], plan: dict[str, Any]) -> str:
    kind = "litigation cases" if spec["litigation_only"] else "cases"
    text = f"This covers {names(plan['from'])}'s {_open(spec, 'and')} {kind}"
    if plan["attorneys"]:
        text += f" where the responsible attorney is {names(plan['attorneys'])}"
    if spec["keep_to"]:
        text += ", and only the ones named: " + "; ".join(f'"{shown_line(c["words"])}"' for c in spec["keep_to"])
    text += "." + "".join(f" {shown(n)} has no {_open(spec)} cases." for n in plan["idle"])
    return text + _staying(plan["outside"])


def _open(spec: dict[str, Any], join: str = "or") -> str:
    return f" {join} ".join(s.lower() for s in spec["statuses"])


def _staying(outside: list[dict[str, Any]]) -> str:
    """How many of their cases the request does not reach, and which of its limits keeps each one out."""
    if not outside:
        return ""
    why: dict[str, tuple[int, list[str]]] = {}
    for o in outside:
        reason = _WHY.get(o["why"]) or _attorney(o["attorney"])
        n, named = why.get(reason, (0, []))
        why[reason] = (n + o["n"], [*named, *o["named"]])
    rows = "\n".join(
        f"{n}: {reason}" + (f" (including {_cases(named)}, named in the request)" if named else "")
        for reason, (n, named) in why.items()
    )
    return f"\n\nTheir other cases, which stay where they are ({sum(n for n, _ in why.values())}):\n{rows}"


def _cases(numbers: list[str]) -> str:
    return ", ".join(shown(n) or "a case with no number" for n in numbers)


def _attorney(name: str) -> str:
    return f"the responsible attorney is {shown(name)}" if name else "no responsible attorney"


def _moving(plan: dict[str, Any]) -> str:
    """Every case number, by whose it is and the responsible attorney, so a wrong reading of the request shows."""
    groups: dict[tuple[str, str], list[str]] = {}
    for c in plan["cases"]:
        groups.setdefault((names(c["from"]), _attorney(c["attorney"])), []).append(shown(c["number"]))
    rows = [f"From {who}, {attorney} ({len(ns)}): {', '.join(ns)}" for (who, attorney), ns in groups.items()]
    return "\n".join(
        [f"Cases that would move ({len(plan['cases'])}):" if rows else "Cases that would move: none.", *rows]
    )


def shown_line(text: str) -> str:
    """The person's own words, whole. Only what would read as an act's tag or end the quote is changed."""
    return text.replace("[", "(").replace("]", ")").replace('"', "'")


def _left(spec: dict[str, Any], plan: dict[str, Any]) -> str:
    rows = [
        f'{_cases([c["number"]])}, because the request says "{shown_line(spec["leave"][c["index"]]["words"])}"'
        for c in plan["left"]
    ]
    more = _unsettled(spec, plan)
    return "\n".join(["Cases left alone:" if rows else "Cases left alone: none.", *rows, *more]) if rows or more else ""


def _unsettled(spec: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    """Each case the request names that is not one of theirs, or is several, and the cases a name was not checked on."""
    whose = f"{names(plan['from'])}'s {_open(spec)} cases"
    out = []
    for u in plan["unresolved"]:
        found = (
            f"it fits more than one of {whose}: {_cases(u['numbers'])}"
            if u["numbers"]
            else f"none of {whose} matches it"
        )
        out.append(f'The request says "{shown_line(spec[u["how"]][u["index"]]["words"])}": {found}.')
    if plan["unread"]:
        out.append(f"A client's name could not be read on {_cases(plan['unread'])}, so it was not checked by client.")
    return out


def _events(plan: dict[str, Any]) -> str:
    ev, who = plan["events"], names(plan["from"])
    moving = [
        f"{ev['on_cases']} on these cases" if ev["on_cases"] else "",
        f"{ev['another_case']} on a case that is not in this list" if ev["another_case"] else "",
        f"{ev['no_case']} on no case" if ev["no_case"] else "",
    ]
    out = [f"Upcoming calendar events that would move: {', '.join(m for m in moving if m) or 'none'}."]
    if ev["repeating"]:
        out.append(f"Repeating calendar events that stay with {who}, because I cannot move those: {ev['repeating']}.")
    if ev["staying"]:
        out.append(f"Upcoming calendar events that stay with {who}: {ev['staying']}.")
    return "\n".join(out)


def _until(until: float, zone: str) -> str:
    at = datetime.fromtimestamp(until, tz=ZoneInfo(zone))
    return f"{at.strftime('%I:%M %p').lstrip('0')} on {at.strftime('%A, %B')} {at.day}"


def _body(spec: dict[str, Any], plan: dict[str, Any]) -> list[str]:
    return [
        f"Here is what would move from {names(plan['from'])} to {shown(plan['to'])}. Nothing has been changed yet.",
        _moving(plan),
        _left(spec, plan),
        _scope(spec, plan),
        f"Their open tasks on these cases, including any added before the move: {plan['tasks']}.\n{_events(plan)}",
    ]


def _parts(row: dict[str, Any]) -> tuple[dict[str, Any], dict[str, Any]]:
    return obj(row, "reassign_json"), obj(row, "plan_json")


def too_long(row: dict[str, Any]) -> bool:
    return len("\n\n".join(_body(*_parts(row))).encode("utf-8")) > MAX_LIST_BYTES


def _waiting_words(row: dict[str, Any], zone: str) -> str:
    spec, plan = _parts(row)
    if too_long(row):
        return (
            f"Nothing was changed. The list of {many(len(plan['cases']), 'case')} that would move from "
            f"{names(plan['from'])} to {shown(plan['to'])} is too long to show you whole in one email, and I will not "
            "ask you to approve a list you cannot see. One responsible attorney's cases, or only the open ones, "
            "would make a shorter list."
        )
    if not row.get("ask_id") or not row.get("ask_until"):
        return ""  # no open question to ask yet: nothing may be sent
    until = (
        "If anything here should be different, tell me and I will send you a new list. This question stays open until "
        f"{_until(row['ask_until'], zone)}. With no answer by then, nothing moves."
    )
    act = readback_for(row["ask_id"], move_readback(payload_of(spec, plan)), "tool_call")
    return "\n\n".join(p for p in [*_body(spec, plan), until, act] if p)


def _case_words(row: dict[str, Any]) -> str:
    return "\n".join(["Nothing was changed.", *_unsettled(*_parts(row))])


def nothing_words(row: dict[str, Any]) -> str:
    """The reply when a first run found nothing to move, and why; "" for a row that is not one."""
    spec, plan = _parts(row)
    if not plan or row.get("answers_ask"):
        return ""
    lead = f"Nothing was changed: there is nothing to move from {names(plan['from'])} to {shown(plan['to'])}."
    return "\n\n".join(p for p in (lead, _left(spec, plan), _scope(spec, plan)) if p)


def words(row: dict[str, Any], zone: str) -> str:
    """The email for a list, or for a case that is not exactly one. "" when there is nothing true to send yet."""
    return _waiting_words(row, zone) if hold_of(row) == hold_class.AWAITING_GO else _case_words(row)


def as_html(text: str) -> str:
    """The same words with their lines kept: the mail service runs a plain reply's lines together."""
    parts = (html_lib.escape(p, quote=False).replace("\n", "<br>") for p in text.split("\n\n"))
    return "".join(f"<p>{p}</p>" for p in parts)


def seat_doc(broker: BrokerContext) -> dict[str, Any]:
    """The seat's settings, read as every act reads them."""
    if broker.establishment is None:
        raise ValueError("this broker holds no acts; no list can be asked about")
    return broker.establishment._acts._seat_config()


def zone_of(broker: BrokerContext) -> str:
    """The seat's own clock (``business_hours.timezone``), as the seat's schedules run on; unauthored is UTC."""
    hours = seat_doc(broker).get("business_hours")
    return str((hours or {}).get("timezone") or "UTC")


# ---- the question's life. Every caller holds the broker's establishment lock ----
def _act(broker: BrokerContext, ask_id: Any) -> dict[str, Any] | None:
    store = broker.establishment
    return store.pending.get(ask_id) if ask_id and store is not None and store.pending is not None else None


def is_open(act: dict[str, Any] | None) -> bool:
    if act is None or act.get("consumed_at") or act.get("declined_at") or act.get("lapsed_at"):
        return False
    return float(act["expires_at"]) >= time.time()


def answers(broker: BrokerContext, row: dict[str, Any]) -> dict[str, Any] | None:
    """The job a yes to this list queued."""
    verbs = broker.litigation
    return next(iter(verbs._db.reassignments("answering", row.get("ask_id"))), None) if verbs is not None else None


def under_way(act: dict[str, Any] | None) -> bool:
    """A yes was taken and no job answers it yet: neither over, nor open to another answer."""
    return bool(act and act.get("consumed_at") and not act.get("declined_at") and not act.get("lapsed_at"))


def end(broker: BrokerContext, row: dict[str, Any], why: str, by: str = "") -> None:
    """Stop asking: the act is over if it was still open, and the held job is closed. Nothing is moved, unless a job
    already answers the act: then the list ends as approved, whatever else was said."""
    verbs, store = broker.litigation, broker.establishment
    if verbs is None:
        return
    if answers(broker, row):
        why = "approved"
    if why != "approved" and store is not None and is_open(_act(broker, row.get("ask_id"))):
        store.act_decline(
            {"proposal_id": row["ask_id"], "declined_by": by or row["requester"], "source_ref": f"list {why}"}
        )
    if (verbs._db.read(row["id"]) or {}).get("state") != "held":
        return
    ref = verbs._audit(
        AUDIT_TYPE,
        {"job_id": row["id"], "state": "failed", "prev_state": "held", "trigger": row["trigger"], "reason": "closed",
         "closed_by": "answer", "why": why},
    )  # fmt: skip
    verbs._db.close(row["id"], ENDED[why], str(ref))


def waiting(broker: BrokerContext) -> list[dict[str, Any]]:
    verbs = broker.litigation
    return verbs._db.reassignments("waiting") if verbs is not None and verbs.ledger is not None else []


def settle(broker: BrokerContext) -> None:
    """Close every list whose question is over: a no, no answer in time, or a yes whose job is queued."""
    for row in waiting(broker):
        act = _act(broker, row["ask_id"])
        if not (is_open(act) or under_way(act)) or answers(broker, row):
            end(broker, row, "declined" if act and act.get("declined_at") else "no_answer")


def ready(broker: BrokerContext, row: dict[str, Any], request_email: str) -> dict[str, Any]:
    """The row, with its question open, so the email can be written (``request_email``: the mailbox's id of the
    email it answers)."""
    if hold_of(row) != hold_class.AWAITING_GO or too_long(row) or is_open(_act(broker, row.get("ask_id"))):
        return row
    store, verbs = broker.establishment, broker.litigation
    if store is None or verbs is None:
        raise ValueError("this broker cannot ask for a yes; nothing was sent")
    spec, plan = _parts(row)
    act = store.propose_move(
        {
            "payload": payload_of(spec, plan),
            "instructed_by": row["requester"],
            "source_ref": f"litigation job {row['id']}",
            "origin": {"kind": "graph_message", "graph_message_id": request_email},
        }
    )
    verbs._db.asked(row["id"], act["proposal_id"], act["expires_at"])
    return verbs._db.read(row["id"]) or row


def sent(broker: BrokerContext, row: dict[str, Any], went: bool) -> None:
    """After the send. A list that went is the only one open: the one it changes, and any other for the same outgoing
    person, end. A list nobody was shown leaves no question open, and a reply that asks nothing closes its job."""
    verbs = broker.litigation
    if went and not row.get("ask_id"):
        end(broker, row, "told")
    elif went:
        changes, whose = obj(row, "asked_json").get("changes"), set(_parts(row)[1]["from_ids"])
        for other in waiting(broker):
            same = other["ask_id"] == changes or whose & set(obj(other, "plan_json").get("from_ids") or [])
            if other["id"] != row["id"] and same:
                end(broker, other, "replaced", row["requester"])
    elif not went and row.get("ask_id") and verbs is not None:
        if broker.establishment is not None and is_open(_act(broker, row["ask_id"])):
            broker.establishment.act_decline(
                {"proposal_id": row["ask_id"], "declined_by": row["requester"], "source_ref": "list not sent"}
            )
        verbs._db.asked(row["id"], None, None)


def answered(db_path: str, act_id: str) -> bool:
    """A job was queued on this act's yes."""
    conn = sqlite3.connect(db_path)
    try:
        return conn.execute("SELECT 1 FROM litigation_jobs WHERE answers_ask=?", (act_id,)).fetchone() is not None
    except sqlite3.OperationalError:  # no lane on this seat, so no table and no job
        return False
    finally:
        conn.close()


def of_list(broker: BrokerContext, wanted: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The newest list whose act carries ``wanted``, with that act."""
    verbs = broker.litigation
    for row in verbs._db.reassignments("asked") if verbs is not None else []:
        act = _act(broker, row["ask_id"])
        if act is not None and act["payload"]["list"] == wanted:
            return row, act
    return None


__all__ = [
    "MAX_LIST_BYTES",
    "TOLD",
    "answered",
    "answers",
    "as_html",
    "asks",
    "end",
    "is_open",
    "nothing_words",
    "of_list",
    "ready",
    "sent",
    "settle",
    "too_long",
    "under_way",
    "waiting",
    "words",
    "zone_of",
]
