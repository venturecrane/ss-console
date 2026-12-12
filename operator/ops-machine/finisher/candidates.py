"""The drafting jobs a finisher or the work runner may take, read from each enabled seat's ledger.

    python3 operator/ops-machine/finisher/candidates.py [--workspaces F] [--hours H]
        [--rows-dir D] [--now ISO]

Runs on smd-ops under ss-env (bin/ops-finisher-tick), with no model. For each
client workspace in workspaces.json whose ``finisher.enabled_kinds`` is not
empty, it reads the seat's audit ledger through the runtime-read seam (the same
read work-health uses, ``bin.lib.seam_pull``) and prints one tab-separated line
per drafting job that

* ENDED held or failed (its newest state row is ``DRAFTING_JOB_HELD`` or
  ``DRAFTING_JOB_FAILED``), inside the window;
* on a stop SMD owns: the leading code of its reason maps, in
  ``bin.lib.work_health_drafting.TRIAGE``, to one of ``OWNED`` below (a stop the
  firm was told about, ``firm_told``, is never taken);
* of an enabled kind. A job's kind is its ``document_class`` for a new draft,
  and ``revise_<document_class>`` for a revision (the SUBMITTED row's
  ``document_class`` and ``mode``): the lane-key spelling of
  ``document-drafter.revise_<class>``.

And, for the work runner (operator/workrunner, run by bin/ops-workrunner-run),
each drafting job that is still WAITING on the seat: its newest state row is
``DRAFTING_JOB_SUBMITTED`` or ``DRAFTING_JOB_QUEUED``, written more than
``QUEUED_MINUTES`` ago (a job of a kind whose lane proof is absent stays queued
and unrun on the seat, lane_proof.py), of a kind in the workspace's
``workrunner.enabled_kinds`` (empty or absent: off). Its reason code is
``workrunner_queued``.

And, for the work runner, each MEDICAL CHRONOLOGY waiting on the seat
(``lane_waiting`` with ``CHRON``), of ``medical_chronology`` (a new one) or
``revise_medical_chronology`` (an update to a delivered one) in the workspace's
``workrunner.enabled_kinds``. The chronology lane writes its own rows
(``MEDCHRON_JOB_*``, workspace_broker/medchron_verbs.py) and has no QUEUED
state: a job the seat's runner will not take because its lane proof is revoked
stays ``submitted``, and the runner writes one same-state SUBMITTED note whose
reason is ``lane_unproven: <lane key>`` (runners/jobs/jobs/lane_proof.py
``admits``). That note is what makes it the work runner's, and its lane key is
what says new or update: ``medical-chronology-maintainer`` is a new chronology,
``medical-chronology-maintainer.update_delivered`` an update. A job SMD ordered
redone (``redo_of`` on its SUBMITTED row, medchron_redo.py) is never offered: a
redo stays a hand act. A job whose first SUBMITTED row is outside the read is
never offered either, since nothing then says it is not a redo. A job the old
route runs, holds, delivered or failed is never offered; one the workspace
already holds shows on the seat as RUNNING with a reason that starts
``workrunner`` (WORKSPACE_RUNNING) and is offered again, so a run that stopped
at a safe point (``continue``), on a Machine restart, or waiting on SMD goes on
at a later tick. Such an OPEN TAKE is found whatever its age: the seat's
chronology ledger (the ``medchron_jobs`` read) lists it, and the audit read
then starts at its submission (``read_since``), since a wait on SMD can last
far longer than the usual window. Its kind comes from the take row's lane key,
``workrunner: taken by the firm's workspace (<lane key>)``.
Its reason code is ``workrunner_queued``, the same as a drafting job's. With
neither chronology kind listed, nothing here changes what is printed.

And, for the work runner, each NEGOTIATION WATCH slot waiting on the seat
(``lane_waiting`` with ``NEGOTIATION``), of ``negotiation_offers`` in the
workspace's ``workrunner.enabled_kinds``, read the same way from the lane's own
rows (``NEGOTIATION_JOB_*``, workspace_broker/negotiation_verbs.py; its queued
state is written SUBMITTED): its first SUBMITTED row (the broker's submission,
which carries ``trigger``) read, and a lane-hold note ``lane_unproven:
negotiation-watch`` on it, or a take of it already the workspace's. With
``negotiation_offers`` not listed, nothing is offered for the lane.

And, for the hand-over (docs/plans/job-runner/workspace-handoff.md), each open HAND-OVER ROW on the seat:
an ``smd_owed`` row the broker marked for the workspace (``taker`` ``workspace``), of a reason the
workspace's ``handover.reasons`` lists, read through the same seam's no-lookback ``smd_owed`` read the
hourly triage uses. Off while the workspace runner is held (``workrunner.enabled_kinds`` empty): a hand-over
is never a way round the hold (#4500). Its kind is the general kind ``as_asked`` and its reason code
``handover``; its id is the row's (a ULID, as a job's), so the claim takes it once. Only the first open row
of a thread (``conversation_id``) is offered: a later email's row waits until the one ahead has ended.

And, for the work runner, each DEMAND waiting on the seat (``lane_waiting`` with ``DEMAND``), of
``demand_letter`` in the workspace's ``workrunner.enabled_kinds``, read from the lane's own rows
(``DEMAND_JOB_*``, workspace_broker/demand_verbs.py and demand_take.py): its first SUBMITTED row (the broker's
submission, which carries ``deliverables``) read, and a lane-hold note ``lane_unproven:
demand-letter-drafter`` on it, or a take of it already the workspace's. A demand with ANY row of the old
route at work (running with no ``workrunner`` reason, held, delivered, failed: ``old_route``) is never
offered, whatever follows: the workspace never claims or re-drives a demand the old lane ran or SMD filed by
hand. With ``demand_letter`` not listed, nothing is offered for the lane.

And, for the work runner, each RECORDS REQUEST waiting on the seat (``lane_waiting`` with ``RECORDS``), of
``matter_documents`` in the workspace's ``workrunner.enabled_kinds``, read from the lane's own rows
(``RECORDS_JOB_*``, workspace_broker/records_verbs.py: its waiting state ``queued`` is written SUBMITTED): its
first SUBMITTED row (the broker's submission, which carries ``requested_by``) read, and a lane-hold note
``lane_unproven: matter-records`` on it, or a take of it already the workspace's. As for the demand, a request
with ANY row of the old route at work (running with no ``workrunner`` reason, held, in SMD's review, delivered,
failed or closed by SMD: ``old_route``) is never offered. With ``matter_documents`` not listed, nothing is
offered for the lane.

And, for the work runner, each LITIGATION JOB waiting on the seat (``lane_waiting`` with ``LITIGATION``), of
``litigation_status`` in the workspace's ``workrunner.enabled_kinds``, read from the lane's own rows
(``LITIGATION_JOB_*``, workspace_broker/litigation_verbs.py and litigation_take.py: its waiting state ``queued``
is written SUBMITTED): its first SUBMITTED row (the broker's submission, which carries ``trigger``) read, and a
lane-hold note ``lane_unproven: litigation-status`` (or one of its reports' keys) on it, or a take of it
already the workspace's. As for the demand, a job the old route ever touched is never offered. With
``litigation_status`` not listed, nothing is offered for the lane.

    CAND <workspace> <app> <job_id> <kind> <reason code>
    UNREAD <workspace> <why>          (a seat this run could not read; never "none")

Exit 0 unless workspaces.json itself cannot be read (2). Prints no request
text, no matter number and no reason sentence: codes and ids only.

Test seam: ``--rows-dir D`` reads ``D/<seat slug>.json`` (a JSON list of audit
rows, as the seam serves them) instead of the seam.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any, Iterable, Optional

OPERATOR = Path(__file__).resolve().parents[2]
if str(OPERATOR) not in sys.path:
    sys.path.insert(0, str(OPERATOR))

from bin.lib import work_health_drafting  # noqa: E402 - imported after the sys.path entry above; pure data, no I/O

#: The triage classes whose stop is SMD's to finish (work_health_drafting.STEPS).
OWNED = frozenset({"smd_resume", "smd_fix", "smd_hand", "smd_check", "smd_request"})
ENDED = {"DRAFTING_JOB_HELD": "held", "DRAFTING_JOB_FAILED": "failed"}
#: A job still waiting this long after its last state row is the work runner's to take.
QUEUED_MINUTES = 3
#: How far back a workspace with the work runner on is read: a job the runner asked the firm about
#: waits on the seat up to the question's deadline (workrunner/core/waits.py WAIT_S, 7 days), and
#: is offered again only while its SUBMITTED row is inside the read. A day more covers the edge.
QUEUED_WINDOW_HOURS = 8 * 24
WORKRUNNER_REASON = "workrunner_queued"
#: A hand-over row's kind and reason code on a candidate line.
HANDOVER_KIND = "as_asked"
HANDOVER_REASON = "handover"
STATE_ROW = re.compile(r"^DRAFTING_JOB_(SUBMITTED|QUEUED|RUNNING|DELIVERED|HELD|FAILED)$")
REASON_HEAD = re.compile(r"^[a-z0-9_.-]+")
ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
#: The note the seat's runner writes on a job whose lane proof is absent (lane_proof.HOLD_PREFIX).
LANE_HOLD = "lane_unproven: "
#: The reason on a seat row the workspace's driver moved to RUNNING while it holds the job.
WORKSPACE_RUNNING = "workrunner"


@dataclass(frozen=True)
class WaitingLane:
    """A lane with its own state rows whose waiting jobs the work runner takes (``lane_waiting``)."""

    #: Its state rows. Since 2026-12-07 each such lane has three rows of its own beside its states
    #: (workspace_broker/medchron_take.py and its twins): LANE_HELD, the lane gate's note in the job's same
    #: state; RELEASED, the workspace handing the job back to that wait (read as its waiting state);
    #: PROGRESS, a note while the workspace runs it and its take after a release (read as RUNNING).
    row: re.Pattern[str]
    #: The row its waiting state is written as.
    waiting: str
    #: Its lane keys (lane_proof.lane_key) -> the work runner's kind for each.
    kinds: dict[str, str]
    #: The lane key a take row names in brackets (``workspace_take.TAKEN``).
    take_key: re.Pattern[str]
    #: A metadata key only the job's FIRST waiting row carries (the broker's submission row).
    first: str
    #: A row read as the state it returns the job to.
    read_as: dict[str, str] = field(default_factory=dict)
    #: Whether a job with any row of the seat's own route at work (``old_route``), anywhere in its history, is
    #: never offered again, whatever rows follow. The demand's rule (2026-12-11): the workspace never claims or
    #: re-drives a demand the old lane ran, held, ended, or that SMD recorded by hand.
    old_route_final: bool = False


def _lane_row(prefix: str, states: str) -> re.Pattern[str]:
    """``<prefix>_(<states>|LANE_HELD|RELEASED|PROGRESS)``: a lane's states and its three take rows."""
    return re.compile(rf"^{prefix}_({states}|LANE_HELD|RELEASED|PROGRESS)$")


