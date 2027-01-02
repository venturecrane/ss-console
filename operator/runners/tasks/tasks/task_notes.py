"""SMD's one page for a code-sent task that stopped, and a lost wake's reply.

STOPPED: SMD KNOWS, THE FIRM DOES NOT (Captain, 2026-11-06). When the daemon
records a drafting task held, failed or waiting on its kind's proof run, it
reads the task's row and raises ONE ``job_stopped`` alert naming the task, its
state, its stop class and its reason, saying the requester was not told, by
design. It never asks the broker to send anything for such a task; the broker
refuses those states on its own as well (``stop_note``: ``task_note_send``
answers ``not_owed``, and the binding refuses the gateway's turn), so either
side alone keeps the firm out of it, whichever of the image and the tasks bundle
reaches a seat first. #3816's fixed "we are checking it" note, sent the same
morning, is gone.

A LOST WAKE. When a DELIVER wake is lost (``proof/watch.wake_lost``), a
delivered task's reply is sent by the broker in code (``task_note_send``), so the
requester still hears about a filed document.

ONCE PER STATE. The alert is de-duplicated on the broker's reply key
(``kind:id:attempt:state``, ``watch.alert(unit=key)``): a later lost wake for a
task already paged does not page ``job_stopped`` twice, and a resumed task that
stops again pages again.

WHICH KINDS. ``WORK_KINDS`` names each kind of work whose stops page SMD here. Only the
kinds of work in ``DELIVERED_IN_CODE`` (the broker's ``reply_text.CODE_SENT_KINDS``)
have a delivered reply sent in code on a lost wake; every other kind of work is
untouched.

A TASK NOTHING TAKES (2026-12-27). A queued task of a kind with no run on the
seat and no workspace that takes it (``work_kind_proof.nothing_takes``) waits for
good. It is paged whatever its kind of work, listed in ``WORK_KINDS`` or not, and its page
carries the kind gate's words (it needs a hand finish, and why) in place of the
row's reason, which only names the kind key.

THE CHRONOLOGY (2026-11-06). Its stops page SMD here too, and its requester is
told nothing (the 2026-10-24 rule: the firm hears about a chronology only when
it is delivered). A held chronology already pages under its hold's own code
(``watch.settle``), so the kind of work calls ``tell`` for a failed one and the proof
run's wait calls it for a waiting one. Its delivered reply stays the DELIVER
turn's: a chronology is not code-sent, so a lost wake on a delivered one pages
SMD and sends nothing. Its ledger rows carry no attempt, so the page's key uses
the daemon's own count of starts.

LITIGATION (2026-11-06, the Captain's same words). A held, failed or waiting
list pages SMD here and the firm is told nothing; its delivered reply stays the
DELIVER turn's (not in ``DELIVERED_IN_CODE``). The kind of work calls ``tell`` on every
stop with what it just recorded (``recorded=``); a stop that already paged
under its own code when it was recorded (``gate_held``, ``limit_held``, any
hold class with a page code) gets no second page: one page per stop. A hold the
firm used to be asked about is labelled ``held_firm_cause`` with its class.

THE ONE QUESTION (2026-12-28). A staff reassignment moves nothing until an
administrator says yes to its list. That list, and a colleague or a case that is
not exactly one, go to the person who asked, in the broker's words
(``litigation_asks``); SMD is paged only when the email did not go.
"""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

from . import work_kinds

logger = logging.getLogger("tasks.daemon")

