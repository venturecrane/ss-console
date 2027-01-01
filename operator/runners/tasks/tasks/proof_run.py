"""The proof run: a held task's twin, run by its own kind of work, stopped before the
write stage (``proof_mode.py``), so SMD can prove a kind of work within hours.

HOW IT IS ASKED FOR. ``tasks lane-proof dry-run <task_id>`` (root, on the
seat) drops ``.prove-<task_id>.json`` into the kind's queue, the same
marker-in-the-queue shape as a resume (``resume.py``: the daemon is the only
process that runs a child in the kind's cgroup). A forged marker buys nothing:
a proof run writes nothing to the firm and proves nothing by itself; a kind of work is
proven only by ``accept``, which is root, on the seat, with SMD's verify id.

HOW IT RUNS. Inside the kind's own thread, from ``claim_next``, only when that
kind of work is idle, so it never competes with a live task for the kind's memory cap.
The twin is the held task's envelope in a separate tree
(``<run_dir>/lane-proofs/<kind>/<attempt>/<task_id>``) driven by a copy of the
kind object whose broker READS through (allowance, month spend) and whose
``record`` writes nothing: the firm's task row never moves, no wake is queued
where the deliver loop looks, and no notice reaches a broker. A kind of work with a
persistent cursor (litigation, negotiation) gets a throwaway COPY of the real
one (``seed_state``): a proof measures what the live task would do from the
state the live task reads. 2026-10-13: the A&P litigation proof ran on an
EMPTY state, read every matter fresh and passed, while the live task on the
same scope held at the gates on the stored seed. The copy is written by the
twin and thrown away with it; nothing is ever copied back.

WHAT COUNTS. ``proof.json`` beside the twin says ``passed`` only when every
verdict the runner wrote is ``dry_run``: the pipeline reached the write stage
with every gate and the pre-delivery review behind it. Anything else is
``failed``, with the runner's own reason. ``passed`` is necessary, not
sufficient: someone reads the artifacts before ``accept`` (an automated green
is not a review; the 2026-10-12 discovery set passed its own gates with a
false declaration in it).

A twin is kept 72 h, like a finished task, then removed: a chronology's data is
a gigabyte and the volume is ten.
"""

from __future__ import annotations

import copy
import json
import logging
import os
import re
import shutil
import time
from pathlib import Path
from typing import Any

from records_contract import both_names

from . import work_kind_proof, proof_mode, verdict as verdict_mod
from .seat_probes import sticky_level

logger = logging.getLogger("tasks.daemon")

MARKER_PREFIX = ".prove-"
PROOFS_DIR = "kind-proofs"
RESULT = "proof.json"
KEEP_HOURS = 72.0
#: Envelopes SMD keeps for a kind of work still being proven (``keep``), under the run
#: dir, root-only: a task dir is wiped 72 h after it ends, and on 2026-10-14 the
#: only composed discovery request on the seat was due to go while its kind of work was
#: still being fixed. The envelope is all a proof run reads (it pulls the
#: matter afresh), so that is all that is kept: the request, never the records.
KEPT_DIR = "proof-envelopes"
KEPT_DAYS = 14.0
_ULID = re.compile(r"^[0-9A-HJKMNP-TV-Z]{26}$")
#: A tick's result that leaves the marker for the next tick (the task did not run).
RETRY_RESULTS = frozenset({"deferred", "waiting", "interrupted"})


class ProofBroker:
    """Reads through to the kind's broker; every ``record`` is kept here and
    written nowhere."""

    def __init__(self, inner: Any) -> None:
        self._inner = inner
        self.records: list[dict[str, Any]] = []

    def record(self, task_id: str, state: str, fields: dict[str, Any]) -> dict[str, Any]:
        self.records.append({"state": state, "fields": fields})
        return {"ok": True, "job": {"id": task_id, "state": state}}

    def __getattr__(self, name: str) -> Any:
        return getattr(self._inner, name)


def proofs_root(run_dir: Path, work_kind: str) -> Path:
    return Path(run_dir) / PROOFS_DIR / work_kind


