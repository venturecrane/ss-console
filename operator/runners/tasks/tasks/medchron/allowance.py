"""SMD decides a chronology that would overrun the firm's cycle page allowance.

    python -m tasks.medchron.allowance approve <task_id> --by "<name>" [--pages N] [--dry-run]
    python -m tasks.medchron.allowance decline <task_id> --by "<name>" [--dry-run]
    python -m tasks.medchron.allowance resume-limit <task_id> --by "<name>" [--dry-run]
    python -m tasks.medchron.allowance approved <task_id>     (read only: the pages approved for the task)

A task the firm's workspace took and held on the allowance (``workspace.py``
``hold-allowance``, 2026-12-07) is approved and declined the same way: approve
writes the same approval file and the same billable approval row, through the
record that puts the task back ``running`` in the workspace, and wakes no daemon.
    python -m tasks.medchron.allowance credit --pages N --by "<name>" --why "<reason>" [--job <task_id>] [--dry-run]

Root only, on the seat, with the tasks venv's python: the same uid and
environment as the runner daemon (``SMD_WORKSPACE_BROKER_SOCKET``,
``CUSTOMER_SLUG``, ``SMD_TASKS_RUN_DIR``), like ``deliver_by_smd``.

WHY (2026-10-28). A unit whose pages do not fit what is left of the cycle's
allowance holds before its first paid stage (``limits.check_before_first_paid``)
and the firm hears nothing (a held chronology sends nothing).
Until now SMD's page said only ``limit_held`` with the hold sentence, and there
was no way to act on it: ``medchron_task_resume`` refuses a limit hold, so the
task sat held until the cycle turned. The alert now carries the figures a
decision needs, and these two commands are the decision:

* **approve** resumes the held task with an approved overage: up to ``--pages``
  (default: the overrun the hold reported) more pages pass the PAGE check for
  this task. The dollar limits (``per_job_cap_usd``, ``monthly_budget_usd``)
  still bind on every paid stage and every paid call. The approval is written
  to the task dir (``allowance-approval.json``, which the driver reads), and the
  broker's resume writes the task's ``MEDCHRON_TASK_RUNNING`` audit row with the
  approved pages, who approved and when: the record the overage is billed from.
* **decline** ends the task (ledger ``failed``, debiting only the pages of the
  units that finished) and pages SMD that it did. It writes NO requester wake:
  the chronology skill has no authored wording for a declined or held
  chronology (its DELIVER mode sends nothing on any stop), and the broker
  refuses a stopped chronology its reply. So the requester has NOT been told,
  and the alert says so; telling her is SMD's, until wording is authored.

* **credit** (2026-10-29) waives ``--pages`` from the cycle page allowance:
  a correction of SMD's own miss is not the firm's to pay for. The cycle the
  credit is written in charges that many fewer pages (floored at 0); another
  cycle is untouched; documents and cents are untouched (the cents are SMD's
  real cost). With ``--job`` the credit is also that task's own headroom when
  the runner meters it, so a correction does not hold on waived pages. The
  broker writes the credit row and a ``MEDCHRON_ALLOWANCE_CREDITED`` audit row
  (pages, who, the task): the record billing reads. Keep ``--why`` free of
  patient names; it is stored on the seat, never shown on the console.

What approve and decline refuse: a task not held on the page allowance; a task the daemon is
running or has queued; a decision already recorded for this hold. Approve also
refuses (2026-12-05) when the hold's projected cost of reading the pages would not
fit the month's ``monthly_budget_usd`` or the task's cap: approved, the task would
hold on that dollar limit instead, so the limit is raised first and the task
waits in this hold meanwhile.

* **resume-limit** (2026-12-06) is for a task that held on ``monthly_budget_usd``
  or ``per_job_cap_usd`` anyway (the real cost ran past the projection). Raise
  the limit in the firm's ``medchron-firm.yaml`` first; it refuses until the held
  step's projected cost fits the live limits (a hold that stopped mid-stage, at a
  paid call, recorded no projection: it is checked only for the limit no longer
  being reached, and may hold again at no cost), then resumes the task at the stage
  it held (finished stages and their paid work are kept) through the broker's
  ``medchron_task_resume`` with ``limit_raised_by``. The runner re-checks both
  limits before every paid stage and call.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from records_contract import both_names

from .. import run_record
from ..limits import ALLOWANCE_SETTING, BUDGET_SETTING, CAP_SETTING
from ..resume import MARKER_PREFIX

APPROVAL_FILE = "allowance-approval.json"
#: The two commands, as the alert prints them for one task.
APPROVE_CMD = "python -m tasks.medchron.allowance approve {job} --by NAME"
DECLINE_CMD = "python -m tasks.medchron.allowance decline {job} --by NAME"
DECLINED_REASON = (
    f"{ALLOWANCE_SETTING}: declined by SMD; the package exceeds the cycle's allowance and was not "
    "finished; the requester has not been told"
)


class Refused(RuntimeError):
    """This decision cannot be recorded; the message says why."""


# ---- the approval file the driver reads --------------------------------------
def _approvals(task_dir: Path) -> list[dict[str, Any]]:
    try:
        data = json.loads((Path(task_dir) / APPROVAL_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    rows = data.get("approvals") if isinstance(data, dict) else None
    return [r for r in rows or [] if isinstance(r, dict)]


def approved_pages(task_dir: Path) -> int:
    """Every page SMD approved past the allowance for this task, summed. An
    unreadable file is no approval: the page check stays as the firm set it."""
    total = 0
    for r in _approvals(task_dir):
        p = r.get("pages")
        if isinstance(p, int) and not isinstance(p, bool) and p > 0:
            total += p
    return total


def write_approval(task_dir: Path, *, pages: int, by: str, attempt: int, at: str | None = None) -> Path:
    rows = _approvals(task_dir)
    stamp = at or time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    rows.append({"pages": int(pages), "by": by, "at": stamp, "attempt": int(attempt)})
    p = Path(task_dir) / APPROVAL_FILE
    p.write_text(json.dumps({"approvals": rows}, sort_keys=True), encoding="utf-8")
    return p


# ---- the hold, at the daemon's settle -----------------------------------------
def _figures(outcomes: list[Any]) -> dict[str, int] | None:
    for o in outcomes:
        fig = o.get("allowance") if isinstance(o, dict) else None
        if isinstance(fig, dict) and all(isinstance(fig.get(k), int) for k in ("pages", "remaining", "over")):
            return {k: int(fig.get(k) or 0) for k in ("pages", "remaining", "over", "projected_cents")}
    return None


def _envelope(d: Any, task_id: str) -> dict[str, Any]:
    try:
        env = both_names.read_json(d.task_dir(task_id) / "envelope.json")
    except (OSError, ValueError):
        return {}
    return env if isinstance(env, dict) else {}


def _matter_number(d: Any, task_id: str) -> str:
    return str((_envelope(d, task_id).get("matter") or {}).get("number") or "?")


def alert_detail(task_id: str, matter: str, fig: dict[str, int]) -> str:
    """SMD's page for an allowance hold. Ids, the matter NUMBER and counts
    only, never a name, a file name or a DOB. Cost rides as integer cents, the
    audit ledger's own money unit (``review_cents``), never as dollar text."""
    return (
        f"allowance hold: matter {matter}; the task reads {fig['pages']:,} pages, {fig['remaining']:,} remain, "
        f"over by {fig['over']:,}; projected_cents {fig['projected_cents']:,}. "
        f"Approve: {APPROVE_CMD.format(job=task_id)} | Decline: {DECLINE_CMD.format(job=task_id)}"
    )


