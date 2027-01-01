"""The state of the WORK on one seat, read from its audit ledger (work-health.py).

WHY THIS EXISTS (Captain, 2026-10-13). Machine health pages within minutes,
but nothing watched the work: a task stuck in ``running`` read as work in
progress forever; the seat's own NO REPLY card switches off the moment any task
row exists (overlay ``shared/request_cards.py``) and had never fired in
production; the daily reconcilers' findings lived only in GitHub issues; and an
idle dead Smokeball token was silent for 42 hours. This module turns one seat's
ledger rows into ITEMS, each one a piece of work someone must look at.

CONSOLE-SIDE, like the reconcilers it folds in: rows come through the ADR 0043
runtime-read seam, because a seat cannot be the auditor of its own silence.

WHAT AN ITEM CARRIES. Only what team@ alert mail already carries: the kind of work, a
matter number, the leading token of a task's reason (``review_held``, never the
sentence after it, which can name a document), times, and the request's card id
(the first 12 hex of sha256 of its vendor message id: the same prefix as the
``Card:`` line of that request's team@ card). Never a sender, a subject, or a
body; the ledger rows this reads do not hold those anyway.

Pure: every function here takes rows and a clock and returns items. All I/O
(seam, D1, Graph, mail) lives in ``work-health.py``.
"""

from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import yaml

from bin.lib import work_kinds, seat_purpose, work_health_drafting, work_health_revoked
from bin.lib.seat_names import heard_reason, known_row

CONTRACT_PATH = Path(__file__).resolve().parents[2] / "contracts" / "work-health.yaml"

#: The audit action_type prefix of each kind of work, as the broker writes it
#: (``operator/workspace_broker/<kind>_ledger.py`` AUDIT_TYPE); the
#: ``audit_prefix`` column of operator/contracts/work-kinds.yaml.
WORK_KIND_PREFIXES = dict(work_kinds.AUDIT_PREFIX_KIND)
#: Leading reason tokens a person writes when ending a task on purpose.
#: ``stopped_by_smd`` is written only by SMD's stop command
#: (``operator/runners/tasks/tasks/smd_stop.py``), which records who stopped the
#: task and why: decided work, not open work (triage, 2026-11-06).
_CLOSED_REASONS = frozenset({"superseded", "closed", "cancelled", "canceled", "stopped_by_smd"})
#: A staff reassignment's list, waiting for an administrator's yes until the hour its email named, when the broker
#: closes it (``litigation_asks``). The firm's to answer: not open work, and never stuck.
ASKED_REASON = "awaiting_go"
#: ``RELEASED``: the firm's workspace handed the task back to its kind gate's wait (``*_TASK_RELEASED``).
IN_FLIGHT = {"SUBMITTED": "queued", "QUEUED": "queued", "RELEASED": "queued", "RUNNING": "running"}
#: A running task's progress row: not a state, the instant it last moved (``Job.moved``).
PROGRESS = "PROGRESS"
ENDED_BAD = {"HELD": "held", "FAILED": "failed"}
_REASON_HEAD = re.compile(r"^[a-z0-9_.-]+")
_ULID = re.compile(r"\A[0-9A-HJKMNP-TV-Z]{26}\Z")
_CROCKFORD = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"


@dataclass(frozen=True)
class WorkKind:
    name: str
    label: str
    queue_minutes: int
    run_minutes: int


@dataclass(frozen=True)
class Config:
    no_reply_minutes: int
    request_horizon_hours: int
    ledger_lookback_hours: int
    ended_task_hours: int
    reconcile_window_hours: int
    event_window_hours: int
    heartbeat_stale_minutes: int
    missed_run_after_minutes: int
    auth_probe_stale_minutes: int
    all_clear_hour_utc: int
    work_kinds: dict[str, WorkKind]
    no_reply_minutes_by_purpose: dict[str, int]
    # Seat slug -> purpose (ADR 0107, operator/fleet/seats.yaml). A seat the
    # file does not name takes the default threshold.
    seat_purposes: dict[str, str] = field(default_factory=dict)
    #: How many of a kind's latest page-reading tasks the page store's repeat
    #: misses are read over (``work_health_page_store``).
    page_store_cold_tasks: int = 3

    def no_reply_for(self, seat: str) -> int:
        purpose = self.seat_purposes.get(seat)
        return self.no_reply_minutes_by_purpose.get(purpose or "", self.no_reply_minutes)