def twin(d: Any, root: Path) -> Any:
    """A copy of the kind ``d`` whose task dirs live under ``root``, whose broker
    writes nothing, whose child runs in proof mode, and whose heartbeat is
    silent (the real kind's heartbeat file is the real kind's)."""
    cls = type(d)
    sub = type(
        f"Proof{cls.__name__}",
        (cls,),
        {"tasks": property(lambda self: root), "heartbeat": lambda self, **kw: None},
    )
    p = copy.copy(d)
    p.__class__ = sub
    p.broker = ProofBroker(d.broker)
    p.child_env = {**d.child_env, proof_mode.PROOF_ENV: "1"}
    if hasattr(p, "state_dir"):
        p.state_dir = str(seed_state(d, root))
    return p


def seed_state(d: Any, root: Path) -> Path:
    """The twin's state dir: a copy of the kind's real one when it exists
    (made once per attempt, so a resumed proof keeps its own progress), an
    empty dir otherwise. Read from the real dir, written only under ``root``."""
    dest = Path(root) / "state"
    real = Path(d.state_dir) if getattr(d, "state_dir", None) else None
    if dest.exists():
        return dest
    if real is not None and real.is_dir() and real.resolve() != dest.resolve():
        shutil.copytree(real, dest, symlinks=False, ignore_dangling_symlinks=True)
        chown = getattr(d, "_chown_child", None)
        if callable(chown):
            chown(dest)  # the child owns the copy, as it owns its task dir
    return dest


def request(queue: Path, task_id: str) -> Path:
    """The marker the CLI writes. The attempt stamp names the twin's tree."""
    if not _ULID.match(task_id):
        raise ValueError(f"{task_id!r} is not a task id")
    marker = Path(queue) / f"{MARKER_PREFIX}{task_id}.json"
    asked = {"task_id": task_id, "attempt": time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())}
    marker.write_text(json.dumps(both_names.stored(asked)))
    return marker


def _items(raw: list[Any]) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for v in raw:
        if isinstance(v, list):
            out.extend(x for x in v if isinstance(x, dict))
        elif isinstance(v, dict):
            out.append(v)
    return out


def judge(raw: list[Any]) -> tuple[bool, list[dict[str, Any]]]:
    """``passed`` when the runner wrote at least one verdict and every one is
    ``dry_run`` (the chronology, demand and drafting runners say ``outcome``;
    litigation and negotiation say ``verdict``)."""
    items = _items(raw)
    passed = bool(items) and all(str(i.get("outcome") or i.get("verdict") or "") == proof_mode.OUTCOME for i in items)
    return passed, items


def why(passed: bool, items: list[dict[str, Any]]) -> str:
    """The result's ``why``: every verdict's reason, a records proof that would
    end held saying so ("would be held: per_job_cap_usd: ...")."""
    reasons = [
        ((f"would be {i['would_be']}: " if i.get("would_be") else "") + str(i.get("reason") or "")).rstrip(": ")
        for i in items
        if i.get("reason") or i.get("would_be")
    ]
    return "; ".join(reasons)[:500] or ("" if passed else "the runner wrote no dry_run verdict")


def _artifacts(jd: Path) -> list[dict[str, Any]]:
    """What the run PRODUCED (its staged ``out/`` tree, plus a negotiation dry
    run's report), by path under the twin and size. Never the matter's own
    pulled files: on 2026-10-14 a discovery-set proof listed 21 pulled .docx
    from data/raw beside its 3 sets, burying the deliverable. Stays on the seat;
    the laptop wrapper copies it out for reading."""
    out = []
    for p in sorted(jd.rglob("*")):
        if not p.is_file():
            continue
        staged = "out" in p.relative_to(jd).parts and "raw" not in p.relative_to(jd).parts
        if staged or p.name == "dry-run-report.txt":
            out.append({"path": str(p.relative_to(jd)), "bytes": p.stat().st_size})
    return out[:200]


def _spend_cents(items: list[dict[str, Any]]) -> int:
    # A chronology's per-unit ``dollars`` is the TASK's whole spend so far
    # (driver.Budget reads every unit's ledger): taken once, never summed.
    cents = max((int(round(float(i.get("dollars") or 0) * 100)) for i in items), default=0)
    return cents + sum(int(i.get("cents") or 0) for i in items)


