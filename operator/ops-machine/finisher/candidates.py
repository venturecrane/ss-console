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
(``chron_waiting``), of ``medical_chronology`` (a new one) or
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

And, the same way, each RECORDS job (kind ``records``; rows ``RECORDS_JOB_*``,
lane key ``matter-records``) noted by the lane gate (a ``RECORDS_JOB_LANE_HELD``
or ``RECORDS_JOB_RELEASED`` row, or the note on its ``records_jobs`` ledger
row), or already the workspace's; one with no note is the old route's. Both
lanes are one table (``LANES``); with no kind of either listed, nothing
printed changes. docs/runbooks/operator/finisher.md says the rest.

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
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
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
STATE_ROW = re.compile(r"^DRAFTING_JOB_(SUBMITTED|QUEUED|RUNNING|DELIVERED|HELD|FAILED)$")
REASON_HEAD = re.compile(r"^[a-z0-9_.-]+")
ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
KIND = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
#: The note the seat's runner writes on a job whose lane proof is absent (lane_proof.HOLD_PREFIX).
LANE_HOLD = "lane_unproven: "
#: The reason on a seat row the workspace's driver moved to RUNNING while it holds the job.
WORKSPACE_RUNNING = "workrunner"


@dataclass(frozen=True)
class TakenLane:
    """A lane the firm's workspace takes jobs from (runners/jobs/jobs/workspace_take.py): its state rows, its
    lane keys and the work runner's kind for each, the seat ledger read that lists its open takes of any age
    (None: its takes are short, the audit read's window holds them), the metadata key its first SUBMITTED
    row carries, and the row its lane gate writes for a hold note on a job in the same state (None: the
    note rides a state row of its own)."""

    row: re.Pattern[str]
    lane_keys: dict[str, str]
    ledger_read: Optional[str]
    first: str
    held: Optional[str]
    take_key: re.Pattern[str]

    @property
    def kinds(self) -> frozenset[str]:
        return frozenset(self.lane_keys.values())


def taken_lane_waiting(
    prefix: str, lane_keys: dict[str, str], ledger_read: Optional[str], *, first: str, held: Optional[str] = None
) -> TakenLane:
    """The binding of one lane the workspace takes from: its rows ``<prefix>_<STATE>``, and its take row's lane
    key in brackets (``workrunner: taken by the firm's workspace (<lane key>)``)."""
    keys = "|".join(re.escape(k) for k in sorted(lane_keys, key=len, reverse=True))
    return TakenLane(
        row=re.compile(rf"^{re.escape(prefix)}_(SUBMITTED|RELEASED|PROGRESS|RUNNING|REVIEW|DELIVERED|HELD|FAILED)$"),
        lane_keys=dict(lane_keys),
        ledger_read=ledger_read,
        first=first,
        held=held,
        take_key=re.compile(rf"\(({keys})\)"),
    )


#: The chronology's lane keys (lane_proof.lane_key) -> the work runner's kind for each.
CHRON_KINDS = {
    "medical-chronology-maintainer": "medical_chronology",
    "medical-chronology-maintainer.update_delivered": "revise_medical_chronology",
}
#: The chronology (no QUEUED: a waiting one stays SUBMITTED; first row carries ``units``) and records (first
#: row carries ``requested_by``); each gate note is its own ``*_LANE_HELD`` row (an old SUBMITTED note still reads).
CHRON = taken_lane_waiting("MEDCHRON_JOB", CHRON_KINDS, "medchron_jobs", first="units", held="MEDCHRON_JOB_LANE_HELD")
RECORDS = taken_lane_waiting(
    "RECORDS_JOB", {"matter-records": "records"}, "records_jobs", first="requested_by", held="RECORDS_JOB_LANE_HELD"
)
LANES = (CHRON, RECORDS)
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