def on_hold(d: Any, task_id: str, outcomes: list[Any], reason: str) -> str | None:
    """For ``watch.settle``: the alert detail for a page-allowance hold, with
    its figures kept in the daemon state for ``approve``'s default. None for
    any other hold, which pages exactly as it did."""
    if getattr(d, "WORK_KIND", "") != "medchron" or not reason.startswith(ALLOWANCE_SETTING):
        return None
    fig = _figures(outcomes)
    if fig is None:
        return None
    attempt = int(d._daemon_state(task_id).get("attempts") or 1)
    d._write_state(task_id, allowance_hold={**fig, "attempt": attempt})
    return alert_detail(task_id, _matter_number(d, task_id), fig)


# ---- the decisions --------------------------------------------------------------
#: The reason of a task the firm's workspace runs while it waits for SMD's approval of
#: pages past the allowance (``workspace_task.hold_allowance``). The row stays
#: ``running``: the ops machine's pickup re-offers only a ``workrunner`` row.
WORKSPACE_WAITING = "workrunner: waiting on page allowance approval"


def workspace_held(st: dict[str, Any], row: dict[str, Any] | None = None) -> bool:
    """A task the firm's workspace took that waits on the allowance (its row, when given, says so too)."""
    from ..work_kind_proof import WORKSPACE_STATE

    waits = row is None or (
        row.get("state") == "running" and str(row.get("reason") or "").startswith(WORKSPACE_WAITING)
    )
    return st.get("state") == WORKSPACE_STATE and isinstance(st.get("allowance_hold"), dict) and waits