def _wipe_old(d: Any, now: float) -> None:
    root = proofs_root(d.run_dir, d.WORK_KIND)
    if root.is_dir():
        for attempt in root.iterdir():
            if attempt.is_dir() and now - attempt.stat().st_mtime > KEEP_HOURS * 3600:
                shutil.rmtree(attempt, ignore_errors=True)
    kept = kept_dir(d.run_dir, d.WORK_KIND)
    if kept.is_dir():
        for env in kept.glob("*.json"):
            if now - env.stat().st_mtime > KEPT_DAYS * 86400:
                env.unlink(missing_ok=True)


def kept_dir(run_dir: Path, work_kind: str) -> Path:
    return Path(run_dir) / KEPT_DIR / work_kind


def keep(run_dir: Path, work_kind: str, task_dir: Path, task_id: str) -> Path:
    """Copy a finished task's envelope where a proof run still finds it after
    the task dir is wiped (``source_envelope``), for ``KEPT_DAYS``. Root-only,
    like the queue it stands in for. Refuses a task with no envelope."""
    if not _ULID.match(task_id):
        raise ValueError(f"{task_id!r} is not a task id")
    src = Path(task_dir) / task_id / "envelope.json"
    if not src.is_file():
        raise FileNotFoundError(f"no envelope in {src.parent}")
    dest_dir = kept_dir(run_dir, work_kind)
    dest_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
    for p in (dest_dir.parent, dest_dir):
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions - 0o700 is owner-only (root): no group, no other; the tightest mode a directory can have and still be used.
        os.chmod(p, 0o700)
    dest = dest_dir / f"{task_id}.json"
    tmp = dest_dir / f".{task_id}.json.tmp"
    shutil.copyfile(src, tmp)
    os.chmod(tmp, 0o600)
    tmp.replace(dest)
    return dest


def run_pending(d: Any) -> bool:
    """Run the oldest proof marker in this kind's queue, if any. True when the
    tick was spent on it (the caller claims nothing this tick)."""
    _wipe_old(d, d.clock())
    if not d.queue.is_dir() or sticky_level(d.sticky_db) == "HARD_STOP":
        return False  # a paused seat runs nothing, a proof included
    markers = sorted(d.queue.glob(f"{MARKER_PREFIX}*.json"))
    if not markers:
        return False
    marker = markers[0]
    try:
        req = both_names.read_json(marker)
        task_id, attempt = str(req["task_id"]), str(req["attempt"])
        if not _ULID.match(task_id) or not re.fullmatch(r"\d{8}T\d{6}Z", attempt):
            raise ValueError("bad marker fields")
    except (OSError, ValueError, KeyError) as exc:
        logger.error("unreadable proof marker %s: %s", marker.name, exc)
        marker.unlink(missing_ok=True)
        return True
    root = proofs_root(d.run_dir, d.WORK_KIND) / attempt
    env = source_envelope(d, task_id)
    if env is not None and not _runs_on_seat(d, env):
        why = "this kind of work has no run of its own on the seat for this task; the firm's workspace does it"
        _finish(root, task_id, d, {"status": "refused", "why": why})
        marker.unlink(missing_ok=True)
        return True
    jd = root / task_id
    if not (jd / "envelope.json").is_file():
        if env is None:
            _finish(root, task_id, d, {"status": "refused", "why": "no envelope for that task in this kind of work"})
            marker.unlink(missing_ok=True)
            return True
        jd.mkdir(parents=True, exist_ok=True, mode=0o700)
        shutil.copyfile(env, jd / "envelope.json")
        _traversable(d, root)
    return _run(d, marker, root, task_id)


def _runs_on_seat(d: Any, env: Path) -> bool:
    """``work_kind_proof.runs_on_seat`` for the envelope a proof would copy: a proof never starts a child whose
    command this build does not have."""
    try:
        doc = both_names.read_json(env)
    except (OSError, ValueError):
        doc = {}
    return work_kind_proof.runs_on_seat(d, doc if isinstance(doc, dict) else {})