def lane_jobs(rows: Iterable[dict[str, Any]], lane: TakenLane = CHRON) -> dict[str, dict[str, Any]]:
    """job_id -> {kind, state, at, reason, submitted, redo, noted} from a lane's state rows, in ledger order.
    ``submitted``: its first SUBMITTED row (the one carrying the lane's ``first`` key) was read; ``redo``: any
    of its rows names ``redo_of``; ``kind``: from its newest lane-hold note's or take row's lane key (None
    for a key this file does not know); ``reason``: the newest row's whole reason; ``noted``: the newest row
    carries a lane note or a take."""
    out: dict[str, dict[str, Any]] = {}
    for row in rows:
        action = str(row.get("action_type") or "")
        m = lane.row.match(action)
        if not m and not (lane.held and action == lane.held):
            continue
        md = _meta(row)
        job_id = md.get("job_id")
        if not isinstance(job_id, str) or not ULID.match(job_id):
            continue
        if not m:
            _held_note(out.get(job_id), md, lane, row)  # the gate's note on the job's current state
            continue
        job = out.setdefault(
            job_id, {"kind": None, "state": None, "at": None, "reason": "", "submitted": False, "redo": False}
        )
        reason = md["reason"] if isinstance(md.get("reason"), str) else ""
        if m.group(1) == "SUBMITTED" and lane.first in md and "state" not in md:
            job["submitted"] = True
        if md.get("redo_of"):
            job["redo"] = True
        if reason.startswith(LANE_HOLD):
            job["kind"] = lane.lane_keys.get(reason[len(LANE_HOLD) :].strip())
        elif reason.startswith(WORKSPACE_RUNNING) and (key := lane.take_key.search(reason)):
            # The take row names the lane key: "workrunner: taken by the firm's workspace (<key>)".
            job["kind"] = lane.lane_keys.get(key.group(1))
        if m.group(1) == "PROGRESS" and not reason.startswith(WORKSPACE_RUNNING):
            continue  # a stage note on a job's own state: changes nothing
        # A take given back (``<prefix>_RELEASED``, running -> the lane's waiting state, noted lane_unproven)
        # is the job waiting again, read exactly as the release's SUBMITTED row is; a re-take writes a
        # PROGRESS row with a ``workrunner`` reason, which is the workspace holding it again (RUNNING).
        state = m.group(1)
        job["state"] = {"RELEASED": "SUBMITTED", "PROGRESS": "RUNNING"}.get(state, state)
        job["at"] = _ts(row.get("ts"))
        job["reason"] = reason
    return out


def _held_note(job: Optional[dict[str, Any]], md: dict[str, Any], lane: TakenLane, row: dict[str, Any]) -> None:
    """A lane-held row: the gate's note on the job in its current state, read as a SUBMITTED note is (its key
    says the kind; an empty one clears it). A job with no state row read has nothing for it to note."""
    reason = md["reason"] if isinstance(md.get("reason"), str) else ""
    if job is None or (reason and not reason.startswith(LANE_HOLD)):
        return
    if reason:
        job["kind"] = lane.lane_keys.get(reason[len(LANE_HOLD) :].strip())
    job["at"] = _ts(row.get("ts"))
    job["reason"] = reason


