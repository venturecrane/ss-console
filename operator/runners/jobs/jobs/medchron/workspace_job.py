"""The firm's workspace takes a waiting chronology from the seat, and gives it back.

    python -m jobs.medchron.workspace_job take <job_id> --by workrunner
    python -m jobs.medchron.workspace_job progress <job_id> <marker> --by workrunner
    python -m jobs.medchron.workspace_job hold-allowance <job_id> <pages> <left> <over> --by workrunner
    python -m jobs.medchron.workspace_job release <job_id> --by workrunner
    python -m jobs.medchron.workspace_job end <job_id> could-not <reason_code> --by workrunner
    python -m jobs.medchron.workspace_job approved <job_id> --by workrunner      (prints an integer)

and the delivery: ``python -m jobs.medchron.deliver_by_smd ... --by workrunner``,
which requires the take and closes it. SMD decides a page-allowance wait with
``python -m jobs.medchron.allowance approve|decline <job_id> --by NAME``.

Root only, on the seat, with the jobs venv's python, like ``deliver_by_smd``.
Each prints one JSON line and exits 0 (done), 4 (already so: an idempotent
repeat, nothing written), 2 (refused, nothing written) or 3 (a write failed
partway; the same command again finishes it).

WHY (2026-12-07). The chronology moves onto the rebuilt job runner in the
firm's workspace. While the workspace works a job, the seat shows it running
there with a progress line a status question reads, and the seat's own route
never runs it too, even if its lane proof is re-opened by a rollback.

THE TAKE, in this order: the daemon state ``workrunner``
(``lane_proof.WORKSPACE_STATE``: ``admits`` never admits it, and with
``claimed`` false no restart resumes it and no wipe ends it); the queued
envelope renamed into the job dir (the daemon's claim makes the same atomic
rename, so of two at once exactly one wins); a copy of it back at
``<queue>/<job>.json`` (written as a dotfile the daemon's scan skips, then
renamed), so the envelope read keeps finding it until the job ends; the
lane-hold marker beside it; then the ledger ``running`` with the reason
``workrunner: taken by the firm's workspace (<lane key>)``, the key saying new
or update. Every row an open take writes keeps the ``workrunner`` prefix: the
ops machine's pickup offers a chronology again only on such a row or on the
waiting note.

PROGRESS is a stage note (the marker the workspace's ``continue:`` line names);
it writes no audit row. A PAGE-ALLOWANCE WAIT stays ``running``: its reason is
``workrunner: waiting on page allowance approval: ...`` with the figures, and
the ops machine sends the one email; the seat pages nobody. RELEASE puts the
row back ``submitted`` with its waiting note (the broker admits that move only
off a ``workrunner`` reason) and removes the job dir, leaving the queue file as
it was before the take. END records ``failed`` with the workspace's code and
sets the envelope aside.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from typing import Any, Callable

from .. import hand_delivery, lane_proof, run_record, smd_stop
from ..broker_client import BrokerError
from ..hand_delivery import Refused
from . import allowance

STATE = lane_proof.WORKSPACE_STATE
#: Every row an open take writes starts with this (``medchron_take.WORKRUNNER_PREFIX``).
PREFIX = "workrunner"
TAKEN = "workrunner: taken by the firm's workspace ({key})"
#: The wait for SMD's approval of pages past the allowance (``allowance.WORKSPACE_WAITING``).
WAITING = allowance.WORKSPACE_WAITING
HOLD_NAME = "lane-hold.json"
#: The daemon fields a release keeps (``_keep_only``): what SMD decided and what was spent.
KEPT_ON_RELEASE = ("attempts", "allowance_decision", "allowance_hold", "cents")
#: Dates a work-runner job's spend on its row (``workspace_broker/medchron_take.DEBIT_NOW``).
DEBIT_NOW = "debit_now"
#: A stage note as the broker keeps it (``medchron_progress._STAGE_RE``).
MARKER = re.compile(r"\A[a-z][a-z0-9_]{0,59}\Z")
_CODE = re.compile(r"\A[a-z][a-z0-9_]{0,47}\Z")
#: Exit codes.
DONE, REFUSED, PARTWAY, ALREADY = 0, 2, 3, 4


class Already(Exception):
    """The act is already so; nothing was written."""


def _envelope(d: Any, job_id: str) -> dict[str, Any]:
    for p in (d.job_dir(job_id) / "envelope.json", d.queue / f"{job_id}.json"):
        try:
            env = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        return env if isinstance(env, dict) else {}
    return {}


def _row(d: Any, job_id: str) -> dict[str, Any]:
    row = d.broker.status(job_id)
    if row is None:
        raise Refused(f"there is no chronology job {job_id}")
    return row


def _mine(d: Any, job_id: str, by: str) -> tuple[dict[str, Any], dict[str, Any]]:
    """The ledger row and daemon state of a job ``by`` has taken."""
    row, st = _row(d, job_id), d._daemon_state(job_id)
    if st.get("state") != STATE or st.get("taken_by") != by:
        raise Refused(f"job {job_id} is not taken by {by} (its daemon state reads {st.get('state')})")
    return row, st


def _ours(row: dict[str, Any]) -> bool:
    return row.get("state") == "running" and str(row.get("reason") or "").startswith(PREFIX)


def take(d: Any, job_id: str, *, by: str) -> dict[str, Any]:
    st = d._daemon_state(job_id)
    if st.get("state") == STATE:
        if st.get("taken_by") != by:
            raise Refused(f"job {job_id} is already taken by {st.get('taken_by')}")
        row = _row(d, job_id)
        if _ours(row) and str(row.get("reason") or "").startswith(WAITING):
            # The workspace takes the job at every sitting: a wait a new cycle or a raised
            # allowance has freed goes back to running (the recorder still checks the pages).
            return _record_take(d, job_id, st["lane_key"])
        if _ours(row):
            raise Already(f"job {job_id} is already taken by {by}")
        if row.get("state") != "submitted":
            raise Refused(f"job {job_id} is {row.get('state')}")
        return _record_take(d, job_id, st["lane_key"])  # the ledger move did not land last time
    row = _row(d, job_id)
    queued = d.queue / f"{job_id}.json"
    if row.get("state") != "submitted" or not queued.is_file() or st.get("claimed"):
        raise Refused(f"job {job_id} is {row.get('state')} and not waiting in the queue; only a waiting job is taken")
    key = lane_proof.lane_key(d.LANE, _envelope(d, job_id))
    jd = d.job_dir(job_id)
    jd.mkdir(parents=True, exist_ok=True, mode=0o700)
    d._write_state(job_id, state=STATE, claimed=False, taken_by=by, taken_at=d.clock(), lane_key=key)
    if not lane_proof.claim_move(queued, jd / "envelope.json"):
        if not d._daemon_state(job_id).get("claimed"):
            (jd / "daemon.json").unlink(missing_ok=True)
        raise Refused(f"the seat's own route claimed job {job_id} first; nothing was taken")
    tmp = d.queue / f".{job_id}.json.take"
    shutil.copy2(jd / "envelope.json", tmp)
    os.replace(tmp, queued)
    lane_proof.set_aside_hold(d, job_id, jd / HOLD_NAME)
    return _record_take(d, job_id, key)


def _record_take(d: Any, job_id: str, key: str) -> dict[str, Any]:
    fields = {"reason": TAKEN.format(key=key), "run": run_record.block("start", by="code", with_release=True)}
    d.broker.record(job_id, "running", fields)
    return {"ok": True, "job_id": job_id, "lane_key": key}


def progress(d: Any, job_id: str, *, by: str, marker: str, cents: int | None = None) -> dict[str, Any]:
    """The stage note, and with ``cents`` the job's cost so far on its row: the month's budget
    counts a running job's spend (``_DEBITS_SQL``: a row with cents), dated now; never its pages."""
    if not MARKER.match(marker):
        raise Refused("the marker must be a-z, 0-9 and _, from a letter, at most 60 characters")
    _cents_ok(cents)
    row, st = _mine(d, job_id, by)
    if not _ours(row):
        raise Refused(f"job {job_id} is {row.get('state')}; progress lands only while the workspace runs it")
    spend = cents is not None and cents != int(row.get("cents") or 0)
    if st.get("progress") == marker and row.get("stage") == marker and not spend:
        raise Already(f"job {job_id} already shows {marker}")
    d.broker.record(job_id, "running", {"stage": marker})
    if spend:
        d._write_state(job_id, cents=cents)  # first: the recorder reads it as the work runner's own cost
        d.broker.record(job_id, "running", {"cents": cents, DEBIT_NOW: True})
    d._write_state(job_id, progress=marker)
    return {"ok": True, "job_id": job_id, "marker": marker, **({"cents": cents} if cents is not None else {})}