def load_config(path: Path = CONTRACT_PATH, seats: Optional[dict[str, dict[str, Any]]] = None) -> Config:
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    if not isinstance(raw, dict) or not isinstance(raw.get("work_kinds"), dict):
        raise ValueError(f"{path}: not a work-health contract")
    work_kinds = {}
    for name, spec in raw["work_kinds"].items():
        work_kinds[name] = WorkKind(name, str(spec["label"]), int(spec["queue_minutes"]), int(spec["run_minutes"]))
    if set(work_kinds) != set(WORK_KIND_PREFIXES.values()):
        raise ValueError(f"{path}: lanes must be exactly {sorted(WORK_KIND_PREFIXES.values())}")
    skip = ("work_kinds", "no_reply_minutes_by_purpose", "seat_purposes", "page_store_cold_tasks")
    keys = [k for k in Config.__dataclass_fields__ if k not in skip]
    by_purpose = {str(k): int(v) for k, v in (raw.get("no_reply_minutes_by_purpose") or {}).items()}
    unknown = set(by_purpose) - set(seat_purpose.PURPOSES)
    if unknown:
        raise ValueError(f"{path}: no_reply_minutes_by_purpose names no purpose: {sorted(unknown)}")
    purposes = {slug: str(e["purpose"]) for slug, e in (seats or seat_purpose.load()).items()}
    return Config(
        **{k: int(raw[k]) for k in keys},
        work_kinds=work_kinds,
        no_reply_minutes_by_purpose=by_purpose,
        seat_purposes=purposes,
        page_store_cold_tasks=int(raw.get("page_store_cold_tasks", 3)),
    )


@dataclass
class Page:
    """The email an urgent item sends (Captain, 2026-11-02: an ops email must be
    something he can consume): same shape as a request email. The item's ``what``
    and ``todo`` stay as the agent's half, below the fold."""

    subject: str
    happened: str
    todo: str


@dataclass
class Item:
    """One piece of work someone must look at. ``key`` is stable across runs
    (it is how "new" and "still open" are told apart); ``onset`` is when the
    problem began, which is what makes the dedupe stateless."""

    seat: str
    kind: str
    key: str
    onset: datetime
    what: str
    todo: str
    rank: int = 50
    #: Set on an item that must PAGE (its own email every run while it stands),
    #: not only sit in the digest: a dead sign-in stops all work.
    page: Optional[Page] = None
    #: The task this item is about, when it is about one: how "one task, one
    #: line" finds the other lines about the same task (triage, 2026-11-04).
    task: Optional[str] = None
    #: The newest occurrence a repeating item counts (a call-failure line's last
    #: hit). An item already reported is NEW again only when this moves past
    #: the newest one reported (``work_health_mail.split_new``).
    latest: Optional[datetime] = None


# Ordering in the email: the work a firm person is waiting on first.
RANK = {
    "monitor_gap": -1,
    "unreadable": 0,
    "no_reply": 10,
    "could_not": 11,
    "reply_held": 12,
    "job_stuck": 20,
    "job_held": 22,
    "job_failed": 24,
    "job_hand_step": 26,
    "job_hand_helped": 26,
    "rule_to_record": 27,
    "auth_failed": 30,
    "connector_alert": 31,
    "heartbeat_stale": 32,
    "workspace_disk": 33,
    "auth_unchecked": 34,
    "missed_slot": 40,
    "schedule_paused": 41,
    "schedule_drift": 44,
    "page_store_off": 45,
    "page_store_cold": 46,
    "silent_run": 42,
    "shortfall": 50,
    "sentry": 60,
}


def item(
    seat: str,
    kind: str,
    key: str,
    onset: datetime,
    what: str,
    todo: str,
    page: Optional[Page] = None,
    *,
    task: Optional[str] = None,
    latest: Optional[datetime] = None,
) -> Item:
    return Item(seat, kind, f"{seat}|{kind}|{key}", onset, what, todo, RANK.get(kind, 50), page, task, latest)


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------