def chron_jobs(rows: Iterable[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The chronology's jobs (``lane_jobs`` of CHRON)."""
    return lane_jobs(rows, CHRON)


def lane_waiting(
    rows: list[dict[str, Any]],
    kinds: frozenset[str],
    now: datetime,
    lane: TakenLane = CHRON,
    notes: Optional[dict[str, str]] = None,
) -> list[tuple[str, str, str]]:
    """(job_id, kind, ``workrunner_queued``) for each job of a lane the work runner may take or go on with:
    held unrun on the seat (noted by its lane proof, in the audit or on the lane's own ledger row,
    ``notes``), or already the workspace's; never a redo, never one the old route runs, holds or ended,
    never one whose first row was not read."""
    if not kinds & lane.kinds:
        return []
    out = []
    for job_id, job in lane_jobs(rows, lane).items():
        key = (notes or {}).get(job_id)
        if job["state"] == "SUBMITTED" and key in lane.lane_keys and not job["reason"].startswith(LANE_HOLD):
            job["kind"], job["reason"] = lane.lane_keys[key], f"{LANE_HOLD}{key}"  # the ledger's own note
        if not job["submitted"] or job["redo"] or job["kind"] not in kinds or job["at"] is None:
            continue
        if job["state"] == "SUBMITTED" and job["reason"].startswith(LANE_HOLD):
            if now - job["at"] < timedelta(minutes=QUEUED_MINUTES):
                continue
        elif not (job["state"] == "RUNNING" and job["reason"].startswith(WORKSPACE_RUNNING)):
            continue
        out.append((job_id, job["kind"], WORKRUNNER_REASON))
    return sorted(out)


def chron_waiting(rows: list[dict[str, Any]], kinds: frozenset[str], now: datetime) -> list[tuple[str, str, str]]:
    """The chronology's waiting jobs (``lane_waiting`` of CHRON)."""
    return lane_waiting(rows, kinds, now, CHRON)


#: A lane ledger's states for a job still waiting on the seat (the chronology's ``submitted``, records' ``queued``).
WAITING_STATES = ("submitted", "queued")


def open_takes(entries: Iterable[dict[str, Any]]) -> list[str]:
    """The job ids the workspace holds or may take now, of ANY age, from each lane's own ledger (the
    ``medchron_jobs`` and ``records_jobs`` reads): running with a reason that starts ``workrunner`` (a take),
    or still waiting with the lane gate's note (``ledger_notes``); never a redo. A take can wait on SMD for
    weeks (a page-allowance approval, a full volume settled days later), and a job held at the gate can wait
    longer still, far past the audit read's window; these ids move that window back so the job is found."""
    out = []
    for e in entries:
        job_id, reason = e.get("id"), e.get("reason")
        if not isinstance(job_id, str) or not ULID.match(job_id) or e.get("redo_of"):
            continue
        if e.get("state") == "running" and isinstance(reason, str) and reason.startswith(WORKSPACE_RUNNING):
            out.append(job_id)
        elif job_id in ledger_notes([e]):
            out.append(job_id)
    return sorted(out)


def ledger_notes(entries: Iterable[dict[str, Any]]) -> dict[str, str]:
    """job_id -> lane key of each job a lane's ledger shows waiting with the gate's note on its row: one noted
    before its audit carried the note (the ``*_LANE_HELD`` rows, 2026-12-07; noted once) is still found."""
    out = {}
    for e in entries:
        job_id, reason = e.get("id"), e.get("reason")
        if not isinstance(job_id, str) or not ULID.match(job_id) or e.get("redo_of"):
            continue
        if e.get("state") in WAITING_STATES and isinstance(reason, str) and reason.startswith(LANE_HOLD):
            out[job_id] = reason[len(LANE_HOLD) :].strip()
    return out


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


def _seam_ledger(slug: str, waiting: frozenset[str]) -> list[dict[str, Any]]:
    """The rows of each lane's own ledger, for every lane with a kind switched on. A seat on a release that
    does not serve a lane's read yet answers "unknown kind" (404): that lane is read from its audit rows
    alone, and the tick says so once a day (``_not_served``), never ``UNREAD`` every tick."""
    import urllib.error

    out: list[dict[str, Any]] = []
    for lane in LANES:
        if lane.ledger_read and waiting & lane.kinds:
            try:
                page = _seam_client(slug).read_page(lane.ledger_read)
            except urllib.error.HTTPError as exc:
                if exc.code != 404:
                    raise
                _not_served(slug, lane.ledger_read)
                continue
            out += [e for e in page.get("entries") or [] if isinstance(e, dict)]
    return out


def _not_served(slug: str, kind: str, now: Optional[datetime] = None) -> None:
    """One stderr line a day per seat and read: that seat does not serve the read yet."""
    day = (now or datetime.now(timezone.utc)).strftime("%Y-%m-%d")
    mark = Path.home() / "finisher" / f".unserved-{slug}-{kind}-{day}"
    if mark.exists():
        return
    try:
        mark.parent.mkdir(parents=True, exist_ok=True)
        mark.touch()
    except OSError:
        pass  # saying it again tomorrow-or-sooner is better than not reading the seat
    print(f"LEDGER_NOT_SERVED {slug} {kind}: read from its audit rows alone", file=sys.stderr)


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
        ledger: list[dict[str, Any]] = []
        try:
            if a.rows_dir:
                rows = json.loads((Path(a.rows_dir) / f"{slug}.json").read_text(encoding="utf-8"))
            else:
                # Only a workspace with a kind of a lane on reads that lane's ledger (its takes and notes).
                ledger = _seam_ledger(slug, waiting)
                rows = _seam_rows(slug, read_since(now, a.hours, bool(waiting), open_takes(ledger)))
        except Exception as exc:  # noqa: BLE001 - an unread seat is a line, never "nothing to do"
            print(f"UNREAD\t{name}\t{type(exc).__name__}")
            continue
        found = candidates(rows, kinds, now, a.hours) + queued(rows, waiting, now)
        notes = ledger_notes(ledger) if not a.rows_dir else {}
        found += [c for lane in LANES for c in lane_waiting(rows, waiting, now, lane, notes)]
        for job_id, kind, reason in found:
            print(f"CAND\t{name}\t{app}\t{job_id}\t{kind}\t{reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