def _cents_ok(cents: int | None) -> None:
    if cents is not None and (isinstance(cents, bool) or not isinstance(cents, int) or cents < 0):
        raise Refused("--cents must be a whole number of cents, 0 or more")


def hold_allowance(d: Any, job_id: str, *, by: str, pages: int, left: int, over: int) -> dict[str, Any]:
    """The wait for SMD's approval of pages past the allowance: still ``running``."""
    if min(pages, left) < 0 or over <= 0:
        raise Refused("the wait needs pages and left >= 0, and over > 0")
    row, st = _mine(d, job_id, by)
    reason = f"{WAITING}: the matter's file is {pages:,} pages, {left:,} remain in the allowance, over by {over:,}"
    if row.get("reason") == reason:
        raise Already(f"job {job_id} already waits on this approval")
    if not _ours(row):
        raise Refused(f"job {job_id} is {row.get('state')}; only a job the workspace runs waits on the allowance")
    attempt = int(st.get("attempts") or 0) + 1
    fig = {"pages": pages, "remaining": left, "over": over, "projected_cents": 0, "attempt": attempt}
    d._write_state(job_id, attempts=attempt, allowance_hold=fig)
    d.broker.record(job_id, "running", {"reason": reason})
    return {"ok": True, "job_id": job_id, "waiting": reason}