#: The chronology (no QUEUED: a waiting chronology stays SUBMITTED; a job noted before its LANE_HELD row
#: existed still carries a SUBMITTED note). Its first SUBMITTED row carries ``units``.
CHRON = WaitingLane(
    row=_lane_row("MEDCHRON_JOB", "SUBMITTED|RUNNING|DELIVERED|HELD|FAILED"),
    waiting="SUBMITTED",
    kinds={
        "medical-chronology-maintainer": "medical_chronology",
        "medical-chronology-maintainer.update_delivered": "revise_medical_chronology",
    },
    take_key=re.compile(r"\((medical-chronology-maintainer(?:\.[a-z_]{1,40})?)\)"),
    first="units",
    read_as={"RELEASED": "SUBMITTED", "PROGRESS": "RUNNING"},
)
#: The negotiation watch's slot (workspace_broker/negotiation_ledger.py: its queued state is written
#: SUBMITTED). Its first SUBMITTED row is the broker's submission, which carries ``trigger``.
NEGOTIATION = WaitingLane(
    row=_lane_row("NEGOTIATION_JOB", "SUBMITTED|RUNNING|DELIVERED|FAILED"),
    waiting="SUBMITTED",
    kinds={"negotiation-watch": "negotiation_offers"},
    take_key=re.compile(r"\((negotiation-watch)\)"),
    first="trigger",
    read_as={"RELEASED": "SUBMITTED", "PROGRESS": "RUNNING"},
)
#: The demand and its gap audit (workspace_broker/demand_ledger.py: no QUEUED, a waiting demand stays
#: SUBMITTED; its lane-gate note, progress and release have rows of their own since 2026-12-11,
#: workspace_broker/demand_take.py). Its first SUBMITTED row is the broker's submission, which carries
#: ``deliverables``. A demand the old lane ever touched is never offered (``old_route_final``).
DEMAND = WaitingLane(
    row=_lane_row("DEMAND_JOB", "SUBMITTED|RUNNING|HELD|DELIVERED|FAILED"),
    waiting="SUBMITTED",
    kinds={"demand-letter-drafter": "demand_letter"},
    take_key=re.compile(r"\((demand-letter-drafter)\)"),
    first="deliverables",
    read_as={"RELEASED": "SUBMITTED", "PROGRESS": "RUNNING"},
    old_route_final=True,
)
#: A colleague's request for documents from one matter's file (workspace_broker/records_ledger.py: its waiting
#: state ``queued`` is written SUBMITTED, records_verbs.AUDIT_TYPES; its lane-gate note, progress and release
#: have rows of their own since 2026-12-09). Its first SUBMITTED row is the broker's submission, which carries
#: ``requested_by``. A request the old lane ever touched (its review included) is never offered.
RECORDS = WaitingLane(
    row=_lane_row("RECORDS_JOB", "SUBMITTED|RUNNING|HELD|REVIEW|DELIVERED|FAILED"),
    waiting="SUBMITTED",
    kinds={"matter-records": "matter_documents"},
    take_key=re.compile(r"\((matter-records)\)"),
    first="requested_by",
    read_as={"RELEASED": "SUBMITTED", "PROGRESS": "RUNNING"},
    old_route_final=True,
)
#: The litigation status list and its reports (workspace_broker/litigation_ledger.py: its waiting state ``queued``
#: is written SUBMITTED; its lane-gate note, progress and release have rows of their own since 2026-12-12,
#: workspace_broker/litigation_take.py). Its first SUBMITTED row is the broker's submission, which carries
#: ``trigger`` (a request, or the weekday schedule). Every report's key is the one kind, run by the same job. A
#: job the old lane ever touched is never offered.
LITIGATION = WaitingLane(
    row=_lane_row("LITIGATION_JOB", "SUBMITTED|RUNNING|HELD|DELIVERED|FAILED"),
    waiting="SUBMITTED",
    kinds={
        "litigation-status": "litigation_status",
        "litigation-status.deadlines": "litigation_status",
        "litigation-status.reassign": "litigation_status",
        "litigation-status.discovery12": "litigation_status",
    },
    take_key=re.compile(r"\((litigation-status(?:\.[a-z0-9_]{1,40})?)\)"),
    first="trigger",
    read_as={"RELEASED": "SUBMITTED", "PROGRESS": "RUNNING"},
    old_route_final=True,
)
#: Every lane with its own state rows the work runner takes waiting jobs from, in the order they are read.
WAITING_LANES = (CHRON, NEGOTIATION, DEMAND, RECORDS, LITIGATION)
#: Every such lane's keys -> the work runner's kind for each (the two-switch check reads it).
LANE_KINDS = {key: kind for lane in WAITING_LANES for key, kind in lane.kinds.items()}
DEFAULT_WORKSPACES = Path(__file__).resolve().parents[1] / "workspaces.json"