def source_envelope(d: Any, task_id: str) -> Path | None:
    """The envelope a proof run copies: the held task's, still in the queue,
    or else a FINISHED task's of this kind of work, still in its task dir (wiped at 72 h).
    The second is how SMD proves a kind of work before the firm next asks for it: a
    real request's own envelope, run again without filing, no ledger row and
    no allowance used (2026-10-13, the lead's proactive-proof ask)."""
    kept = kept_dir(d.run_dir, d.WORK_KIND) / f"{task_id}.json"
    for candidate in (d.queue / f"{task_id}.json", d.task_dir(task_id) / "envelope.json", kept):
        if candidate.is_file():
            return candidate
    return None


def _traversable(d: Any, root: Path) -> None:
    """The tree down to the twin, root-owned and group child EXECUTE-ONLY, the
    modes ``jobs/`` has (entrypoint.sh): the child must reach its own task dir
    and must not list the others. Only where a child uid exists (the seat)."""
    if not d.child_uid:
        return
    import grp

    gid = grp.getgrnam(d.child_uid).gr_gid
    top = Path(d.run_dir) / PROOFS_DIR
    for p in (top, top / d.WORK_KIND, root):
        os.chown(p, 0, gid)
        # nosemgrep: python.lang.security.audit.insecure-file-permissions.insecure-file-permissions - root-owned, group execute-only: the tightest mode that lets the child traverse to its own dir (the tasks/ tree's mode).
        os.chmod(p, 0o710)


def _run(d: Any, marker: Path, root: Path, task_id: str) -> bool:
    p = twin(d, root)
    st = p._daemon_state(task_id)
    if not st.get("claimed"):
        p._write_state(task_id, claimed=True, state="submitted", claimed_at=d.clock(), attempts=0, proof=True)
    logger.info("%s proof run of %s starting in %s", d.WORK_KIND, task_id, root)
    try:
        result = p.run_task(task_id)
    except Exception as exc:  # a proof that cannot start is a failed proof, reported
        logger.exception("%s proof run of %s could not run", d.WORK_KIND, task_id)
        _finish(root, task_id, d, {"status": "failed", "why": f"{type(exc).__name__}: {str(exc)[:300]}"})
        marker.unlink(missing_ok=True)
        return True
    if result in RETRY_RESULTS:
        logger.info("%s proof run of %s: %s; the marker stays for the next tick", d.WORK_KIND, task_id, result)
        return True
    passed, items = judge(verdict_mod.every(root / task_id))
    _finish(
        root,
        task_id,
        d,
        {
            "status": "passed" if passed else "failed",
            "why": why(passed, items),
            "stages": sorted({str(i.get("stage") or "") for i in items}),
            "cents": _spend_cents(items),
            "artifacts": _artifacts(root / task_id),
        },
    )
    marker.unlink(missing_ok=True)
    return True


def _finish(root: Path, task_id: str, d: Any, body: dict[str, Any]) -> None:
    env: dict[str, Any] = {}
    try:
        env = both_names.read_json(root / task_id / "envelope.json")
    except (OSError, ValueError):
        pass
    root.mkdir(parents=True, exist_ok=True)
    doc = {
        "work_kind": d.WORK_KIND,
        "key": work_kind_proof.work_kind_key(d.WORK_KIND, env if isinstance(env, dict) else {}),
        "task_id": task_id,
        "finished_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(d.clock())),
        **body,
    }
    (root / RESULT).write_text(json.dumps(both_names.stored(doc), indent=1), encoding="utf-8")
    logger.warning("%s proof run of %s: %s", d.WORK_KIND, task_id, body.get("status"))


def results(run_dir: Path) -> list[dict[str, Any]]:
    """Every proof result still on the volume, newest last, with its path."""
    out = []
    for p in sorted(Path(run_dir, PROOFS_DIR).glob(f"*/*/{RESULT}")):
        try:
            out.append({**both_names.read_json(p), "path": str(p.parent)})
        except (OSError, ValueError):
            continue
    return sorted(out, key=lambda r: str(r.get("finished_at") or ""))


__all__ = [
    "MARKER_PREFIX",
    "ProofBroker",
    "judge",
    "proofs_root",
    "request",
    "results",
    "run_pending",
    "seed_state",
    "twin",
    "why",
]
