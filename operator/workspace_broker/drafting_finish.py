"""``drafting_job_finish_inputs`` and ``drafting_job_finish``: the broker's half of
the finisher (2026-11-30; the root daemon's half, and why the act exists, are in
``runners/jobs/jobs/drafting/finisher/finish.py``).

Root only: the ops workspace's wrapper calls the seat's socket as uid 0. Both
verbs check what the broker can (the job exists), then ask the root daemon,
the only process that can read a job dir and the matter, by a marker in the
drafting queue (``.finish-<job>-<key>.json``), and wait for its answer
(``.finished-<job>-<key>.json``): the ``drafting_additions`` split, for the
same reason.

* ``drafting_job_finish_inputs {job_id}``: ``{ok, job_id, kind, request_text,
  asks, base {name, docx_b64}, blocks [{n, text}], sources [{file, text}]}``.
* ``drafting_job_finish {job_id, edits, asks?}``: ``asks`` the email's own
  lines the agent treats as requests, each ``{i, quote}`` (verbatim); accepted
  ``{ok, accepted: true, outcome: "handed_back", job_id}``: the edits were
  handed back to the revise lane, which files and replies on its next run;
  refused ``{ok, accepted: false, reasons [{code, edit, detail}]}``; anything
  else ``{ok: false, error, message}``.

The gate and the hand-back are the daemon's; the filing and the reply are the
lane's own stages (2026-12-01: the finisher files nothing). A finish answers
once per (job, edits); a wait that ends before the daemon answers says
``finish_pending`` and the same call made again gets the daemon's kept answer.
Every state reaches the daemon (2026-12-01): a job handed back answers its kept
answer whatever its ledger says now (running, delivered, held again), so an ops
settle never reads a job the lane has as not eligible; the daemon refuses the rest.

No audit row of its own: the lane's own records (DELIVERY_PROVEN with review
``handoff_check``, DRAFTING_JOB_DELIVERED) record the delivery.
"""

from __future__ import annotations

import hashlib
import json
import time
from pathlib import Path
from typing import Any

from .drafting_ledger import DraftingLedger

#: The file names ``finisher/serve.py`` reads and writes (a test pins the two together).
MARKER_PREFIX = ".finish-"
ANSWER_PREFIX = ".finished-"
#: Reading the base from the matter takes seconds; a finish reads the file
#: again and asks the reader, a model call.
INPUTS_WAIT_SECONDS = 180.0
FINISH_WAIT_SECONDS = 540.0
POLL_SECONDS = 0.25
MAX_EDITS = 400
MAX_ASKS = 200


#: LEGACY reason codes of the finisher that filed (removed 2026-12-01). A job whose ledger row
#: carries one may have a version on the matter that is not recorded; the lane run again would file
#: a second one and send a second reply. Remove ``refuse_partial`` and this tuple when no seat's
#: ledger holds a job with either reason (probe each seat's drafting ledger for the two prefixes).
LEGACY_REASONS = ("finisher_partial", "finisher_unfiled")


def refuse_partial(job_id: str, row: dict[str, Any]) -> None:
    """``drafting_job_resume``'s refusal of a job the old finisher left (``LEGACY_REASONS``):
    finished by hand, never by the lane."""
    reason = str(row.get("reason") or "")
    if any(reason.startswith(f"{code}:") for code in LEGACY_REASONS):
        raise ValueError(
            f"job {job_id} was left by the old finisher ({reason.split(':', 1)[0]}); a version may be on the "
            "matter unrecorded: read the matter and finish or record it by hand, never drafting_job_resume"
        )


