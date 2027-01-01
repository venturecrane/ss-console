"""`tasks lane-proof ...`: SMD's hands on the kind-proof gate, run as root
on the seat (``operator/bin/work-kind-proof.sh`` wraps it from a laptop).

* ``status``     the proven set, the tasks waiting on a proof, recent proof runs.
* ``dry-run ID`` ask the task's kind of work for a proof run of it: a held task, or a
                 FINISHED one whose task dir still keeps its envelope (prove a
                 kind of work on a real past request before the firm next asks);
                 ``--wait`` polls for its result and prints it.
* ``accept ID --evidence vfy_... --by NAME``
                 record the kind of work proven, from that task's latest PASSED proof
                 run, naming the verify id of SMD reading its artifacts. The
                 daemon releases every task waiting on the kind of work on its next tick.
* ``keep ID``     keep a finished task's envelope past its task dir's 72 h, for
                 14 days, so a kind of work still being fixed can be proved on it
                 again (``proof_run.keep``); the request only, never records.
* ``revoke KEY --why ... --by NAME [--taken-by workrunner]``
                 un-prove a kind of work (new tasks of that kind wait again).

A kind of work is opened in one of two ways. This command opens it from a passed proof
run (``accept``); there is deliberately no command that opens one without.
The other way is an authored entry in the seat's ``kind-proofs.yaml``, reviewed
in git and staged by the provisioner, which opens the kind of work on its own say-so,
with no task run on the seat, while the seat holds no runtime ``accept`` or
``revoke`` for that key (``work_kind_proof.load``): SMD's decision recorded in review, for example
for a kind of work whose work SMD reads by hand or whose live record already proves it.
``status`` names each proven kind's source (``authored`` or the runtime event).

Every output line is plain text for a person reading a terminal. File names
and matter text stay on the seat; only kind keys, task ids, counts and paths
are printed.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path
from typing import Any

from . import work_kinds, work_kind_proof, proof_run, seat_layout

DEFAULT_RUN_DIR = seat_layout.TASKS_RUN
#: Each daemon kind's queue under the run dir (the entrypoints' exports).
QUEUES = dict(work_kinds.KIND_QUEUE_DIR)


#: Each daemon kind's task dirs (a finished task's envelope, kept 72 h).
TASKS = dict(work_kinds.KIND_TASKS_DIR)


def _work_kind_of(run_dir: Path, task_id: str, *, finished: bool = False) -> str | None:
    """The kind of work holding the task: queued (waiting), or with ``finished`` a task
    dir that still keeps its envelope (a proactive proof of a real request)."""
    for work_kind, q in QUEUES.items():
        if (run_dir / q / f"{task_id}.json").is_file():
            return work_kind
    if finished:
        for work_kind, j in TASKS.items():
            if (run_dir / j / task_id / "envelope.json").is_file():
                return work_kind
        for work_kind in TASKS:
            if (proof_run.kept_dir(run_dir, work_kind) / f"{task_id}.json").is_file():
                return work_kind
    return None


def _status(run_dir: Path) -> int:
    proofs = work_kind_proof.load(run_dir)
    print("Proven on this seat:")
    for key in sorted(proofs.proven):
        e = proofs.proven[key]
        flag = " (REVOKED in the authored file)" if key in proofs.revoked else ""
        print(f"  {key}: {e.get('source')} {e.get('at') or e.get('proven_at') or ''} {e.get('evidence') or ''}{flag}")
    if not proofs.proven:
        print("  (none)")
    for p in proofs.problems:
        print(f"  PROBLEM: {p}")
    print("Waiting on a proof:")
    held = work_kind_proof.holds(run_dir)
    for h in held:
        queued = _work_kind_of(run_dir, str(h.get("task_id"))) is not None
        since = time.strftime("%Y-%m-%dT%H:%MZ", time.gmtime(float(h.get("held_at") or 0)))
        print(f"  {h.get('task_id')} {h.get('key')} since {since}{'' if queued else ' (no longer queued)'}")
    if not held:
        print("  (none)")
    print("Proof runs on the volume:")
    for r in proof_run.results(run_dir)[-10:]:
        print(f"  {r.get('finished_at')} {r.get('task_id')} {r.get('key')}: {r.get('status')} ({r.get('why') or ''})")
    return 0


def _dry_run(run_dir: Path, task_id: str, wait: float) -> int:
    work_kind = _work_kind_of(run_dir, task_id, finished=True)
    if work_kind is None:
        print(f"no envelope for {task_id}: not queued, not in a task dir (wiped at 72 h), not kept (lane-proof keep)")
        return 2
    marker = proof_run.request(run_dir / QUEUES[work_kind], task_id)
    print(f"proof run requested: {work_kind} task {task_id} ({marker.name}); the kind of work runs it when it is idle")
    deadline = time.time() + wait
    while wait and time.time() < deadline:
        if not marker.exists():
            mine = [r for r in proof_run.results(run_dir) if r.get("task_id") == task_id]
            if mine:
                print(json.dumps(mine[-1], indent=1))
                return 0 if mine[-1].get("status") == "passed" else 1
        time.sleep(15)
    return 0


def _keep(run_dir: Path, task_id: str) -> int:
    for work_kind, j in TASKS.items():
        if (run_dir / j / task_id / "envelope.json").is_file():
            dest = proof_run.keep(run_dir, work_kind, run_dir / j, task_id)
            print(f"{task_id}'s envelope kept for {proof_run.KEPT_DAYS:.0f} days at {dest} ({work_kind} kind of work)")
            return 0
    print(f"no task dir with an envelope for {task_id} (wiped at 72 h, or never finished on this seat)")
    return 2


def _accept(run_dir: Path, task_id: str, evidence: str, by: str) -> int:
    if not work_kind_proof.VERIFY_RE.match(evidence):
        print("--evidence must be the crane_verify id (vfy_...) of reading the proof run's artifacts")
        return 2
    mine = [r for r in proof_run.results(run_dir) if r.get("task_id") == task_id]
    if not mine:
        print(
            f"no proof run of {task_id} on the volume; run `lane-proof dry-run {task_id}` first "
            "(or open the kind of work by an authored entry in the seat's kind-proofs.yaml)"
        )
        return 2
    last = mine[-1]
    if last.get("status") != "passed":
        print(f"the latest proof run of {task_id} did not pass ({last.get('status')}: {last.get('why')}); not accepted")
        return 1
    row = work_kind_proof.append_event(
        run_dir,
        {
            "event": "proven",
            "key": last["key"],
            "task_id": task_id,
            "proof": last.get("path"),
            "evidence": evidence,
            "by": by,
            "cents": last.get("cents"),
        },
    )
    print(f"{row['key']} PROVEN at {row['at']}; every task waiting on it is released on the kind's next tick")
    return 0


def _revoke(run_dir: Path, key: str, why: str, by: str, taken_by: str = "") -> int:
    if not work_kind_proof.KEY_RE.match(key) or not why.strip():
        print("revoke needs a kind key and a reason")
        return 2
    if taken_by and taken_by not in work_kind_proof.TAKERS:
        print(f"--taken-by must be one of {sorted(work_kind_proof.TAKERS)}")
        return 2
    event = {"event": "revoked", "key": key, "why": why.strip()[:300], "by": by}
    # ``--taken-by workrunner``: the workspace in the firm's workspace takes this kind,
    # so a waiting task's page and card say so (``work_kind_proof.closed_note``).
    row = work_kind_proof.append_event(run_dir, {**event, **({"taken_by": taken_by} if taken_by else {})})
    print(f"{key} revoked at {row['at']}; new tasks of that kind wait for a proof again")
    return 0


def run(args: argparse.Namespace) -> int:
    run_dir = Path(args.run_dir)
    if args.action != "status" and not args.target:
        print(f"{args.action} needs a task id or a kind key")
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
    return _revoke(run_dir, args.target, args.why, args.by.strip(), getattr(args, "taken_by", "") or "")


def add(sub: Any) -> None:
    lp = sub.add_parser("lane-proof", help="the lane-proof gate: status, dry-run a held task, accept, revoke")
    lp.add_argument("action", choices=["status", "dry-run", "keep", "accept", "revoke"])
    lp.add_argument("target", nargs="?", default="", help="a task id (dry-run, accept) or a kind key (revoke)")
    lp.add_argument("--run-dir", default=DEFAULT_RUN_DIR)
    lp.add_argument("--wait", type=float, default=0.0, help="dry-run: seconds to wait for the result")
    lp.add_argument("--evidence", default="", help="accept: the crane_verify id of reading the artifacts")
    lp.add_argument("--why", default="", help="revoke: the reason")
    lp.add_argument("--by", default="", help="accept/revoke: who")
    lp.add_argument("--taken-by", default="", help="revoke: who takes this kind now (workrunner)")
    lp.set_defaults(fn=run)


if __name__ == "__main__":  # pragma: no cover
    p = argparse.ArgumentParser(prog="tasks")
    add(p.add_subparsers(dest="cmd", required=True))
    a = p.parse_args()
    sys.exit(a.fn(a))