#: Each kind of work whose stops page here: its reply kind and the verb that reads its
#: task row ("" reads it through the kind's own ``broker.status``).
WORK_KINDS = {
    "drafting": ("drafting_task", "drafting_task_status"),
    "medchron": ("medchron_task", ""),
    "litigation": ("litigation_task", "litigation_task_status"),
}
#: The kinds of work whose delivered reply the broker sends in code on a lost wake
#: (broker ``reply_text.CODE_SENT_KINDS``).
DELIVERED_IN_CODE = frozenset({"drafting"})
#: What ``tell`` returns besides the broker's own outcomes.
NOT_OWED = "not_owed"
FAILED = "failed"
#: What a stopped task's page says the requester heard.
NOT_TOLD = "the requester was not told (by design: SMD only, while the kind of work is refined)"
REASON_MAX = 300
#: A litigation hold the firm was asked about before 2026-11-06 (broker
#: ``stop_note.LITIGATION_FIRM_HOLDS``): SMD now asks it by hand.
LITIGATION_FIRM_HOLDS = frozenset({"nothing_in_scope", "staff_unresolved", "requester_unresolved"})


def stop_class(row: dict[str, Any], work_kind: str = "") -> str:
    """The class the page names (mirrors broker ``stop_note``; the broker's own
    answer is the rule for what is sent, this only labels the page)."""
    state = str(row.get("state") or "")
    reason = str(row.get("reason") or "")
    if state == "held" and work_kind == "litigation":
        from .proof import holds

        cls = holds.classify(work_kind, reason)[0]
        return f"held_firm_cause, {cls}" if cls in LITIGATION_FIRM_HOLDS else "held"
    if state == "failed":
        return "review_held" if reason.startswith(("review_held", "refused: review_held")) else "failed"
    if state == "submitted":
        return "waiting"
    if state == "held" and row.get("revise_of"):
        return "held_revision"
    return state or "unknown"


def _paged_already(work_kind: str, row: dict[str, Any]) -> bool:
    """The stop already raised its own alert when it was recorded
    (``proof/watch.settle``): a hold whose class pages under its own code, or a
    reason that starts with a code settle pages. One page per stop (Law 11)."""
    from .proof import holds, watch

    reason = str(row.get("reason") or "")
    if row.get("state") == "held" and holds.classify(work_kind, reason)[1] is not None:
        return True
    return any(reason.startswith((c, f"refused: {c}")) for c in watch._REASON_CODES)


def _page_hand_finish(d: Any, task_id: str, kind: str, row: dict[str, Any], why: str) -> None:
    """The page for a task nothing takes: the kind gate's words first, under a key of its own, so an earlier page
    that it was waiting does not stand in for this one."""
    from .proof import watch

    state = str(row.get("state") or "?")
    detail = f"{state} ({stop_class(row, d.WORK_KIND)}): {why}; {NOT_TOLD}"
    watch.alert(d, task_id, "task_stopped", detail[:ALERT_MAX], unit=f"{kind}:{task_id}:{state}:hand_finish")


def _page_stopped(d: Any, task_id: str, kind: str, row: dict[str, Any], why: str, recorded: dict[str, Any]) -> None:
    from .proof import watch

    work_kind = getattr(d, "WORK_KIND", "")
    if recorded and _paged_already(work_kind, {**row, **{k: v for k, v in recorded.items() if v}}):
        return
    state = str(row.get("state") or "?")
    attempt = row.get("attempt") or watch._attempt(d, task_id)
    key = f"{kind}:{task_id}:{attempt}:{state}"  # broker reply_binding.reply_key
    reason = str(row.get("reason") or why)[:REASON_MAX]
    nxt = _drafting_next(d, task_id, row) if work_kind == "drafting" else ""
    head, tail = f"{state} ({stop_class(row, work_kind)}): ", f"; {NOT_TOLD}"
    if nxt:
        # The reason first, then what SMD does next, inside what the broker keeps
        # of an alert (ALERT_MAX); the full detail is in smd-needs.json.
        tail = f"; next: {nxt}{tail}"
        reason = reason[: max(60, ALERT_MAX - len(head) - len(tail))]
    watch.alert(d, task_id, "task_stopped", f"{head}{reason}{tail}", unit=key)