def _meta(row: dict[str, Any]) -> dict[str, Any]:
    raw = row.get("metadata")
    if isinstance(raw, dict):
        return raw
    try:
        out = json.loads(raw) if isinstance(raw, str) else {}
    except ValueError:
        return {}
    return out if isinstance(out, dict) else {}


def _ts(value: Any) -> Optional[datetime]:
    if not isinstance(value, str) or not value:
        return None
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    return t if t.tzinfo else t.replace(tzinfo=timezone.utc)


def _kinds(ws: dict[str, Any], key: str) -> frozenset[str]:
    kinds = ((ws or {}).get(key) or {}).get("enabled_kinds") or []
    return frozenset(k for k in kinds if isinstance(k, str) and KIND.match(k))


def enabled(workspaces: dict[str, Any]) -> list[tuple[str, str, str, frozenset[str], frozenset[str]]]:
    """(workspace, app, seat slug, finisher kinds, work runner kinds) for each workspace with kinds on."""
    out = []
    for name, ws in sorted((workspaces.get("workspaces") or {}).items()):
        finisher, workrunner = _kinds(ws, "finisher"), _kinds(ws, "workrunner")
        seat_app = str((ws or {}).get("seat_app") or "")
        if not (finisher or workrunner) or not seat_app.startswith("hermes-") or not ws.get("app"):
            continue
        out.append((name, str(ws["app"]), seat_app[len("hermes-") :], finisher, workrunner))
    return out