def key_of(job_id: str, edits: Any, asks: Any = None) -> str:
    """``finisher/finish.key_of``'s twin (a test pins them together)."""
    sub = edits if asks is None else {"asks": asks, "rows": edits}
    blob = json.dumps(sub, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(f"{job_id}\n{blob}".encode("utf-8")).hexdigest()[:32]


def _err(error: str, message: str) -> dict[str, Any]:
    return {"ok": False, "error": error, "message": message}


def ask_daemon(queue: Path, job_id: str, key: str, marker: dict[str, Any], wait: float) -> dict[str, Any] | None:
    """Drop the marker and wait for the daemon's answer; None when none came in time.
    The marker is left for the daemon either way: its answer is kept and given again."""
    queue.mkdir(parents=True, exist_ok=True)
    path = queue / f"{MARKER_PREFIX}{job_id}-{key}.json"
    reply = queue / f"{ANSWER_PREFIX}{job_id}-{key}.json"
    reply.unlink(missing_ok=True)
    tmp = queue / f".tmp-{path.name}"
    tmp.write_text(json.dumps(marker), encoding="utf-8")
    tmp.chmod(0o640)
    tmp.replace(path)
    end = time.monotonic() + wait
    while True:
        try:
            out = json.loads(reply.read_text(encoding="utf-8"))
        except (FileNotFoundError, ValueError):
            out = None
        if isinstance(out, dict):
            reply.unlink(missing_ok=True)
            return out
        if time.monotonic() >= end:
            return None
        time.sleep(POLL_SECONDS)


def _job(db: DraftingLedger, request: dict[str, Any]) -> tuple[str, dict[str, Any] | None]:
    """The job, if the ledger has it. Its state is the daemon's to judge, in
    every state: a job handed back answers its kept answer while the lane
    runs it, after it delivers and after it holds it again (``handback.kept``),
    and ``finish._row`` refuses every other job not held or failed."""
    job_id = str(request.get("job_id") or "").strip()
    if not job_id:
        return job_id, _err("bad_request", "job_id is required")
    if db.read(job_id) is None:
        return job_id, _err("no_such_job", f"there is no drafting job {job_id}")
    return job_id, None


def inputs(db: DraftingLedger, request: dict[str, Any], *, wait: float = INPUTS_WAIT_SECONDS) -> dict[str, Any]:
    job_id, bad = _job(db, request)
    if bad is not None:
        return bad
    key = hashlib.sha256(f"{job_id}\ninputs\n{time.time_ns()}".encode("utf-8")).hexdigest()[:32]
    got = ask_daemon(db.queue_dir, job_id, key, {"op": "inputs", "job_id": job_id, "key": key}, wait)
    return got if got is not None else _err("inputs_pending", "the daemon did not answer in time; call again")


def finish(db: DraftingLedger, request: dict[str, Any], *, wait: float = FINISH_WAIT_SECONDS) -> dict[str, Any]:
    job_id, bad = _job(db, request)
    if bad is not None:
        return bad
    edits = request.get("edits")
    if not isinstance(edits, list) or not edits or len(edits) > MAX_EDITS:
        return _err("bad_request", f"edits is a list of 1 to {MAX_EDITS} rows")
    asks = request.get("asks")
    if asks is not None and (not isinstance(asks, list) or len(asks) > MAX_ASKS):
        return _err("bad_request", f"asks is a list of at most {MAX_ASKS} {{i, quote}} objects")
    key = key_of(job_id, edits, asks)
    marker = {"op": "finish", "job_id": job_id, "key": key, "edits": edits}
    if asks is not None:
        marker["asks"] = asks
    got = ask_daemon(db.queue_dir, job_id, key, marker, wait)
    if got is None:
        return _err("finish_pending", "the daemon is still checking; call again with the same edits")
    return got


VERBS = ("drafting_job_finish_inputs", "drafting_job_finish")


def handle(verbs: Any, action: str, request: dict[str, Any]) -> dict[str, Any]:
    """The two verbs on the broker's drafting ledger. A test may shorten the
    waits on the verbs object (``finish_inputs_wait``, ``finish_wait``)."""
    if action == "drafting_job_finish_inputs":
        return inputs(verbs._db, request, wait=getattr(verbs, "finish_inputs_wait", INPUTS_WAIT_SECONDS))
    return finish(verbs._db, request, wait=getattr(verbs, "finish_wait", FINISH_WAIT_SECONDS))


def take_finished_by(state: str, fields: dict[str, Any]) -> dict[str, str]:
    """Who finished a delivered job, taken out of the ledger fields for its audit
    row only: ``{"finished_by": "operator"}`` when the lane delivered a revision
    the finisher handed back (``drafting_lane._report``)."""
    by = fields.pop("finished_by", None)
    return {"finished_by": "operator"} if state == "delivered" and by == "operator" else {}


__all__ = [
    "VERBS",
    "handle",
    "take_finished_by",
    "ANSWER_PREFIX",
    "FINISH_WAIT_SECONDS",
    "INPUTS_WAIT_SECONDS",
    "MARKER_PREFIX",
    "finish",
    "inputs",
    "key_of",
    "LEGACY_REASONS",
    "refuse_partial",
]
