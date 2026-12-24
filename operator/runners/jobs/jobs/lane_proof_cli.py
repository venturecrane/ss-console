"""`jobs lane-proof ...`: SMD's hands on the lane-proof gate, run as root
on the seat (``operator/bin/lane-proof.sh`` wraps it from a laptop).

* ``status``     the proven set, the jobs waiting on a proof, recent proof runs.
* ``dry-run ID`` ask the job's lane for a proof run of it: a held job, or a
                 FINISHED one whose job dir still keeps its envelope (prove a
                 lane on a real past request before the firm next asks);
                 ``--wait`` polls for its result and prints it.
* ``accept ID --evidence vfy_... --by NAME``
                 record the lane proven, from that job's latest PASSED proof
                 run, naming the verify id of SMD reading its artifacts. The
                 daemon releases every job waiting on the lane on its next tick.
* ``keep ID``     keep a finished job's envelope past its job dir's 72 h, for
                 14 days, so a lane still being fixed can be proved on it
                 again (``proof_run.keep``); the request only, never records.
* ``control on|shadow --why ... --by NAME``
                 root's own word on the request control. ``on`` counts only while
                 the authored file says ``request_control: on`` too; ``shadow``
                 ends it.
* ``revoke KEY --why ... --by NAME [--taken-by workrunner]``
                 un-prove a lane (new jobs of that kind wait again).

A lane is opened in one of two ways. This command opens it from a passed proof
run (``accept``); there is deliberately no command that opens one without.
The other way is an authored entry in the seat's ``lane-proofs.yaml``, reviewed
in git and staged by the provisioner, which opens the lane on its own say-so,
with no job run on the seat, while the seat holds no runtime ``accept`` or
``revoke`` for that key (``lane_proof.load``): SMD's decision recorded in review, for example
for a lane whose work SMD reads by hand or whose live record already proves it.
``status`` names each proven lane's source (``authored`` or the runtime event).

Every output line is plain text for a person reading a terminal. File names
and matter text stay on the seat; only lane keys, job ids, counts and paths
are printed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from . import job_lanes, lane_proof, proof_run, run_record, seat_layout

#: Beside the events: the commit at which the firm's workspace said the control is ready there
#: (operator/control/live/ready_seat.py writes it).
CONTROL_WORKSPACE_READY = "control-workspace-ready.json"

DEFAULT_RUN_DIR = seat_layout.JOBS_RUN
#: Each daemon lane's queue under the run dir (the entrypoints' exports).
QUEUES = dict(job_lanes.LANE_QUEUE_DIR)


#: Each daemon lane's job dirs (a finished job's envelope, kept 72 h).
JOBS = dict(job_lanes.LANE_JOBS_DIR)


def _lane_of(run_dir: Path, job_id: str, *, finished: bool = False) -> str | None:
    """The lane holding the job: queued (waiting), or with ``finished`` a job
    dir that still keeps its envelope (a proactive proof of a real request)."""
    for lane, q in QUEUES.items():
        if (run_dir / q / f"{job_id}.json").is_file():
            return lane
    if finished:
        for lane, j in JOBS.items():
            if (run_dir / j / job_id / "envelope.json").is_file():
                return lane
        for lane in JOBS:
            if (proof_run.kept_dir(run_dir, lane) / f"{job_id}.json").is_file():
                return lane
    return None


def _status(run_dir: Path) -> int:
    proofs = lane_proof.load(run_dir)
    print("Proven on this seat:")
    for key in sorted(proofs.proven):
        e = proofs.proven[key]
        flag = " (REVOKED in the authored file)" if key in proofs.revoked else ""
        print(f"  {key}: {e.get('source')} {e.get('at') or e.get('proven_at') or ''} {e.get('evidence') or ''}{flag}")
    if not proofs.proven:
        print("  (none)")
    for p in proofs.problems:
        print(f"  PROBLEM: {p}")
    ceiling, last = _control_says(run_dir)
    print(f"Request control: authored {ceiling}; on the seat {last.get('value') or 'nothing'} {last.get('at') or ''}")
    print("Waiting on a proof:")
    held = lane_proof.holds(run_dir)
    for h in held:
        queued = _lane_of(run_dir, str(h.get("job_id"))) is not None
        since = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(float(h.get("held_at") or 0)))
        print(f"  {h.get('job_id')} {h.get('key')} since {since}{'' if queued else ' (no longer queued)'}")
    if not held:
        print("  (none)")
    print("Proof runs on the volume:")
    for r in proof_run.results(run_dir)[-10:]:
        print(f"  {r.get('finished_at')} {r.get('job_id')} {r.get('key')}: {r.get('status')} ({r.get('why') or ''})")
    return 0


def _dry_run(run_dir: Path, job_id: str, wait: float) -> int:
    lane = _lane_of(run_dir, job_id, finished=True)
    if lane is None:
        print(f"no envelope for {job_id}: not queued, not in a job dir (wiped at 72 h), not kept (lane-proof keep)")
        return 2
    marker = proof_run.request(run_dir / QUEUES[lane], job_id)
    print(f"proof run requested: {lane} job {job_id} ({marker.name}); the lane runs it when it is idle")
    deadline = time.time() + wait
    while wait and time.time() < deadline:
        if not marker.exists():
            mine = [r for r in proof_run.results(run_dir) if r.get("job_id") == job_id]
            if mine:
                print(json.dumps(mine[-1], indent=1))
                return 0 if mine[-1].get("status") == "passed" else 1
        time.sleep(15)
    return 0


def _keep(run_dir: Path, job_id: str) -> int:
    for lane, j in JOBS.items():
        if (run_dir / j / job_id / "envelope.json").is_file():
            dest = proof_run.keep(run_dir, lane, run_dir / j, job_id)
            print(f"{job_id}'s envelope kept for {proof_run.KEPT_DAYS:.0f} days at {dest} ({lane} lane)")
            return 0
    print(f"no job dir with an envelope for {job_id} (wiped at 72 h, or never finished on this seat)")
    return 2


def _accept(run_dir: Path, job_id: str, evidence: str, by: str) -> int:
    if not lane_proof.VERIFY_RE.match(evidence):
        print("--evidence must be the crane_verify id (vfy_...) of reading the proof run's artifacts")
        return 2
    mine = [r for r in proof_run.results(run_dir) if r.get("job_id") == job_id]
    if not mine:
        print(
            f"no proof run of {job_id} on the volume; run `lane-proof dry-run {job_id}` first "
            "(or open the lane by an authored entry in the seat's lane-proofs.yaml)"
        )
        return 2
    last = mine[-1]
    if last.get("status") != "passed":
        print(f"the latest proof run of {job_id} did not pass ({last.get('status')}: {last.get('why')}); not accepted")
        return 1
    row = lane_proof.append_event(
        run_dir,
        {
            "event": "proven",
            "key": last["key"],
            "job_id": job_id,
            "proof": last.get("path"),
            "evidence": evidence,
            "by": by,
            "cents": last.get("cents"),
        },
    )
    print(f"{row['key']} PROVEN at {row['at']}; every job waiting on it is released on the lane's next tick")
    return 0


def _revoke(run_dir: Path, key: str, why: str, by: str, taken_by: str = "") -> int:
    if not lane_proof.KEY_RE.match(key) or not why.strip():
        print("revoke needs a lane key and a reason")
        return 2
    if taken_by and taken_by not in lane_proof.TAKERS:
        print(f"--taken-by must be one of {sorted(lane_proof.TAKERS)}")
        return 2
    event = {"event": "revoked", "key": key, "why": why.strip()[:300], "by": by}
    # ``--taken-by workrunner``: the work runner in the firm's workspace takes this kind,
    # so a waiting job's page and card say so (``lane_proof.closed_note``).
    row = lane_proof.append_event(run_dir, {**event, **({"taken_by": taken_by} if taken_by else {})})
    print(f"{key} revoked at {row['at']}; new jobs of that kind wait for a proof again")
    return 0


def _control_says(run_dir: Path) -> tuple[str, dict[str, Any]]:
    """The authored ceiling, and root's last word on the seat."""
    import yaml

    authored = run_dir / lane_proof.AUTHORED_NAME
    doc = yaml.safe_load(authored.read_text(encoding="utf-8")) if authored.is_file() else {}
    said = [e for e in lane_proof.read_events(run_dir) if e.get("event") == lane_proof.CONTROL_EVENT]
    return str(lane_proof.control_ceiling(doc or {})), said[-1] if said else {}