def jobs(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """job_id -> {kind, state, at, reason} from the drafting state rows, in
    ledger order (the seam serves rows in ULID, that is time, order)."""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        m = STATE_ROW.match(str(row.get("action_type") or ""))
        if not m:
            continue
        md = _meta(row)
        job_id = md.get("job_id")
        if not isinstance(job_id, str) or not ULID.match(job_id):
            continue
        job = out.setdefault(job_id, {"kind": None, "state": None, "at": None, "reason": None})
        if m.group(1) == "SUBMITTED" and isinstance(md.get("document_class"), str):
            klass = md["document_class"]
            job["kind"] = f"revise_{klass}" if md.get("mode") == "revise" else klass
        job["state"] = m.group(1)
        job["at"] = _ts(row.get("ts"))
        head = REASON_HEAD.match(str(md.get("reason") or ""))
        job["reason"] = head.group(0) if head else None
    return out


def candidates(
    rows: list[dict[str, Any]], kinds: frozenset[str], now: datetime, hours: int
) -> list[tuple[str, str, str]]:
    """(job_id, kind, reason code) for each job the finisher may take."""
    out = []
    for job_id, job in jobs(rows).items():
        if job["state"] not in ("HELD", "FAILED") or job["kind"] not in kinds:
            continue
        if job["at"] is None or now - job["at"] > timedelta(hours=hours):
            continue
        cls = work_health_drafting.TRIAGE.get(job["reason"] or "")
        if cls not in OWNED:
            continue
        out.append((job_id, job["kind"], job["reason"]))
    return sorted(out)


def queued(rows: list[dict[str, Any]], kinds: frozenset[str], now: datetime) -> list[tuple[str, str, str]]:
    """(job_id, kind, ``workrunner_queued``) for each job still waiting on the seat, of a switched-on kind."""
    out = []
    for job_id, job in jobs(rows).items():
        if job["state"] not in ("SUBMITTED", "QUEUED") or job["kind"] not in kinds:
            continue
        if job["at"] is None or now - job["at"] < timedelta(minutes=QUEUED_MINUTES):
            continue
        out.append((job_id, job["kind"], WORKRUNNER_REASON))
    return sorted(out)


def lane_jobs(rows: Iterable[dict[str, Any]], lane: WaitingLane) -> dict[str, dict[str, Any]]:
    """job_id -> {kind, state, at, reason, submitted, redo} from a lane's state rows, in ledger order.
    ``submitted``: its first waiting row (the one carrying ``lane.first``) was read; ``redo``: any of its
    rows names ``redo_of``; ``kind``: from its newest lane-hold note's lane key (None for a key this file
    does not know); ``reason``: the newest row's whole reason."""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        m = lane.row.match(str(row.get("action_type") or ""))
        if not m:
            continue
        md = _meta(row)
        job_id = md.get("job_id")
        if not isinstance(job_id, str) or not ULID.match(job_id):
            continue
        if m.group(1) == "LANE_HELD" and job_id not in out:
            continue  # a note on a job whose state rows were not read notes nothing
        job = out.setdefault(
            job_id,
            {
                "kind": None,
                "state": None,
                "at": None,
                "reason": "",
                "submitted": False,
                "redo": False,
                "old_route": False,
            },
        )
        reason = md["reason"] if isinstance(md.get("reason"), str) else ""
        if m.group(1) == lane.waiting and lane.first in md and "state" not in md:
            job["submitted"] = True
        if md.get("redo_of"):
            job["redo"] = True
        if reason.startswith(LANE_HOLD):
            job["kind"] = lane.kinds.get(reason[len(LANE_HOLD) :].strip())
        elif reason.startswith(WORKSPACE_RUNNING) and (key := lane.take_key.search(reason)):
            # The take row names the lane key: "workrunner: taken by the firm's workspace (<key>)".
            job["kind"] = lane.kinds.get(key.group(1))
        if m.group(1) == "PROGRESS" and not reason.startswith(WORKSPACE_RUNNING):
            continue  # a note on a job's own state that names no take: changes nothing
        if lane.old_route_final and old_route(m.group(1), reason):
            job["old_route"] = True
        if m.group(1) != "LANE_HELD":  # the note leaves the job in the state it is in
            job["state"] = lane.read_as.get(m.group(1), m.group(1))
        job["at"] = _ts(row.get("ts"))
        job["reason"] = reason
    return out


def old_route(row: str, reason: str) -> bool:
    """Whether a lane row shows the seat's own route at the job, or the job ended: running with no
    ``workrunner`` reason (the old lane claimed it, a person resumed it, or SMD's hand delivery recorded it),
    held, in review (a records reply waiting on SMD's read), delivered or failed. The workspace's own take and
    progress carry a ``workrunner`` reason."""
    if row == "RUNNING":
        return not reason.startswith(WORKSPACE_RUNNING)
    return row in ("HELD", "REVIEW", "DELIVERED", "FAILED")


def lane_waiting(
    rows: list[dict[str, Any]], kinds: frozenset[str], now: datetime, lane: WaitingLane
) -> list[tuple[str, str, str]]:
    """(job_id, kind, ``workrunner_queued``) for each job of ``lane`` the work runner may take or go on with:
    held unrun on the seat by its lane proof, or already the workspace's; never a redo, never one the old
    route runs, holds or ended, never one whose first row was not read. Nothing for a lane none of whose
    kinds the workspace switched on."""
    if not kinds & frozenset(lane.kinds.values()):
        return []
    out = []
    for job_id, job in lane_jobs(rows, lane).items():
        if not job["submitted"] or job["redo"] or job["old_route"] or job["kind"] not in kinds or job["at"] is None:
            continue
        if job["state"] == lane.waiting and job["reason"].startswith(LANE_HOLD):
            if now - job["at"] < timedelta(minutes=QUEUED_MINUTES):
                continue
        elif not (job["state"] == "RUNNING" and job["reason"].startswith(WORKSPACE_RUNNING)):
            continue
        out.append((job_id, job["kind"], WORKRUNNER_REASON))
    return sorted(out)


def open_takes(entries: Iterable[dict[str, Any]]) -> list[str]:
    """The job ids of chronologies the workspace holds now, of ANY age, from the seat's chronology ledger
    (the ``medchron_jobs`` read): running with a reason that starts ``workrunner``, and not a redo. A take can
    wait on SMD for weeks (a page-allowance approval held to the next cycle, or an answer only SMD gives),
    far past the audit read's window; these ids move that window back so the job is still found."""
    out = []
    for e in entries:
        job_id, reason = e.get("id"), e.get("reason")
        if not isinstance(job_id, str) or not ULID.match(job_id) or e.get("redo_of"):
            continue
        if e.get("state") == "running" and isinstance(reason, str) and reason.startswith(WORKSPACE_RUNNING):
            out.append(job_id)
    return sorted(out)


def handover_reasons(ws: dict[str, Any]) -> frozenset[str]:
    """The reasons this workspace takes hand-overs for; none while its runner is held."""
    if not _kinds(ws, "workrunner"):
        return frozenset()
    found = ((ws or {}).get("handover") or {}).get("reasons") or []
    return frozenset(r for r in found if isinstance(r, str) and KIND.match(r))


def handovers(owed: Iterable[dict[str, Any]], reasons: frozenset[str]) -> list[tuple[str, str, str]]:
    """(row id, ``as_asked``, ``handover``) for each open hand-over row of a listed reason that is FIRST in its
    thread, oldest first. A later email's row in the same thread (``conversation_id``) waits until every row
    ahead of it there has ended (delivered, or back with SMD): one thread is worked one row at a time, and a
    row whose thread the seat has not resolved yet is not offered (the seat's sweep fills it)."""
    if not reasons:
        return []
    rows = sorted(
        (r for r in owed if isinstance(r, dict) and r.get("taker") == "workspace"),
        key=lambda r: (str(r.get("created_at") or ""), str(r.get("id"))),
    )
    first: dict[str, str] = {}
    for r in rows:
        thread = str(r.get("conversation_id") or "")
        if thread:
            first.setdefault(thread, str(r.get("id")))
    return [
        (str(r["id"]), HANDOVER_KIND, HANDOVER_REASON)
        for r in rows
        if r.get("reason") in reasons
        and ULID.match(str(r.get("id") or ""))
        and r.get("conversation_id")
        and first.get(str(r["conversation_id"])) == str(r["id"])
    ]


def _seam_owed(slug: str) -> list[dict[str, Any]]:
    page = _seam_client(slug).read_page("smd_owed")
    if not isinstance(page, dict) or page.get("unavailable"):
        raise RuntimeError("the seat's owed rows are not served")
    return [e for e in page.get("entries") or [] if isinstance(e, dict)]


def ulid_time(ulid: str) -> datetime:
    """When a ULID was made (its first ten characters are milliseconds since the epoch)."""
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    ms = 0
    for ch in ulid[:10]:
        ms = ms * 32 + alphabet.index(ch)
    return datetime.fromtimestamp(ms / 1000, tz=timezone.utc)


def read_since(now: datetime, hours: int, waiting: bool, takes: list[str]) -> datetime:
    """Where a seat's audit read starts: back past ``--hours`` (a job's SUBMITTED row is read even when it
    ended near the window's edge), back QUEUED_WINDOW_HOURS when the work runner is on, and back to the
    oldest open take's submission, whatever its age, so its first SUBMITTED row and its take row are read."""
    since = now - timedelta(hours=max(hours + 24, QUEUED_WINDOW_HOURS if waiting else 0))
    if takes:
        since = min(since, min(ulid_time(t) for t in takes) - timedelta(minutes=5))
    return since


def _seam_client(slug: str) -> Any:
    from bin.lib import seam_pull  # the network read, only off the test seam

    client = seam_pull.seam_client_from_env(slug)
    if client is None:
        raise RuntimeError("no runtime-read credential in this environment")
    return client


def _seam_takes(slug: str) -> list[str]:
    page = _seam_client(slug).read_page("medchron_jobs")
    return open_takes(e for e in page.get("entries") or [] if isinstance(e, dict))


def _seam_rows(slug: str, since: datetime) -> list[dict[str, Any]]:
    client = _seam_client(slug)
    floor = _ulid_floor(since)
    rows: list[dict[str, Any]] = []
    cursor: Optional[str] = floor
    while cursor:
        page = client.read_page("audit_export", cursor=cursor)
        rows.extend(e for e in page["entries"] if isinstance(e, dict))
        cursor = page.get("cursor")
    return rows


def _ulid_floor(ts: datetime) -> str:
    alphabet = "0123456789ABCDEFGHJKMNPQRSTVWXYZ"
    ms, out = int(ts.timestamp() * 1000), ""
    for _ in range(10):
        out = alphabet[ms % 32] + out
        ms //= 32
    return out + "0" * 16


def main(argv: Optional[list[str]] = None) -> int:
    ap = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    ap.add_argument("--workspaces", default=str(DEFAULT_WORKSPACES))
    ap.add_argument("--hours", type=int, default=48, help="how far back an ended job is still taken")
    ap.add_argument("--rows-dir", help="test seam: <dir>/<seat slug>.json holds the rows")
    ap.add_argument("--now", help="test seam: ISO 8601 instant")
    a = ap.parse_args(argv)
    try:
        workspaces = json.loads(Path(a.workspaces).read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"workspaces list unreadable: {type(exc).__name__}", file=sys.stderr)
        return 2
    now = _ts(a.now) if a.now else datetime.now(timezone.utc)
    assert now is not None
    for name, app, slug, kinds, waiting in enabled(workspaces):
        try:
            if a.rows_dir:
                rows = json.loads((Path(a.rows_dir) / f"{slug}.json").read_text(encoding="utf-8"))
            else:
                # Only a workspace with a chronology kind on reads the chronology ledger for open takes.
                takes = _seam_takes(slug) if waiting & frozenset(CHRON.kinds.values()) else []
                rows = _seam_rows(slug, read_since(now, a.hours, bool(waiting), takes))
        except Exception as exc:  # noqa: BLE001 - an unread seat is a line, never "nothing to do"
            print(f"UNREAD\t{name}\t{type(exc).__name__}")
            continue
        found = candidates(rows, kinds, now, a.hours) + queued(rows, waiting, now)
        found += [c for lane in WAITING_LANES for c in lane_waiting(rows, waiting, now, lane)]
        reasons = handover_reasons((workspaces.get("workspaces") or {}).get(name) or {})
        if reasons:
            try:
                if a.rows_dir:
                    owed = json.loads((Path(a.rows_dir) / f"{slug}.owed.json").read_text(encoding="utf-8"))
                else:
                    owed = _seam_owed(slug)
            except Exception as exc:  # noqa: BLE001 - an unread seat is a line, never "nothing to do"
                print(f"UNREAD\t{name}\t{type(exc).__name__}")
                owed = []
            found += handovers(owed, reasons)
        for job_id, kind, reason in found:
            print(f"CAND\t{name}\t{app}\t{job_id}\t{kind}\t{reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