def parse_ts(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    text = value.strip().replace("Z", "+00:00")
    if " " in text and "T" not in text:
        text = text.replace(" ", "T", 1)
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def meta(row: dict) -> dict:
    """A Record entry's metadata in the names the checks know, whichever its seat wrote (``seat_names``)."""
    raw = row.get("metadata")
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return {}
    return known_row(raw) if isinstance(raw, dict) else {}


def reason_token(value: Any) -> Optional[str]:
    """The leading word of a reason, never the free text after it."""
    if not isinstance(value, str):
        return None
    found = _REASON_HEAD.match(heard_reason(value.strip().lower()))
    return found.group(0)[:64] if found else None


def card_id(vendor_message_id: str) -> str:
    """The request's card id: the prefix of its team@ request card's Card line."""
    return hashlib.sha256(vendor_message_id.encode("utf-8")).hexdigest()[:12]


def span(delta: timedelta) -> str:
    minutes = max(0, int(delta.total_seconds() // 60))
    if minutes < 60:
        return f"{minutes}m"
    hours = minutes // 60
    if hours < 48:
        return f"{hours}h" + (f"{minutes % 60:02d}m" if hours < 6 and minutes % 60 else "")
    return f"{hours // 24}d"


#: Phoenix keeps no daylight saving, so a fixed offset is exact all year.
PHOENIX = timezone(timedelta(hours=-7), "MST")


def hhmm(ts: datetime) -> str:
    """A time a person reads without converting (Captain, 2026-10-16): Phoenix,
    labelled, e.g. ``Oct 16 7:51am MST``."""
    local = ts.astimezone(PHOENIX)
    clock = local.strftime("%I:%M%p").lstrip("0").lower()
    return f"{local.strftime('%b')} {local.day} {clock} MST"


def stamped(rows: list[dict]) -> list[tuple[datetime, dict]]:
    out = []
    for row in rows:
        ts = parse_ts(row.get("ts"))
        if ts is not None:
            out.append((ts, row))
    out.sort(key=lambda pair: (pair[0], str(pair[1].get("id") or "")))
    return out


# ---------------------------------------------------------------------------
# tasks
# ---------------------------------------------------------------------------


@dataclass
class Task:
    work_kind: str
    task_id: str
    events: list[tuple[datetime, str, Optional[str]]] = field(default_factory=list)
    matter: Optional[str] = None
    scheduled: bool = False
    #: When a person asked the kind of work to resume this task (``*_TASK_RESUME_REQUESTED``).
    #: Not a state, so it never enters ``events``; it is how a delivered task is
    #: known to have needed a hand.
    resumes: list[datetime] = field(default_factory=list)
    #: When a running task last MOVED (``*_TASK_PROGRESS``: its stage or its
    #: files-pulled count changed, 2026-11-24). A long pull that keeps moving is
    #: not stuck; one whose count froze is, from the last move. Not a state.
    moved: Optional[datetime] = None
    #: The kind key the task's kind-gate note names (``lane_unproven: <key>``), a code key
    #: only: what ``work_health_revoked`` matches against the seat's revoked kinds of work.
    work_kind_note: Optional[str] = None
    #: Who finished a task delivered after a hold or failure: "operator" when the
    #: seat's old finish step filed it (``finished_by`` on its DELIVERED row), else a person.
    finished_by: Optional[str] = None

    @property
    def submitted_at(self) -> datetime:
        """The task's first row in the read window (its ordering instant)."""
        return self.events[0][0]

    @property
    def started_at(self) -> Optional[datetime]:
        """When the task was really submitted, for a person to read: the instant
        inside its ULID, else its first row when that row IS the submission.
        None when neither is known: an old task closed today shows only its
        close in the window, and calling that its start read "started Nov 6"
        for a task from August (triage, 2026-11-06)."""
        minted = ulid_time(self.task_id)
        if minted is not None:
            return minted
        return self.events[0][0] if self.events[0][1] in IN_FLIGHT and self.events[0][1] != "RUNNING" else None

    @property
    def last(self) -> tuple[datetime, str, Optional[str]]:
        return self.events[-1]


def ulid_time(value: str) -> Optional[datetime]:
    """The millisecond instant a ULID carries in its first ten characters, or
    None when ``value`` is not a ULID."""
    if not isinstance(value, str) or not _ULID.match(value):
        return None
    ms = 0
    for char in value[:10]:
        ms = ms * 32 + _CROCKFORD.index(char)
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def task_entry(row: dict) -> Optional[tuple[str, str]]:
    """The kind of work and what happened, for a Record entry about one task; None for any other entry.

    The one reading of these names in the hourly checks and the miss collector. An entry keeps the name it
    was written under, so both names are read and what comes back is always today's word
    (``work_kinds.current_action``): ``DEMAND_JOB_LANE_HELD`` is ("demand", "KIND_HELD")."""
    found = re.fullmatch(work_kinds.NEW_ACTION, work_kinds.current_action(str(row.get("action_type") or "")))
    work_kind = WORK_KIND_PREFIXES.get(found.group(1)) if found else None
    return (work_kind, found.group(2)) if found and work_kind else None


def tasks_from_rows(rows: list[dict]) -> list[Task]:
    """Every task the window shows, keyed (kind of work, job_id), events in ledger order.
    A resume note (``*_TASK_RESUME_REQUESTED``) is not a state: it goes to
    ``resumes``, never ``events``."""
    tasks: dict[tuple[str, str], Task] = {}
    moved: dict[tuple[str, str], datetime] = {}
    for ts, row in stamped(rows):
        entry = task_entry(row)
        if entry is None:
            continue
        work_kind, happened = entry
        state = work_health_revoked.row_state(work_kind, happened, meta(row))
        if state == PROGRESS:
            md = meta(row)
            if isinstance(md.get("task_id"), str) and md["task_id"]:
                key = (work_kind, md["task_id"])
                moved[key] = max(ts, moved.get(key, ts))
            continue
        if state not in IN_FLIGHT and state not in ENDED_BAD and state not in ("DELIVERED", "RESUME_REQUESTED"):
            continue
        md = meta(row)
        task_id = md.get("task_id")
        if not isinstance(task_id, str) or not task_id:
            continue
        task = tasks.setdefault((work_kind, task_id), Task(work_kind=work_kind, task_id=task_id))
        if state == "RESUME_REQUESTED":
            task.resumes.append(ts)
            continue
        token = reason_token(md.get("reason"))
        if state == "DELIVERED":  # every code it carries: an exhibit hold and a firm rule's defect both
            token = work_health_drafting.carried(work_kind, md.get("reason")) or token
        task.events.append((ts, state, token))
        task.work_kind_note = work_health_revoked.note_key(md.get("reason")) or task.work_kind_note
        if state == "DELIVERED":
            task.finished_by = "operator" if md.get("finished_by") == "operator" else None
        if isinstance(md.get("matter_number"), str) and md["matter_number"]:
            task.matter = md["matter_number"][:40]
        if md.get("trigger") == "scheduled" or str(md.get("request_ref") or "").startswith("scheduled:"):
            task.scheduled = True
    for key, at in moved.items():
        if key in tasks:
            tasks[key].moved = at
    # A resume whose task's state rows fell outside the window has no state to judge.
    return [task for task in tasks.values() if task.events]


def hand_steps(task: Task, closed: frozenset[str] | set[str] = frozenset()) -> list[str]:
    """Each point a person had to step in before this task delivered, in ledger
    order: a hold or failure it came back from (only a person releases a held
    task or resumes a failed one), and every resume a person asked for. Empty for
    a task that ran straight through. ``closed``: the kind keys the seat closed FOR
    the firm's workspace; a wait at one is the route to it, not a person's step."""
    steps: list[tuple[datetime, str]] = []
    for ts, state, reason in task.events[:-1]:
        if state in ENDED_BAD:
            steps.append((ts, f"{ENDED_BAD[state]}{f' ({reason})' if reason else ''} {hhmm(ts)}"))
        elif reason and reason.startswith("lane_unproven") and task.work_kind_note not in closed:
            steps.append((ts, f"held for SMD's kind proof {hhmm(ts)}"))
    steps += [(ts, f"resumed by hand {hhmm(ts)}") for ts in task.resumes]
    return [text for _ts, text in sorted(steps, key=lambda pair: pair[0])]


def _task_name(task: Task, cfg: Config) -> str:
    label = cfg.work_kinds[task.work_kind].label
    where = f" on matter {task.matter}" if task.matter else ""
    origin = "scheduled " if task.scheduled else ""
    started = task.started_at
    if started is not None:
        when = f"started {hhmm(started)}"
    elif task.last[1] in IN_FLIGHT:
        when = f"first seen {hhmm(task.submitted_at)}"
    else:
        when = f"ended {hhmm(task.last[0])}"
    return f"{origin}{label} task{where} ({when}, ref {task.task_id[-8:]})"


def _superseded(task: Task, tasks: list[Task]) -> bool:
    """A later task in the same kind of work on the same matter delivered: the bad
    ending was answered. Scheduled tasks carry no matter: any later delivered
    scheduled run of the kind of work answers them."""
    for other in tasks:
        if other is task or other.work_kind != task.work_kind or other.last[1] != "DELIVERED":
            continue
        if other.submitted_at <= task.submitted_at:
            continue
        if (task.matter and other.matter == task.matter) or (task.scheduled and other.scheduled):
            return True
    return False


CLOSED_PATH = CONTRACT_PATH.parent / "work-health-closed.yaml"


def load_closed(path: Path = CLOSED_PATH) -> set[tuple[str, str]]:
    """(seat, task id) pairs SMD closed with a written reason (see the file).
    An entry without a reason is refused: the reason is the record."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None
    out: set[tuple[str, str]] = set()
    for entry in (raw or {}).get("closed") or []:
        if not (
            isinstance(entry, dict)
            and entry.get("seat")
            and entry.get("job")
            and str(entry.get("reason") or "").strip()
        ):
            raise ValueError(f"{path}: every closed entry needs seat, task and a reason: {entry!r}")
        out.add((str(entry["seat"]), str(entry["job"])))
    return out


def _queue_clock(task: Task, tasks: list[Task], cfg: Config, now: datetime) -> Optional[datetime]:
    """When a queued task's wait began to count, or None while it is still
    rightly waiting.

    A kind of work does not start a task while a child of a kind of work it waits for is live
    (work-kinds.yaml ``waits_for``, the runner's ``BUSY_PIDS``). So a queued task
    behind a RUNNING task of such a kind of work, inside that task's own run limit, is
    waiting, not stuck: on 2026-11-04 a negotiation task queued behind a running
    demand task was listed as stuck after 15 minutes. A blocker that hangs is
    still caught, by its own run limit. Once the blockers end, the queue limit
    counts from the last of them, not from the submission.

    A kind of work also waits for ITSELF: the runner starts one task at a time per kind of work,
    oldest first (runners/tasks/tasks/daemon.py), so a task queued behind a running
    task of its own kind of work is waiting too. On 2026-11-17 one request queued two
    chronologies; the second, a few dozen pages, waited behind the first, a
    few thousand pages, and was listed stuck after 30 minutes while the kind of work
    was doing exactly what it should."""
    since = task.last[0]
    waits = (task.work_kind, *work_kinds.KIND_WAITS_FOR.get(task.work_kind, ()))
    for other in tasks:
        if other is task or other.work_kind not in waits:
            continue
        ts, state, _reason = other.last
        if state == "RUNNING":
            if now - ts < timedelta(minutes=cfg.work_kinds[other.work_kind].run_minutes):
                return None
            continue
        if ts > since and any(s == "RUNNING" for _t, s, _r in other.events):
            since = ts
    return since


def task_items(
    seat: str,
    rows: list[dict],
    cfg: Config,
    now: datetime,
    closed: Optional[set[tuple[str, str]]] = None,
    holds: Optional[list[dict]] = None,
    revoked: Optional[set[str]] = None,
) -> list[Item]:
    """``revoked``: the kind keys the seat's authored file revokes (a task waiting on one
    is the workspace's, ``work_health_revoked``); None reads them from this checkout."""
    tasks = tasks_from_rows(rows)
    closed_work_kinds = work_health_revoked.revoked_keys(seat) if revoked is None else revoked
    out: list[Item] = []
    for task in tasks:
        if closed and (seat, task.task_id) in closed:
            continue
        ts, state, reason = task.last
        work_kind = cfg.work_kinds[task.work_kind]
        name = _task_name(task, cfg)
        work_kind_key = work_health_revoked.work_kind_hold(task, holds, parse_ts) if state in IN_FLIGHT else None
        waiting = work_health_revoked.closed_wait(seat, task, name, work_kind_key, closed_work_kinds, now, item)
        if waiting is not None:  # a kind SMD closed on purpose: the workspace's, never a proof to run
            out += waiting
            continue
        if work_kind_key:
            # Held by the kind gate (PR #3148) until SMD's proof run: waiting,
            # not running and not stuck.
            out.append(
                item(
                    seat,
                    "job_held",
                    f"{task.work_kind}:{task.task_id}:lane_unproven",
                    ts,
                    f"The {name} is waiting on SMD's proof run: {work_kind_key} (held {span(now - ts)}); "
                    "nothing runs until the kind of work is proven.",
                    f"Run the kind's proof: operator/bin/work-kind-proof.sh {seat} status.",
                    task=task.task_id,
                )
            )
            continue
        if state in IN_FLIGHT:
            phase = IN_FLIGHT[state]
            limit = work_kind.queue_minutes if phase == "queued" else work_kind.run_minutes
            clock = _queue_clock(task, tasks, cfg, now) if phase == "queued" else max(ts, task.moved or ts)
            if clock is None or now - clock < timedelta(minutes=limit):
                continue
            out.append(
                item(
                    seat,
                    "job_stuck",
                    f"{task.work_kind}:{task.task_id}:{state}",
                    clock + timedelta(minutes=limit),
                    f"The {name} has been {phase} for {span(now - ts)}; it should take under {span(timedelta(minutes=limit))}."
                    + (f" It last moved {span(now - task.moved)} ago." if task.moved and phase == "running" else ""),
                    "Check the task on the seat: a hung runner looks like work in progress forever.",
                    task=task.task_id,
                )
            )
        elif state in ENDED_BAD:
            if now - ts > timedelta(hours=cfg.ended_task_hours) or _superseded(task, tasks):
                continue
            if reason in _CLOSED_REASONS:
                # Ended on purpose by a person ("superseded": a relaunch replaced
                # this attempt): decided work, not open work.
                continue
            if state == "HELD" and reason == ASKED_REASON:
                continue
            out.append(_ended_item(seat, task, name))
        elif state == "DELIVERED":
            out += [i for i in (_noted_item(seat, task, name, cfg, now), _hand_step_item(seat, task, name, cfg, now, closed_work_kinds))
                    if i is not None]  # fmt: skip
    return out


def _ended_item(seat: str, task: Task, name: str) -> Item:
    """A task that ended held or failed: open work until someone decides."""
    ts, state, reason = task.last
    why = f" ({reason})" if reason else ""
    kind = "job_held" if state == "HELD" else "job_failed"
    return item(
        seat,
        kind,
        f"{task.work_kind}:{task.task_id}:{state}:{len(task.events)}",
        ts,
        f"The {name} {ENDED_BAD[state]}{why} at {hhmm(ts)}.",
        work_health_drafting.next_step(task.work_kind, reason)
        or "Decide: rerun, release, or tell the requester why; nothing reaches them until someone does.",
        task=task.task_id,
    )


def _noted_item(seat: str, task: Task, name: str, cfg: Config, now: datetime) -> Optional[Item]:
    """Delivered with a part left for SMD (an ``smd_noted`` drafting reason, such
    as an exhibit hold): the requester has the rest; SMD finishes that part."""
    ts, _state, reason = task.last
    step = work_health_drafting.noted(task.work_kind, reason)
    if not step or now - ts > timedelta(hours=cfg.ended_task_hours):
        return None
    return item(seat, "job_held", f"{task.work_kind}:{task.task_id}:DELIVERED:noted", ts,
                f"The {name} delivered at {hhmm(ts)} with a part left for SMD ({reason}).", step,
                task=task.task_id)  # fmt: skip


#: A task that DELIVERED, but only after a person stepped in. The requester has
#: the work and waits on nothing; the cause is SMD's to make code. Its own kind,
#: not ``job_hand_step`` (work SMD still owes a firm person), so the two-hour
#: "still waiting" reminder never mails it as owed (2026-12-05: two such lines
#: reached the Captain worded as a firm person waiting on us).
HAND_HELPED = "job_hand_helped"


def _hand_step_item(
    seat: str, task: Task, name: str, cfg: Config, now: datetime, closed: frozenset[str] | set[str] = frozenset()
) -> Optional[Item]:
    """Delivered, but only because a person stepped in: the requester got the
    work, and the cause of the hand step is still in the code. Every manual fix
    becomes code, so this is work too, not a success."""
    ts = task.last[0]
    if now - ts > timedelta(hours=cfg.ended_task_hours):
        return None
    steps = hand_steps(task, closed)
    if not steps:
        return None
    return item(
        seat,
        HAND_HELPED,
        f"{task.work_kind}:{task.task_id}:DELIVERED",
        ts,
        (
            f"The {name} was finished by the Operator at {hhmm(ts)} after it stopped"
            if task.finished_by == "operator"
            else f"The {name} delivered at {hhmm(ts)}, but only after a person stepped in"
        )
        + f" {len(steps)} time{'s' if len(steps) != 1 else ''}: {'; '.join(steps)}.",
        "Find why each step was needed and make it code, proven at $0 on this task's saved inputs; "
        "the next task like it will stop the same way.",
        task=task.task_id,
    )


# ---------------------------------------------------------------------------
# requests
# ---------------------------------------------------------------------------


def answers(row: dict) -> Optional[str]:
    """The request a reply that went out answered, or None when ``row`` is not one. The seat's own reply plugin
    writes REPLY_SENT; a reply the broker sends itself (the firm's workspace's, a task's, an SMD note) has only the
    broker's CONFIRM_SEND_DISPATCHED. The seat's request cards read the same two (overlay ``shared/request_answers``)."""
    md, action = meta(row), row.get("action_type")
    if action == "REPLY_SENT" or (action == "CONFIRM_SEND_DISPATCHED" and md.get("outcome") == "sent"):
        to = md.get("in_reply_to")
        return to if isinstance(to, str) and to else None
    return None


def request_items(
    seat: str, rows: list[dict], cfg: Config, now: datetime, closed: Optional[set[tuple[str, str]]] = None
) -> list[Item]:
    """A firm person's request (INBOUND_RECEIVED, trust_class internal) that no
    reply answered (:func:`answers`). Unlike the seat's own NO REPLY card, a task row
    does NOT excuse it: the acknowledgement is owed whether or not a task runs."""
    first_seen: dict[str, datetime] = {}
    replied = {answers(row) for row in rows}
    held: dict[str, tuple[datetime, Optional[str]]] = {}
    for ts, row in stamped(rows):
        action = row.get("action_type")
        md = meta(row)
        if action == "INBOUND_RECEIVED" and md.get("trust_class") == "internal":
            vid = md.get("vendor_message_id")
            if isinstance(vid, str) and vid and vid not in first_seen:
                first_seen[vid] = ts
        elif action == "REPLY_HELD" and isinstance(md.get("message_id"), str):
            if md.get("held_for_release") in (1, True):
                continue
            held[md["message_id"]] = (ts, reason_token(md.get("reason")))
    out: list[Item] = []
    horizon = now - timedelta(hours=cfg.request_horizon_hours)
    for vid, received in first_seen.items():
        if vid in replied or received < horizon:
            continue
        due = received + timedelta(minutes=cfg.no_reply_for(seat))
        if now < due:
            continue
        card = card_id(vid)
        if closed and (seat, card) in closed:
            continue
        if vid in held:
            held_at, why = held[vid]
            out.append(
                item(
                    seat,
                    "reply_held",
                    card,
                    max(due, held_at),
                    f"A request received {hhmm(received)} (card {card}) has had its reply held"
                    f"{f' ({why})' if why else ''} and nothing sent for {span(now - received)}.",
                    "Read the held reply and release or rewrite it; the requester has heard nothing.",
                )
            )
            continue
        out.append(
            item(
                seat,
                "no_reply",
                card,
                due,
                f"A request received {hhmm(received)} (card {card}) has had NO reply for {span(now - received)}.",
                "Find the request (team@ card with this id, or .claude/bin/requests) and answer it or find out why the Operator did not.",
            )
        )
    return out


#: The pseudo-seat for findings about this email itself.
MONITOR_SEAT = "work-health"


def missed_run_items(since: Optional[datetime], cfg: Config, now: datetime) -> list[Item]:
    """The previous successful run started too long ago: hourly slots were
    dropped or failed, and the hours between were unwatched."""
    if since is None or now - since <= timedelta(minutes=cfg.missed_run_after_minutes):
        return []
    return [
        item(
            MONITOR_SEAT,
            "monitor_gap",
            f"gap:{since.isoformat()}",
            since,
            f"Previous run missing: the last successful work-health run started {hhmm(since)}, "
            f"{span(now - since)} ago. Problems in between were reported late or not at all.",
            "Check the work-health workflow's runs (schedule dropped, or runs failing).",
        )
    ]
