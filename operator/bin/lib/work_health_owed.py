"""Work SMD owes a firm person, as the broker recorded it (owner's ruling, 2026-11-19).

THE NO-LOOKBACK READ (shared with ``work_health_proof``'s owed served sets):

    read_open_owed(slug) -> Optional[dict]
        {"owed": [row, ...], "owed_tasks": [job, ...]}, or None when the seat
        could not be read (the caller then falls back to the windowed rows).
        row: {"id", "created_at", "kind", "request_ref", "document_class",
              "matter_number", "refusal_code", "detail", "taker", "reason",
              "deadline_at"}  (broker smd_owed table; the last three a
              hand-over's, workspace_broker/handed.py)
        job: {"id", "state", "matter_number", "message_ref", "delivery_json"}
             one DELIVERED drafting_jobs row whose delivery_json.served_sets
             has a set with status != "filed" or told != true.
        Source: the seat's ``smd_owed`` runtime kind -> broker ``smd_owed_open``
        (``workspace_broker/smd_owed.open_items``), every open row, no window.
    owed_tasks_kwargs(open_owed) -> dict
        ``{"owed_tasks": open_owed["owed_tasks"]}`` for
        ``work_health_proof.delivery_proof_items``, or ``{}`` when the read
        failed or that function does not take it yet.

The broker records the work in the step it arises (``workspace_broker/smd_owed.py``):
a drafting request refused on our side (the attorney was given the normal
acknowledgment), or a question the help guide does not answer (he was told the
Operator would research it and get back to him), or an addition to a draft whose
job had stopped (he was given the revise acknowledgment; the item names the
job, and delivering it by hand closes the item). Each is listed here until SMD closes it
in ``work-health-closed.yaml`` (``job: <owed id>``), or, for a drafting request
opened as a job and delivered by hand, until that job is delivered (the broker
stops returning it) or a job for the same request is accepted (the broker
closes it then).

SMD's own "record this rule" tasks (``rule_stated``, ``rule_needs_person``;
Captain, 2026-12-02) are listed too, so a rule is never lost, but as
:data:`KIND_RULE_TASK`: the firm person was given the one acknowledgment and
waits on nothing, so the line never says they are waiting, is never a
two-hour "still waiting" reminder to the Captain (``work_health_waiting``), and
never stands in for a reply the same email is owed (:func:`owed_refs`).

Deliberately NOT closed by a later reply (``answered_after``) or a later ok
tool call: the person was told the work is in hand. With the open read there is
no time-based drop-off at all; only when the read fails do the audit rows in
the ledger window stand in for it.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import inspect
from typing import Any, Callable, Optional

from bin.lib import seam_pull
from bin.lib import work_health_paused as paused_wh
from bin.lib.seat_names import ENDED_TASK, known_row
from bin.lib.work_health import Config, Item, hhmm, item, meta, parse_ts, reason_token, stamped
from workspace_broker.email_ref import CHAT_REF
from workspace_broker.smd_owed import INTERNAL_KINDS  # the owed kinds that are SMD's own task

CODE = "smd_owed"
KIND = "job_hand_step"
#: The item kind of SMD's own "record this rule" task: ours, nobody waiting.
KIND_RULE_TASK = "rule_to_record"
#: What a rule task's detail says since 2026-12-02 (``shared.rules_by_hand``). A rule row without it was opened
#: before then, when the person was promised a confirmation in the thread:
#: it keeps that wording (:data:`_PROMISED`) and stays a person waiting.
NO_SEND = "send them nothing"
#: The wording a rule row opened before 2026-12-02 was written for.
_PROMISED = {
    "rule_stated": (
        "A firm person stated a drafting rule or replied about one at {at} ({detail}), and was told it would be "
        "confirmed in the thread once in place. Request email {ref}.",
        "Read that email, record the rule with the administrator path, and reply in the thread by note. Then "
        "close it in work-health-closed.yaml (job: {owed}).",
    ),
    "rule_needs_person": (
        "A rule a firm person stated was read back twice with no plain yes at {at} ({detail}); they were told it "
        "will be confirmed in the thread once in place. Request email {ref}.",
        "Read the thread, confirm the rule with them by note in that thread, record it with the administrator "
        "path, then close it in work-health-closed.yaml (job: {owed}).",
    ),
}
_WHAT = {
    "drafting_waiting": (
        "A change email kept waiting for a draft will not run on its own ({detail}, kept at {at}); the "
        "requester was told we'll make those changes. Change email {ref}."
    ),
    "drafting_refused": (
        "A drafting request was refused on our side at {at} ({detail}); the attorney was given the normal "
        "acknowledgment, so the draft is owed. Request email {ref}."
    ),
    "drafting_addition": (
        "The requester added to a draft whose job had stopped, at {at} ({detail}); they were told we'll make those "
        "changes and reply when the new version is filed, so the change is owed. Addition email {ref}."
    ),
    "help_question": (
        "A firm person asked something the help guide does not answer at {at}, and was told the Operator would "
        "research it and get back to them. Request email {ref}."
    ),
    "rule_stated": (
        "Ours to record: a firm person stated a drafting rule or replied about one at {at} ({detail}). They were "
        "told we'll do it that way from now on and are waiting on nothing. Request email {ref}."
    ),
    "rule_not_recorded": (
        "A rule a firm person confirmed was not recorded at {at} ({detail}); they were told it is not recorded yet "
        "and that the Operator will reply. Request email {ref}."
    ),
    "rule_install_failed": (
        "A rule a firm person was told is recorded did not install at {at} ({detail}). Request email {ref}."
    ),
    "rule_stated_unrecorded": (
        "A drafting rule a firm person stated at {at} could not be recorded as stated ({detail}). They were told "
        "the rule is noted and are waiting on nothing, but no document uses it until we record it. Request "
        "email {ref}."
    ),
    "reply_not_fulfilled": (
        "A firm person's request was answered at {at} without what they asked ({detail}): the reply told them "
        "the Operator could not do it, or that it would look into it and reply in the thread, so the answer is "
        "owed. Request email {ref}."
    ),
    "rule_needs_person": (
        "Ours to record: a rule a firm person stated was read back twice with no plain yes at {at} ({detail}). They "
        "were told we'll do it that way from now on and are waiting on nothing. Request email {ref}."
    ),
    "ops_request": (
        "Yours to decide, asked at {at}: {detail}. Only SMD decides this (a change the Operator cannot make, "
        "or spend past an allowance), and it stays open until decided. Request email {ref}."
    ),
    "request_no_reply": (
        "A firm person's request had no reply and no job at {at}, 30 minutes or more after it arrived. "
        "Request email {ref}."
    ),
    "email_handed": (
        "The Operator left this email to someone else to finish at {at} and sent its sender nothing ({detail}). "
        "Request email {ref}."
    ),
    "records_not_handed": (
        "Work a colleague asked for was not made, seen at {at}, and nothing is working on it: {detail}. Request "
        "email {ref}."
    ),
    "negotiation_run_stuck": (
        "The negotiation watch did not finish a run, seen at {at}: {detail}. The firm was told nothing."
    ),
    "drafting_task_stopped": (
        "A drafting job stopped on a step outside what the Operator drafts at {at} ({detail}); the requester was "
        "told it is in hand, so the document is owed. Request email {ref}."
    ),
    "medchron_task_stopped": (
        "A medical chronology job stopped at {at} ({detail}); the requester was told it is in hand, so the "
        "chronology is owed. Request email {ref}."
    ),
    "demand_task_stopped": (
        "A demand job stopped at {at} ({detail}); the requester was told it is in hand, so the demand is owed. "
        "Request email {ref}."
    ),
    "workspace_task_stopped": (
        "A job the firm's workspace ran stopped at {at} ({detail}) with nothing filed; the requester was told it "
        "is in hand, so the work is owed. Request email {ref}."
    ),
}
#: A hand-over row (``workspace_broker/handed.py``): its ``taker`` says who has it now.
_WITH_WORKSPACE = "With the firm's workspace (hand-over {reason}) since {at}, due back by {due}: "
_WORKSPACE_TODO = (
    "Nothing to do while the workspace has it: if it is not delivered by {due} the seat ends it and pages SMD."
)
_COULD_NOT = "Handed to the firm's workspace ({reason}), which could not finish it; ours again: "
#: A hand-over the workspace finished and STAGED for SMD's check (document_deliverables/support/handed_staged.py):
#: nothing filed and no reply sent. ONE RULE: listed while the row is open and the workspace's, whatever ends
#: it (the finish, the row ended back to SMD, delivered another way), and a MISS once it has waited past
#: STAGED_AFTER. The seat's deadline for it is the longer staged one (handover.STAGED_DEADLINE).
STAGED_AFTER = timedelta(hours=1)
KIND_STAGED = "handover_staged_waiting"
_STAGED = (
    "Done by the firm's workspace ({reason}) and staged for SMD's check at {staged}: nothing is filed and no "
    "reply is sent until it is checked: "
)
_STAGED_MISS = (
    "MISS: done by the firm's workspace ({reason}) and staged for SMD's check at {staged}, {late} minutes ago, "
    "and not checked yet, so the firm has no answer: "
)
_STAGED_TODO = (
    "Open a session on the firm's workspace (ops <client>): it takes the row's waiting task, which names "
    "~/workrunner/{owed}/staged/staged.json and the one finish command. With no staged.json its save was cut short: "
    "go on with document_deliverables.support.hand_finish save {owed}. If the check fails, end the row back "
    "to SMD with document_deliverables.support.hand_closed (--end-row) and do it by hand. The seat ends it at {due}."
)
#: How long a hand-over row may wait with the workspace before its first read (the claim, ``claimed_at``) and
#: still be on its way: the tick offers it every 10 minutes, behind at most a live document job. Past this, a row
#: never started is a MISS, flagged as its own new line so a stuck hand-over never sits under "nothing to do".
NOT_STARTED_AFTER = timedelta(minutes=60)
KIND_NOT_STARTED = "handover_not_started"
RANK_NOT_STARTED = 21
_NOT_STARTED = (
    "MISS: handed to the firm's workspace ({reason}) at {at} and not started there {late} minutes later, so "
    "nothing is working on it: "
)
_NOT_STARTED_TODO = (
    "Read ~/logs/finisher-tick.log on smd-ops for this row's id: is the workspace's Machine up, is the hand-over "
    "reason listed in its handover.reasons (ops-machine/workspaces.json), and has the seat filled the row's thread "
    "(conversation_id)? Fix what stopped it; the tick takes the row on its next run. If it will not run before its "
    "deadline ({due}), the seat ends it and pages."
)
#: New drafting the seat holds until the firm approves a higher amount for the cycle (workspace_broker/
#: drafting_usage_seat.py). Its own kind: nobody waits on SMD, so it is never a miss and never a reminder.
KIND_AWAITING = "waiting_on_firm"
_AWAITING = "Drafting asked for at {at} waits for the firm to approve a higher amount for this billing cycle. Request email {ref}."
_AWAITING_TODO = "Nothing: it starts by itself once the firm approves, or when the next cycle begins."
_TODO = {
    "drafting_waiting": (
        "Make the change by hand on the draft that job filed (runbook drafting-deliver-by-smd), or resume the job "
        "if it failed; the line clears when the change runs or is owed. Close it in work-health-closed.yaml "
        "(job: {owed}) if it is answered another way."
    ),
    "rule_needs_person": (
        "Read the thread and record the rule with the administrator path. Send the firm nothing about it. Then "
        "close it in work-health-closed.yaml (job: {owed})."
    ),
    "rule_not_recorded": (
        "Record the rule, answer in that thread through the SMD note lane, then close it in "
        "work-health-closed.yaml (job: {owed})."
    ),
    "rule_install_failed": (
        "Install the rule (or tell them in that thread through the SMD note lane that it is not in force), then "
        "close it in work-health-closed.yaml (job: {owed})."
    ),
    "drafting_addition": (
        "Make the change by hand: draft job {job} with what that email asks, file the new version in the matter, "
        "then record it with tasks.drafting.deliver_by_smd {job} (runbook drafting-deliver-by-smd; it emails the "
        "attorney only with --notify, once the files are on the matter); recording that delivery closes this. "
        "Close it in work-health-closed.yaml (job: {owed}) if it is answered another way."
    ),
    "drafting_refused": (
        "Fix the cause, or draft and file it by hand: open it as a job (workspace_broker.smd_owed open-task {owed}, "
        "runbook drafting-deliver-by-smd), then record it with tasks.drafting.deliver_by_smd {owed} (it emails the "
        "attorney only with --notify, once the files are on the matter). Close it in "
        "work-health-closed.yaml (job: {owed}) if it is answered another way."
    ),
    "ops_request": (
        "Decide it: reply to its card (subject carries the [ops] tag) with done or no, and the firm is told "
        "your answer. It closes by itself when that answer is recorded, or when SMD's note in its thread "
        "answers it. If work delivered for the firm already answered it, close it in work-health-closed.yaml "
        "(job: {owed}) and send the firm nothing."
    ),
    "reply_not_fulfilled": (
        "Do what they asked and answer in that thread through the SMD note lane, then close it in "
        "work-health-closed.yaml (job: {owed})."
    ),
    "email_handed": (
        "The item's note says what was done and what is left. Finish that and answer in that thread through the SMD "
        "note lane, leaving any part the note says SMD answers to its own item, then close it in "
        "work-health-closed.yaml (job: {owed})."
    ),
    "records_not_handed": (
        "Answer in that thread with what they asked for, then close it in work-health-closed.yaml "
        "(job: {owed}). Then see why: work asked for after its email's request was finished or with a person is "
        "not handed over, and the workspace may have left some out; for papers, the seat's handed_reasons switch in kind-proofs.yaml, or an email with no internet message id."
    ),
    "negotiation_run_stuck": (
        "A run that was ended needs only its cause found, on the firm's workspace. A run that began entering its "
        "offers is finished by the seat itself when a later run comes, its entry and its emails once: if it is still "
        "running after one, find why the seat could not write to the firm's system. Then close it in "
        "work-health-closed.yaml (job: {owed})."
    ),
    "help_question": (
        "Answer in that thread through the SMD note lane (it sends from the Operator's mailbox), then close it in "
        "work-health-closed.yaml (job: {owed})."
    ),
    "rule_stated_unrecorded": (
        "Read that email and record the rule now (runbook smd-records-client-rule); recording it closes this. "
        "Send the firm nothing about it. Close it in work-health-closed.yaml (job: {owed}) if it is not a rule."
    ),
    "rule_stated": (
        "Read what they wrote and do as the detail says, with the administrator path. Send the firm nothing about it. Then "
        "close it in work-health-closed.yaml (job: {owed})."
    ),
}


def read_open_owed(slug: str, client: Any = None) -> Optional[dict[str, Any]]:
    """The seat's open owed items and owed served-set jobs, no lookback; None
    when they could not be read. Never raises."""
    try:
        client = client or seam_pull.seam_client_from_env(slug)
        if client is None:
            return None
        page = client.read_page("smd_owed")
    except Exception:  # noqa: BLE001 - unread is None, never "nothing owed"
        return None
    if not isinstance(page, dict) or page.get("unavailable"):
        return None
    owed = [known_row(r) for r in page.get("entries") or [] if isinstance(r, dict)]
    tasks = [r for r in page.get("owed_tasks") or [] if isinstance(r, dict)]
    return {"owed": owed, "owed_tasks": tasks, "finished": page.get("finished") or {}}


def owed_refs(open_owed: Optional[dict]) -> frozenset[str]:
    """The request emails of the seat's open owed items: a could-not reply to
    one is listed as that owed item, not a second time as a could-not line. SMD's
    own rule tasks owe the person nothing, so they never hide a could-not line. Each item under both ids it has: a
    reply's line names the mailbox's."""
    rows = (open_owed or {}).get("owed") or []
    return frozenset(
        str(ref)
        for r in rows
        if isinstance(r, dict)
        for ref in (r.get("request_ref"), r.get("request_graph_id"))
        if ref and str(r.get("kind") or "") not in INTERNAL_KINDS | {"ops_request"}
    )


def owed_tasks_kwargs(open_owed: Optional[dict], fn: Optional[Callable[..., Any]] = None) -> dict[str, Any]:
    """``{"owed_tasks": ...}`` for ``delivery_proof_items`` when the read worked
    and ``fn`` takes it, else ``{}`` (the windowed rows stand in)."""
    if open_owed is None:
        return {}
    if fn is not None and "owed_tasks" not in inspect.signature(fn).parameters:
        return {}
    return {"owed_tasks": open_owed["owed_tasks"]}


def _line(
    seat: str, owed_id: str, ts: datetime, md: dict, now: Optional[datetime] = None, paused: bool = False
) -> Item:
    kind = str(md.get("kind") or "")
    what = _WHAT.get(kind, "SMD owes a firm person an answer, recorded at {at} ({detail}). Request email {ref}.")
    todo = _TODO.get(
        kind, "Answer it through the SMD note lane, then close it in work-health-closed.yaml (job: {owed})."
    )
    detail = str(md.get("detail") or "no detail").rstrip(".")
    reason, taker = str(md.get("reason") or ""), str(md.get("taker") or "")
    due = parse_ts(md.get("deadline_at"))
    promised = kind in INTERNAL_KINDS and kind in _PROMISED and NO_SEND not in detail
    if promised:  # opened before 2026-12-02: the person was promised a confirmation
        what, todo = _PROMISED[kind]
    ended = ENDED_TASK.search(detail)
    ref = str(md.get("request_ref") or "(none recorded)")
    fill = {
        "at": hhmm(ts),
        "detail": detail,
        "ref": f"(none: they said it in a chat, {ref})" if ref.startswith(CHAT_REF) else ref,
        "owed": owed_id,
        "job": ended.group(1) if ended else "(the job named in the detail)",
        "reason": reason,
        "due": hhmm(due) if due is not None else "(no deadline recorded)",
    }
    late = (now - ts) if now is not None else timedelta(0)
    if taker == "workspace" and md.get("hold_at"):
        return item(seat, KIND_AWAITING, f"owed:{owed_id}", ts, _AWAITING.format(**fill), _AWAITING_TODO, task=owed_id)
    if (
        reason
        and taker == "workspace"
        and not md.get("claimed_at")
        and late >= NOT_STARTED_AFTER
        and "claimed_at" in md
    ):
        fill["late"] = int(late.total_seconds() // 60)
        miss = item(
            seat,
            KIND_NOT_STARTED,
            f"owed:{owed_id}:not_started",
            ts,
            (_NOT_STARTED + what).format(**fill),
            _NOT_STARTED_TODO.format(**fill),
            task=owed_id,
        )
        miss.rank = RANK_NOT_STARTED  # beside a stuck job, ahead of the owed work it stands for
        return miss
    if paused and reason and taker == "workspace":
        # Its own kind: not the Captain's "still waiting" reminder, which asks for it to be finished (work_health_waiting).
        at_rest = item(seat, paused_wh.KIND, f"owed:{owed_id}", ts, what.format(**fill), "", task=owed_id)
        return paused_wh.waits(at_rest)
    staged = parse_ts(md.get("staged_at")) if md.get("staged_at") else None
    if reason and taker == "workspace" and staged is not None:
        return _staged_line(seat, owed_id, ts, what, fill, staged, now)
    if reason and taker == "workspace":
        what, todo = _WITH_WORKSPACE + what, _WORKSPACE_TODO
    elif reason:
        what = _COULD_NOT + what
    kind_of_item = KIND_RULE_TASK if kind in INTERNAL_KINDS and not promised else KIND
    return item(seat, kind_of_item, f"owed:{owed_id}", ts, what.format(**fill), todo.format(**fill), task=owed_id)


def _staged_line(
    seat: str, owed_id: str, ts: datetime, what: str, fill: dict, staged: datetime, now: Optional[datetime]
) -> Item:
    """A staged hand-over row: waiting on SMD's check; a MISS past :data:`STAGED_AFTER`."""
    waited = (now - staged) if now is not None else timedelta(0)
    fill = {**fill, "staged": hhmm(staged), "late": int(waited.total_seconds() // 60)}
    if waited >= STAGED_AFTER:
        miss = item(seat, KIND_STAGED, f"owed:{owed_id}:staged", staged, (_STAGED_MISS + what).format(**fill),
                    _STAGED_TODO.format(**fill), task=owed_id)  # fmt: skip
        miss.rank = RANK_NOT_STARTED  # beside a stuck job: a finished answer nobody has let out
        return miss
    return item(seat, KIND, f"owed:{owed_id}", ts, (_STAGED + what).format(**fill), _STAGED_TODO.format(**fill),
                task=owed_id)  # fmt: skip


def smd_owed_items(
    seat: str,
    rows: list[dict],
    cfg: Config,
    now: datetime,
    closed: Optional[set[tuple[str, str]]] = None,
    open_owed: Optional[dict] = None,
    paused: bool = False,
) -> list[Item]:
    """One line per open owed item (keyed on its id, so the email names it new
    once and then as still open). From the broker's open read when given; else
    from the ledger window's audit rows. ``paused``: the client has the Operator
    paused, so what the workspace has waits on their resume."""
    proven: dict[str, datetime] = {}
    owed: dict[str, tuple[datetime, dict]] = {}
    for ts, row in stamped(rows):
        md = meta(row)
        owed_id = str(md.get("task_id") or "")
        if row.get("action_type") == "DELIVERY_PROVEN" and owed_id:
            proven[owed_id] = ts
        elif open_owed is None and row.get("action_type") == "DELIVERY_PROOF_FAILED":
            if reason_token(md.get("code")) == CODE and owed_id:
                owed.setdefault(owed_id, (ts, md))
    for row in (open_owed or {}).get("owed") or []:
        ts = parse_ts(row.get("created_at"))
        if row.get("id") and ts is not None:
            owed.setdefault(str(row["id"]), (ts, row))
    return [
        _line(seat, owed_id, ts, md, now, paused)
        for owed_id, (ts, md) in owed.items()
        if not (closed and (seat, owed_id) in closed) and not (owed_id in proven and proven[owed_id] >= ts)
    ]


__all__ = [
    "CODE",
    "INTERNAL_KINDS",
    "KIND",
    "KIND_AWAITING",
    "KIND_NOT_STARTED",
    "KIND_RULE_TASK",
    "KIND_STAGED",
    "NOT_STARTED_AFTER",
    "STAGED_AFTER",
    "NO_SEND",
    "owed_tasks_kwargs",
    "owed_refs",
    "read_open_owed",
    "smd_owed_items",
]