def owed_sets(rows: Any) -> list[str]:
    """What SMD still owes on a delivered response task (``drafting/served.py``
    rows): each set still being prepared by us, and each set SMD filed whose
    attorney has not been told (``told: false``, ``drafting/served_deliver.py``)."""
    out = []
    for r in rows or []:
        if not isinstance(r, dict) or not str(r.get("set") or "").strip():
            continue
        if r.get("status") != "filed":
            out.append(str(r["set"]))
        elif r.get("told") is False:
            out.append(f'tell the attorney: {r["set"]} filed as "{r.get("document") or ""}"')
    return out


def tell_owed(d: Any, task_id: str, rows: Any) -> bool:
    """A delivered response task with sets SMD still owes: page SMD once per
    owed list (``served_owed``), naming each. Work health lists it until SMD
    records each set and the attorney is told (``drafting/deliver_by_smd.py
    --set``, ``--told``). Never raises."""
    import hashlib

    from .proof import watch

    owed = owed_sets(rows)
    if not owed:
        return False
    detail = f"{len(owed)} owed by SMD: " + "; ".join(owed)
    unit = "owed:" + hashlib.sha256("|".join(owed).encode("utf-8")).hexdigest()[:12]
    return watch.alert(d, task_id, "served_owed", detail[:ALERT_MAX], unit=unit)


#: What the broker keeps of an alert's detail (``workspace_broker.delivery_proof.DETAIL_MAX``).
ALERT_MAX = 300
#: A drafting task's stops before spend (``drafting/served.py`` PLAN_STOPS, each
#: a failed task) and what SMD does next, one short plain line each.
DRAFTING_NEXT = {
    "served_unknown": "name the served sets (tasks.drafting.served write), then resume",
    "served_invalid": "fix the served sets (tasks.drafting.served write), then resume",
    "served_other_set": "record that set as type other, drafted by smd, then resume",
    "served_none": "no served set found (found-report.json); name them with served write, then resume",
    "served_scan": "the served set is a scan: name it with served write, then resume, or draft by hand",
    "served_ambiguous": "check found-report.json, name the sets with served write, then resume",
    "served_unnumbered": "the requests do not number 1 to N: name the set with served write, then resume",
    "served_many": "too many sets for the finder: name them with served write, then resume",
    "served_prior_draft": "a prior draft is on the matter: a revision, by hand",
    "served_amended": "amended, further or supplemental responses asked for: draft them by hand",
    "party_unknown": "name the parties in parties.json, then resume, or draft by hand",
    "form_incomplete": "the served form lacks a page: find the whole form, or draft the set by hand",
    "form_unconfirmed": "confirm the checked boxes (form-read.json; tasks.drafting.served write), then resume",
    "policy_missing": "author the firm's form_responses policy in drafting-firm.yaml, then resume",
    "rule_unplaced": "place the wording rule in form_responses.rules (apply or not), then resume",
    "rule_uncoded": "a rule the firm recorded has no code yet; finish this request by hand",
    "no_firm_exemplar": "no firm Word file for this kind, or the pin is SMD's starter: pin or accept one, then resume",
    "firm_base_unfit": "the firm's file cannot be used (reason says why): fix the pin or library, then resume",
}


def _drafting_next(d: Any, task_id: str, row: dict[str, Any]) -> str:
    """What SMD does next for a drafting stop before spend, about 80
    characters with the rule count in the task dir's smd-needs.json; "" for
    every other stop (a held ``request_incomplete`` pages SMD with its reason; the firm is told nothing)."""
    code = str(row.get("reason") or "").split(":", 1)[0].strip()
    if row.get("state") != "failed" or code not in DRAFTING_NEXT:
        return ""
    line = DRAFTING_NEXT[code]
    try:
        note = json.loads((Path(d.task_dir(task_id)) / "smd-needs.json").read_text(encoding="utf-8"))
        rules = len((note.get("wording_rules") or {}).get("rules") or [])
        line += f" (smd-needs.json, {rules} rules)"
    except (OSError, ValueError, AttributeError, TypeError):
        pass
    return line