def _held_on(
    d: Any, task_id: str, by: str, settings: tuple[str, ...], what: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    """The broker row and daemon state of a task held on one of ``settings``,
    idle and not queued; refused otherwise."""
    if not by.strip():
        raise Refused("--by is required: who decided")
    row = d.broker.status(task_id)
    if row is None:
        raise Refused(f"there is no chronology task {task_id}")
    reason = str(row.get("reason") or "")
    if ALLOWANCE_SETTING in settings and workspace_held(d._daemon_state(task_id), row):
        # The firm's workspace runs it (workspace_task.py): no daemon holds it, and its
        # envelope stays readable in the queue while the take is open.
        return row, d._daemon_state(task_id)
    if row.get("state") != "held" or not reason.startswith(settings):
        raise Refused(f"task {task_id} is {row.get('state')} ({reason[:80]}), not held on {what}")
    st = d._daemon_state(task_id)
    if st.get("state") != "held":
        raise Refused(f"the daemon does not hold task {task_id} (it reads {st.get('state')}); nothing was written")
    if (d.queue / f"{task_id}.json").exists() or (d.queue / f"{MARKER_PREFIX}{task_id}.json").exists():
        raise Refused(f"task {task_id} is already queued to run; nothing was written")
    return row, st


def _check_held(d: Any, task_id: str, by: str) -> tuple[dict[str, Any], dict[str, Any]]:
    row, st = _held_on(d, task_id, by, (ALLOWANCE_SETTING,), "the page allowance")
    dec = st.get("allowance_decision")
    attempt = int(st.get("attempts") or 1)
    if isinstance(dec, dict) and (dec.get("decision") == "declined" or int(dec.get("attempt") or 0) == attempt):
        raise Refused(f"task {task_id} already has a decision on this hold: {dec.get('decision')} by {dec.get('by')}")
    return row, st


def _live_limits(d: Any, task_id: str) -> tuple[int, int, bool]:
    """The month's budget and this task's cap, in cents, from the firm config
    as it is NOW (the applier swaps it live) and the task's own ``cap_usd``
    (a redo's, ``redo_form``), plus whether that own cap is the one binding:
    it can only lower the firm's (``driver``), so raising the firm's
    ``per_job_cap_usd`` does nothing for such a task."""
    from . import config as config_mod

    try:
        cfg = config_mod.load(getattr(d, "firm_config", None))
    except config_mod.ConfigError as exc:
        raise Refused(
            f"the firm config could not be read to check the cost limits ({exc}); nothing was written"
        ) from exc
    cap, own = cfg.per_task_cap_usd, False
    env_cap = _envelope(d, task_id).get("cap_usd")
    if isinstance(env_cap, (int, float)) and not isinstance(env_cap, bool) and float(env_cap) < cap:
        cap, own = float(env_cap), True
    return int(round(cfg.monthly_budget_usd * 100)), int(round(cap * 100)), own


def _raise_what(setting: str, own_cap: bool) -> str:
    """The one limit a person raises to lift ``setting``, where it lives."""
    if setting == CAP_SETTING and own_cap:
        return (
            "the task's own cap_usd (in its envelope.json, set by the redo that made it; "
            "it is below the firm's per_job_cap_usd)"
        )
    return f"{setting} in the firm's medchron-firm.yaml"


def _misfit(budget: int, cap: int, *, proj: int, month: int, spent: int) -> str | None:
    """The dollar limit ``proj`` more cents would not fit, or None. The same
    comparisons as ``limits.check_before_paid``, in cents."""
    if month >= budget or month + proj > budget:
        return BUDGET_SETTING
    if spent >= cap or spent + proj > cap:
        return CAP_SETTING
    return None


def _dollar_refusal(d: Any, task_id: str, row: dict[str, Any], hold: dict[str, Any]) -> str | None:
    """Why an approval would only move the task into a dollar hold, or None.

    Approved anyway, a task whose reading the month's budget (or the task's cap)
    cannot pay for holds at its first paid stage on that dollar limit
    (2026-12-05). So the approval is refused while the task is still in the
    page-allowance hold; ``resume-limit`` is for a dollar hold that happens
    anyway. The figure is the hold's ``projected_cents``, the cost of READING
    the task's pages only; the later paid stages are not in it, so passing here
    is necessary, not sufficient."""
    budget, cap, own = _live_limits(d, task_id)
    proj = int(hold.get("projected_cents") or 0)
    month, spent = int(d.broker.allowance().get("cents_used") or 0), int(row.get("cents") or 0)
    setting = _misfit(budget, cap, proj=proj, month=month, spent=spent)
    if setting is None:
        return None
    return (
        f"approving would only hold task {task_id} on {setting}: reading its pages is projected at {proj:,} cents; "
        f"{month:,} of the month's {budget:,} cents are used and the task has spent {spent:,} of its {cap:,}. "
        f"Raise {_raise_what(setting, own)} first, then approve; "
        "the task stays held on the page allowance"
    )


# ---- a hold on a dollar limit (2026-12-06) -----------------------------------------
def _cost_figures(d: Any, task_id: str) -> dict[str, int] | None:
    """The held unit's dollar figures from the runner's verdict
    (``limits.LimitHold.cost``); None for a hold written before they existed."""
    from .. import verdict as verdict_mod

    for o in verdict_mod.read(d.task_dir(task_id), ""):
        fig = o.get("cost") if isinstance(o, dict) and o.get("outcome") == "held" else None
        if isinstance(fig, dict) and all(isinstance(fig.get(k), int) for k in ("projected_cents", "spent_cents")):
            return {"projected_cents": int(fig["projected_cents"]), "spent_cents": int(fig["spent_cents"])}
    return None


def plan_resume_limit(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    """Resume a task held on ``monthly_budget_usd`` or ``per_job_cap_usd`` once
    the limit is raised so the held step fits, read from the live firm config
    and the month's cents. It resumes at the stage it held: the runner skips
    every finished stage, so paid work is kept, and re-checks both limits
    before every paid stage and call. A hold with no recorded figures (written
    before 2026-12-06) is checked only for the limit no longer being reached."""
    row, _st = _held_on(d, task_id, by, (BUDGET_SETTING, CAP_SETTING), "a dollar limit")
    budget, cap, own = _live_limits(d, task_id)
    fig = _cost_figures(d, task_id) or {"projected_cents": 0, "spent_cents": int(row.get("cents") or 0)}
    proj, spent = fig["projected_cents"], fig["spent_cents"]
    month = int(d.broker.allowance(exclude_task_id=task_id).get("cents_used") or 0) + spent
    setting = _misfit(budget, cap, proj=proj, month=month, spent=spent)
    if setting is not None:
        raise Refused(
            f"task {task_id} would hold again on {setting}: its next step is projected at {proj:,} cents; "
            f"{month:,} of the month's {budget:,} cents are used and the task has spent {spent:,} of its {cap:,}. "
            f"Raise {_raise_what(setting, own)} first, then resume"
        )
    return {
        "task_id": task_id,
        "resume": {
            "action": "medchron_task_resume",
            "task_id": task_id,
            "reason": f"dollar limit raised by SMD; resumed at the held stage ({by.strip()})",
            "redo": [],
            "limit_raised_by": by.strip(),
        },
    }


def apply_resume_limit(d: Any, p: dict[str, Any]) -> None:
    from document_deliverables.seat.wire.broker_client import BrokerError

    try:
        d.broker._request(p["resume"])
    except (BrokerError, OSError, ValueError) as exc:
        raise Refused(f"the broker refused the resume ({exc}); nothing was queued") from exc
    d._write_state(p["task_id"], limit_resume={"by": p["resume"]["limit_raised_by"], "at": d.clock()})


def plan_approve(d: Any, task_id: str, *, by: str, pages: int | None) -> dict[str, Any]:
    row, st = _check_held(d, task_id, by)
    raw = st.get("allowance_hold")
    hold: dict[str, Any] = raw if isinstance(raw, dict) else {}
    n = pages if pages is not None else hold.get("over")
    if not isinstance(n, int) or isinstance(n, bool) or n <= 0:
        raise Refused("the hold carries no overrun figure; name the pages to approve with --pages N (N > 0)")
    dollars = _dollar_refusal(d, task_id, row, hold)
    if dollars is not None:
        raise Refused(dollars)
    attempt = int(st.get("attempts") or 1)
    if workspace_held(st):
        return _plan_workspace_approve(d, task_id, n=n, by=by.strip(), attempt=attempt)
    return {
        "task_id": task_id,
        "decision": {"decision": "approved", "pages": n, "by": by.strip(), "attempt": attempt},
        "resume": {
            "action": "medchron_task_resume",
            "task_id": task_id,
            "reason": f"allowance overage approved by SMD: {n:,} pages ({by.strip()})",
            "redo": [],
            "allowance_approved_pages": n,
            "allowance_approved_by": by.strip(),
        },
    }


def _plan_workspace_approve(
    d: Any, task_id: str, *, n: int, by: str, attempt: int, actor: str = "smd", who: str = "by SMD"
) -> dict[str, Any]:
    """A workspace task's approval: no daemon to resume, so the record that puts the task
    back running in the workspace carries the approval, and its audit row is the one the
    overage is billed from.

    ``n`` is the pages past the allowance the task needs IN ALL (the wait's ``over``, or
    ``--pages``). Approvals ADD, as the old route's do: each approval appends to the
    approval file and bills its own pages (``approved_pages`` sums them). So an
    approval the file already covers is ALREADY SO, writes no approval and no billing
    row, and only moves the task back to running; a larger one writes, and bills, only
    the difference. One task's pages are never billed twice (a release keeps the file,
    ``workspace_take.keep_only``, bound by ``workspace_task.BINDING``)."""
    have = approved_pages(d.task_dir(task_id))
    if have >= n:
        reason = f"workrunner: allowance overage already approved: {have:,} pages"
        return {"task_id": task_id, "already": True, "approved_pages": have, "record": ("running", {"reason": reason})}
    add = n - have
    reason = f"workrunner: allowance overage approved {who}: {add:,} pages ({by})"
    return {
        "task_id": task_id,
        "decision": {"decision": "approved", "pages": add, "by": by, "attempt": attempt},
        "record": (
            "running",
            {
                "reason": reason,
                "allowance_overage": {"pages": add, "by": by},
                # Whose step, said so: SMD's, or the firm's standing setting (``approve_standing``).
                **run_record.fields_for(d, "release", by=actor, code="allowance_overage"),
            },
        ),
    }


#: Who approved an overage the firm's standing setting approved (``workspace_broker.task_measures``): the
#: setting, never a person, on the approval file and the billing row.
STANDING_BY = "standing setting limits.mode: proceed"


def approve_standing(d: Any, task_id: str, *, need: int, pages: int, left: int) -> dict[str, Any]:
    """A workspace task past the page allowance, on a seat whose firm set ``proceed``: the same approval
    ``approve`` writes (the approval file and the ``running`` record whose audit row the overage is billed
    from), for ``need`` pages past the allowance in all, attributed to the setting. The wait is recorded
    first (``workspace_task.hold_allowance``), as the broker admits an approval only from it, and left at
    once. Already so when the approvals on file cover ``need``: nothing is written, nothing billed twice.
    Refused when the seat does not carry the setting. The dollar limits are not touched: the runner checks
    them before every paid step."""
    from ..workspace_take import Already
    from . import workspace_task

    if (d.broker.allowance(exclude_task_id=task_id) or {}).get("overage") != "proceed":
        raise Refused("this seat's chronology does not carry limits.mode: proceed")
    if not isinstance(need, int) or isinstance(need, bool) or need <= 0:
        raise Refused("the pages past the allowance must be a positive integer")
    if approved_pages(d.task_dir(task_id)) >= need:
        raise Already(f"task {task_id}'s approvals already cover {need:,} pages past the allowance")
    try:
        workspace_task.hold_allowance(d, task_id, by="workrunner", pages=pages, left=left, over=need)
    except Already:
        pass  # the wait with these figures is already recorded
    attempt = int(d._daemon_state(task_id).get("attempts") or 1)
    p = _plan_workspace_approve(
        d, task_id, n=need, by=STANDING_BY, attempt=attempt, actor="code", who="by the firm's standing setting"
    )
    apply_approve(d, p)
    return {"ok": True, "task_id": task_id, "approved_pages": approved_pages(d.task_dir(task_id))}


def apply_approve(d: Any, p: dict[str, Any]) -> None:
    """The approval file first, then the broker's resume: a marker the daemon
    could claim before the file existed would only hold again. A refused
    resume takes the approval back out."""
    from document_deliverables.seat.wire.broker_client import BrokerError

    if p.get("already"):  # covered by an approval already on file: no file, no billing row
        d.broker.record(p["task_id"], *p["record"])
        return
    task_id, dec = p["task_id"], p["decision"]
    jd = d.task_dir(task_id)
    path = jd / APPROVAL_FILE
    before = path.read_text(encoding="utf-8") if path.is_file() else None
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    write_approval(jd, pages=dec["pages"], by=dec["by"], attempt=dec["attempt"], at=at)
    d._chown_child(path)
    try:
        if "record" in p:  # a workspace-held task (plan_approve): back to the workspace, no daemon woken
            d.broker.record(task_id, *p["record"])
        else:
            d.broker._request(p["resume"])
    except (BrokerError, OSError, ValueError) as exc:
        if before is None:
            path.unlink(missing_ok=True)
        else:
            path.write_text(before, encoding="utf-8")
        raise Refused(f"the broker refused the resume ({exc}); the approval was taken back out") from exc
    d._write_state(task_id, allowance_decision={**dec, "at": at})


def plan_decline(d: Any, task_id: str, *, by: str) -> dict[str, Any]:
    """The task ends ``failed``, debiting only the pages a unit that did not
    stop at the allowance was built from, counted once as ``daemon._report``
    counts them (a held unit read nothing it is charged for)."""
    row, st = _check_held(d, task_id, by)
    from .. import verdict as verdict_mod

    outcomes = verdict_mod.read(d.task_dir(task_id), "")
    kept = max(
        (
            int(o.get("pages") or 0)
            for o in outcomes
            if isinstance(o, dict) and not (o.get("outcome") == "held" and isinstance(o.get("allowance"), dict))
        ),
        default=0,
    )
    attempt = int(st.get("attempts") or 1)
    return {
        "task_id": task_id,
        "matter": _matter_number(d, task_id),
        "record": (
            "failed",
            {
                "reason": DECLINED_REASON,
                "pages": kept if outcomes else int(row.get("pages") or 0),
                **run_record.fields_for(d, "stop", by="smd", code="allowance_declined"),
            },
        ),
        "decision": {"decision": "declined", "by": by.strip(), "attempt": attempt},
    }


def apply_decline(d: Any, p: dict[str, Any]) -> None:
    task_id = p["task_id"]
    state, fields = p["record"]
    d.broker.record(task_id, state, fields)
    at = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    d._write_state(
        task_id,
        state="failed",
        reason=fields["reason"],
        finished_at=d.clock(),
        allowance_decision={**p["decision"], "at": at},
    )
    detail = (
        f"allowance hold DECLINED by {p['decision']['by']}: matter {p['matter']}; the task ended failed. "
        "The requester has NOT been told: no authored wording exists for a declined chronology, so telling "
        "her is SMD's."
    )
    d.broker._request(
        {
            "action": "delivery_proof_alert",
            "work_kind": "medchron",
            "task_id": task_id,
            "attempt": int(p["decision"]["attempt"]),
            "code": "limit_held",
            "detail": detail[:300],
        }
    )


def plan_credit(d: Any, *, pages: int, by: str, why: str, task_id: str | None) -> dict[str, Any]:
    """Refused, never filled in: pages not > 0, no author, no reason, or a
    task the broker does not hold."""
    if isinstance(pages, bool) or not isinstance(pages, int) or pages <= 0:
        raise Refused("--pages must be a whole number greater than 0")
    if not by.strip():
        raise Refused("--by is required: who waived the pages")
    if not why.strip():
        raise Refused("--why is required: what SMD is not charging for, and why")
    task = (task_id or "").strip() or None
    if task is not None and d.broker.status(task) is None:
        raise Refused(f"there is no chronology task {task}; nothing was credited")
    before = d.broker.allowance()
    return {
        "request": {
            "action": "medchron_allowance_credit",
            "pages": pages,
            "by": by.strip(),
            "why": why.strip(),
            **({"task_id": task} if task else {}),
        },
        "before": {k: before.get(k) for k in ("month", "allowance", "used", "remaining", "pages_credited")},
    }


def apply_credit(d: Any, p: dict[str, Any]) -> dict[str, Any]:
    from document_deliverables.seat.wire.broker_client import BrokerError

    try:
        return d.broker._request(p["request"])
    except (BrokerError, OSError, ValueError) as exc:
        raise Refused(f"the broker refused the credit ({exc}); nothing was credited") from exc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="tasks.medchron.allowance", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    a_ap = sub.add_parser("approve", help="resume the held task with an approved page overage")
    a_ap.add_argument("task_id")
    a_ap.add_argument("--by", required=True, help="who approved")
    a_ap.add_argument(
        "--pages", type=int, default=None, help="pages approved past the allowance (default: the overrun)"
    )
    a_ap.add_argument("--dry-run", action="store_true")
    d_ap = sub.add_parser("decline", help="end the held task; the requester is not told")
    d_ap.add_argument("task_id")
    d_ap.add_argument("--by", required=True, help="who declined")
    d_ap.add_argument("--dry-run", action="store_true")
    r_ap = sub.add_parser("resume-limit", help="resume a task held on a dollar limit, once the limit is raised")
    r_ap.add_argument("task_id")
    r_ap.add_argument("--by", required=True, help="who raised the limit")
    r_ap.add_argument("--dry-run", action="store_true")
    c_ap = sub.add_parser("credit", help="waive pages from the cycle page allowance (SMD's own miss)")
    c_ap.add_argument("--pages", type=int, required=True, help="pages the firm is not charged for")
    c_ap.add_argument("--by", required=True, help="who waived them")
    c_ap.add_argument("--why", required=True, help="what is not charged, and why (no patient names)")
    c_ap.add_argument("--task", "--job", default=None, help="the task the waived pages are read by (optional)")
    c_ap.add_argument("--dry-run", action="store_true")
    sub.add_parser("approved", help="print the pages SMD approved past the allowance for a task").add_argument(
        "task_id"
    )
    a = ap.parse_args(argv)
    from . import work_kind as kind_mod

    d = kind_mod.build()
    if a.cmd == "credit":
        return _main_credit(d, a)
    if a.cmd == "approved":
        jd = d.task_dir(a.task_id)
        print(json.dumps({"task_id": a.task_id, "approved_pages": approved_pages(jd), "approvals": _approvals(jd)}))
        return 0
    plans = {"approve": lambda: plan_approve(d, a.task_id, by=a.by, pages=a.pages)}
    plans["decline"] = lambda: plan_decline(d, a.task_id, by=a.by)
    plans["resume-limit"] = lambda: plan_resume_limit(d, a.task_id, by=a.by)
    applies = {"approve": apply_approve, "decline": apply_decline, "resume-limit": apply_resume_limit}
    try:
        p = plans[a.cmd]()
        print(json.dumps({"dry_run": a.dry_run, **p}, indent=1, default=str))
        if a.dry_run:
            return 0
        applies[a.cmd](d, p)
    except (Refused, OSError, ValueError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    if p.get("already"):
        print(f"already approved: {p['approved_pages']:,} pages cover {a.task_id}; no approval written, nothing billed")
        return 0
    print(_DONE[a.cmd].format(job=a.task_id, pages=p.get("decision", {}).get("pages", 0)))
    return 0


_DONE = {
    "approve": "approved {pages:,} pages on {job}; it goes on where it waits (the daemon's queue, or the workspace)",
    "decline": "declined {job}; the task ended failed and the requester has not been told",
    "resume-limit": "resumed {job} at the stage it held; the daemon re-queues it on its next tick",
}


def credit_wake_lines(broker: Any, task_id: str, state: str, fields: dict[str, Any]) -> list[str]:
    """For the daemon's DELIVER wake: SMD's page credits on this task (written
    by ``credit``, a person's act; the runner never writes one), so the reply's
    "consumed" is the pages the firm is charged for. Credits land in the task's
    own cycle, so this figure and the cycle's "remains" come from one rule.
    Unreadable is no line: the reply then states the task's pages as it always
    did, and the allowance tool's remainder is still the credited one."""
    from document_deliverables.seat.wire.broker_client import BrokerError

    if state != "delivered" or broker is None:
        return []
    try:
        credited = int(broker.allowance(exclude_task_id=task_id).get("job_pages_credited") or 0)
    except (BrokerError, OSError, ValueError, TypeError):
        return []
    if credited <= 0:
        return []
    consumed = max(0, int(fields.get("pages") or 0) - credited)
    return [f"Pages not charged against the allowance (SMD's correction): {credited}. Consumed: {consumed} pages."]


def _main_credit(d: Any, a: argparse.Namespace) -> int:
    try:
        p = plan_credit(d, pages=a.pages, by=a.by, why=a.why, task_id=a.task)
        print(json.dumps({"dry_run": a.dry_run, **p}, indent=1, default=str))
        if a.dry_run:
            return 0
        resp = apply_credit(d, p)
    except (Refused, OSError, ValueError) as exc:
        print(f"REFUSED: {exc}", file=sys.stderr)
        return 2
    after = resp.get("allowance") or {}
    print(
        f"credited {a.pages:,} pages ({(resp.get('credit') or {}).get('id')}); {after.get('month')}: "
        f"{after.get('used')} used, {after.get('remaining')} remain of {after.get('allowance')}"
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