def release(d: Any, job_id: str, *, by: str) -> dict[str, Any]:
    st = d._daemon_state(job_id)
    row = _row(d, job_id)
    if st.get("state") != STATE:
        if row.get("state") == "submitted" and str(row.get("reason") or "").startswith(lane_proof.HOLD_PREFIX):
            raise Already(f"job {job_id} is already waiting")
        raise Refused(f"job {job_id} is not taken by a workspace")
    row, st = _mine(d, job_id, by)
    waiting = f"{lane_proof.HOLD_PREFIX}{st.get('lane_key') or lane_proof.lane_key(d.LANE, _envelope(d, job_id))}"
    if _ours(row):
        d.broker.record(job_id, "submitted", {"reason": waiting})
    elif not (row.get("state") == "submitted" and row.get("reason") == waiting):
        raise Refused(f"job {job_id} is {row.get('state')}; only a job the workspace runs is released")
    jd = d.job_dir(job_id)
    if (jd / HOLD_NAME).is_file():
        os.replace(jd / HOLD_NAME, lane_proof._hold_path(d, job_id))
    queued = d.queue / f"{job_id}.json"
    if not queued.is_file() and (jd / "envelope.json").is_file():
        os.replace(jd / "envelope.json", queued)
    _keep_only(d, job_id, st)
    return {"ok": True, "job_id": job_id, "waiting": waiting}


def _keep_only(d: Any, job_id: str, st: dict[str, Any]) -> None:
    """Remove from the job dir what a fresh take rebuilds; keep what SMD decided: the
    approval file (the pages approved past the allowance) and the daemon fields that carry
    the attempts, the decision and the cost so far. A later take merges into them, so a
    second approval of the same pages is already so (``allowance.plan_approve``)."""
    jd = d.job_dir(job_id)
    for p in list(jd.iterdir()) if jd.is_dir() else []:
        if p.name == allowance.APPROVAL_FILE:
            continue
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
        else:
            p.unlink(missing_ok=True)
    kept = {k: st[k] for k in KEPT_ON_RELEASE if k in st}
    if kept:
        (jd / "daemon.json").write_text(json.dumps(kept, indent=1), encoding="utf-8")
    elif jd.is_dir() and not any(jd.iterdir()):
        jd.rmdir()


