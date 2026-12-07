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


def _seam_rows(slug: str, since: datetime) -> list[dict[str, Any]]:
    from bin.lib import seam_pull  # the network read, only off the test seam

    client = seam_pull.seam_client_from_env(slug)
    if client is None:
        raise RuntimeError("no runtime-read credential in this environment")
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
    # The window reaches back past --hours so a job's SUBMITTED row (its kind)
    # is read even when it ended near the window's edge.
    for name, app, slug, kinds, waiting in enabled(workspaces):
        since = now - timedelta(hours=max(a.hours + 24, QUEUED_WINDOW_HOURS if waiting else 0))
        try:
            if a.rows_dir:
                rows = json.loads((Path(a.rows_dir) / f"{slug}.json").read_text(encoding="utf-8"))
            else:
                rows = _seam_rows(slug, since)
        except Exception as exc:  # noqa: BLE001 - an unread seat is a line, never "nothing to do"
            print(f"UNREAD\t{name}\t{type(exc).__name__}")
            continue
        for job_id, kind, reason in candidates(rows, kinds, now, a.hours) + queued(rows, waiting, now):
            print(f"CAND\t{name}\t{app}\t{job_id}\t{kind}\t{reason}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