def _workspace_ready(run_dir: Path, release: str) -> bool:
    """Whether the firm's workspace has said it is ready at this seat's own release."""
    try:
        said = json.loads((run_dir / CONTROL_WORKSPACE_READY).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return False
    return bool(release) and isinstance(said, dict) and said.get("commit") == release


def _release() -> str:
    try:
        return run_record.IMAGE_REF_FILE.read_text(encoding="utf-8").strip()
    except OSError:
        return ""


def _control(run_dir: Path, value: str, why: str, by: str) -> int:
    if value not in ("on", "shadow") or not why.strip():
        print("control needs on or shadow, and --why")
        return 2
    ceiling, _last = _control_says(run_dir)
    if value == "on" and ceiling != "on":
        print(f"refused: the authored file holds this seat at {ceiling}")
        return 1
    if value == "on" and not _workspace_ready(run_dir, _release()):
        print("refused: the firm's workspace has not said CONTROLREADY at this seat's release")
        return 1
    event = {"event": lane_proof.CONTROL_EVENT, "value": value, "why": why.strip()[:300], "by": by}
    row = lane_proof.append_event(run_dir, event)
    print(f"request control: {value} from {row['at']}")
    return 0


def run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    if args.action != "status" and not args.target:
        print(f"{args.action} needs a job id, a lane key, or on|shadow")
        return 2
    if args.action == "status":
        return _status(run_dir)
    if args.action == "dry-run":
        return _dry_run(run_dir, args.target, args.wait)
    if args.action == "keep":
        return _keep(run_dir, args.target)
    if not args.by.strip():
        print("--by is required: who is recording this")
        return 2
    if args.action == "accept":
        return _accept(run_dir, args.target, args.evidence, args.by.strip())
    if args.action == "control":
        return _control(run_dir, args.target, args.why, args.by.strip())
    return _revoke(run_dir, args.target, args.why, args.by.strip(), getattr(args, "taken_by", "") or "")


def add(sub: Any) -> None:
    lp = sub.add_parser("lane-proof", help="the lane-proof gate: status, dry-run a held job, accept, revoke")
    lp.add_argument("action", choices=["status", "dry-run", "keep", "accept", "revoke", "control"])
    lp.add_argument(
        "target", nargs="?", default="", help="a job id (dry-run, accept) a lane key (revoke), or on|shadow (control)"
    )
    lp.add_argument("--run-dir", default=DEFAULT_RUN_DIR)
    lp.add_argument("--wait", type=float, default=0.0, help="dry-run: seconds to wait for the result")
    lp.add_argument("--evidence", default="", help="accept: the crane_verify id of reading the artifacts")
    lp.add_argument("--why", default="", help="revoke, control: the reason")
    lp.add_argument("--by", default="", help="accept/revoke/control: who")
    lp.add_argument("--taken-by", default="", help="revoke: who takes this kind now (workrunner)")
    lp.set_defaults(fn=run)


if __name__ == "__main__":  # pragma: no cover
    p = argparse.ArgumentParser(prog="jobs")
    add(p.add_subparsers(dest="cmd", required=True))
    a = p.parse_args()
    sys.exit(a.fn(a))