def end(d: Any, job_id: str, *, by: str, code: str, cents: int | None = None) -> dict[str, Any]:
    """The workspace could not finish it: ``failed`` with its reason code, and with ``cents``
    its cost so far, which stays on the ledger (the month's budget keeps counting it)."""
    if not _CODE.match(code):
        raise Refused("the reason must be a code: a-z, 0-9 and _, from a letter, at most 48 characters")
    _cents_ok(cents)
    row, _st = _mine(d, job_id, by) if d._daemon_state(job_id).get("state") == STATE else (_row(d, job_id), {})
    if row.get("state") == "failed" and str(row.get("reason") or "").startswith(f"{code}:"):
        raise Already(f"job {job_id} already ended: {code}")
    if not _ours(row):
        raise Refused(f"job {job_id} is {row.get('state')}; only a job the workspace runs is ended")
    run = run_record.block("stop", by="code", code=code, with_release=True)
    fields: dict[str, Any] = {"reason": f"{code}: the firm's workspace could not finish it", "run": run}
    if cents is not None:
        fields.update({"cents": cents, DEBIT_NOW: True})
    d.broker.record(job_id, "failed", fields)
    d._write_state(job_id, state="failed", reason=code, finished_at=d.clock())
    queued = d.queue / f"{job_id}.json"
    if queued.is_file():
        smd_stop.set_aside(d, queued, job_id, f"the firm's workspace ended it ({code})")
    return {"ok": True, "job_id": job_id, "ended": code}


def approved(d: Any, job_id: str) -> int:
    """The pages SMD approved past the allowance for this job (``allowance-approval.json``)."""
    return allowance.approved_pages(d.job_dir(job_id))


def run(d: Any, act: Callable[[Any], Any]) -> int:
    """One act, one line: JSON, or the integer ``approved`` reads."""
    try:
        if d is None:
            raise Refused("this seat has no chronology lane running; nothing was written")
        out = act(d)
    except Already as exc:
        print(json.dumps({"ok": True, "already": True, "why": str(exc)}))
        return ALREADY
    except (Refused, ValueError) as exc:
        print(json.dumps({"ok": False, "error": "refused", "why": str(exc)}))
        return REFUSED
    except (BrokerError, OSError) as exc:
        print(json.dumps({"ok": False, "error": "partway", "why": str(exc)}))
        return PARTWAY
    print(out if isinstance(out, int) else json.dumps(out, default=str))
    return DONE


def _parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="jobs.medchron.workspace_job", description=(__doc__ or "").split("\n\n")[0])
    sub = ap.add_subparsers(dest="verb", required=True)
    verbs = {v: sub.add_parser(v) for v in ("take", "progress", "hold-allowance", "release", "end", "approved")}
    for p in verbs.values():
        p.add_argument("job_id")
        p.add_argument("--by", required=True, help="the workspace (the work runner passes 'workrunner')")
    verbs["progress"].add_argument("marker")
    for v in ("progress", "end"):
        verbs[v].add_argument("--cents", type=int, default=None, help="the job's recorded cost so far, in cents")
    for name in ("pages", "left", "over"):
        verbs["hold-allowance"].add_argument(name, type=int)
    verbs["end"].add_argument("could_not", choices=["could-not"])
    verbs["end"].add_argument("reason")
    return ap


def _act(a: argparse.Namespace) -> Callable[[Any], Any]:
    j, by = a.job_id, a.by.strip()
    return {
        "take": lambda d: take(d, j, by=by),
        "progress": lambda d: progress(d, j, by=by, marker=getattr(a, "marker", ""), cents=getattr(a, "cents", None)),
        "hold-allowance": lambda d: hold_allowance(
            d, j, by=by, pages=getattr(a, "pages", 0), left=getattr(a, "left", 0), over=getattr(a, "over", 0)
        ),
        "release": lambda d: release(d, j, by=by),
        "end": lambda d: end(d, j, by=by, code=getattr(a, "reason", ""), cents=getattr(a, "cents", None)),
        "approved": lambda d: approved(d, j),
    }[a.verb]


def main(argv: list[str] | None = None) -> int:
    a = _parser().parse_args(argv)
    from . import deliver_by_smd

    for k, v in hand_delivery.daemon_env([n for n in deliver_by_smd.ENV if not os.environ.get(n)]).items():
        os.environ[k] = v
    from . import lane as lane_mod

    return run(lane_mod.build(), _act(a))


__all__ = [
    "ALREADY",
    "PREFIX",
    "STATE",
    "WAITING",
    "approved",
    "end",
    "hold_allowance",
    "main",
    "progress",
    "release",
    "take",
]


if __name__ == "__main__":
    sys.exit(main())