#: The holds of a staff reassignment its requester is written to (broker ``litigation_asks.TOLD``).
ASKED_HOLDS = frozenset({"awaiting_go", "case_unresolved", "staff_unresolved"})


def asks(work_kind: str, row: dict[str, Any]) -> bool:
    """A staff reassignment's question to the person who asked: the broker sends it, and SMD is paged only when it
    did not go."""
    from .proof import holds

    if work_kind != "litigation" or row.get("state") != "held" or row.get("report") != "reassign":
        return False
    return holds.classify(work_kind, row.get("reason"))[0] in ASKED_HOLDS


def _send_reply(d: Any, task_id: str, kind: str, why: str) -> str:
    """The broker sends the task's reply in code: a delivered task whose turn is gone, or a reassignment's question."""
    from document_deliverables.seat.wire.broker_client import BrokerError
    from .proof import watch

    try:
        resp = watch._client(d)._request({"action": "task_note_send", "kind": kind, "task_id": task_id})
    except (BrokerError, OSError, AttributeError, TypeError, ValueError) as exc:
        logger.error("%s task %s: could not ask for its reply (%s): %s", d.WORK_KIND, task_id, why, exc)
        return FAILED
    return str(resp.get("outcome") or FAILED)


def tell(d: Any, task_id: str, *, why: str, recorded: dict[str, Any] | None = None, hand_finish: bool = False) -> str:
    """A stopped task (held, failed, waiting): page SMD once and send the
    requester NOTHING. A delivered task (a lost wake): have the broker send its
    reply in code. Returns the outcome (``sent``, ``already_sent``,
    ``not_owed``, ``refused`` or ``failed``). ``recorded`` is the state and
    reason the kind of work just recorded; a stop that paged under its own code then
    gets no ``job_stopped``. ``hand_finish``: nothing takes this task, so it is
    paged whatever its kind of work, with ``why`` as the page. Never raises: a kind must not lose
    its task to a page or a reply."""
    from document_deliverables.seat.wire.broker_client import BrokerError
    from .proof import watch

    name = getattr(d, "WORK_KIND", "")
    work_kind = WORK_KINDS.get(name) or (
        (work_kinds.KIND_TASK_KIND.get(name, f"{name}_task"), "") if hand_finish else None
    )
    if work_kind is None or watch.in_proof_run(d):
        return NOT_OWED
    kind, status_verb = work_kind
    try:
        if status_verb:
            row = watch._client(d)._request({"action": status_verb, "task_id": task_id}).get("job") or {}
        else:
            row = d.broker.status(task_id) or {}
    except (BrokerError, OSError, AttributeError, TypeError, ValueError) as exc:
        logger.error("%s task %s: could not read the task (%s): %s", d.WORK_KIND, task_id, why, exc)
        watch.alert(d, task_id, "task_stopped", f"{why}; the task could not be read; nothing was sent: {exc}")
        return FAILED
    if row.get("state") == "delivered":
        outcome = _send_reply(d, task_id, kind, why) if d.WORK_KIND in DELIVERED_IN_CODE else NOT_OWED
    elif asks(name, row) and (outcome := _send_reply(d, task_id, kind, why)) in ("sent", "already_sent"):
        pass
    elif hand_finish:
        _page_hand_finish(d, task_id, kind, row, why)
        outcome = NOT_OWED
    else:
        _page_stopped(d, task_id, kind, row, why, recorded or {})
        outcome = NOT_OWED
    logger.info("%s job %s: %s (%s)", d.WORK_KIND, task_id, outcome, why)
    return outcome


__all__ = ["DELIVERED_IN_CODE", "WORK_KINDS", "LITIGATION_FIRM_HOLDS", "NOT_TOLD", "asks", "stop_class", "tell"]
