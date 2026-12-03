"""``drafting_job_finish_inputs``, ``drafting_job_finish`` and
``drafting_job_finish_resume``: the broker's half of
the finisher (2026-11-30; the root daemon's half, and why the act exists, are in
``runners/jobs/jobs/drafting/finisher/finish.py``).

Root only: the ops workspace's wrapper calls the seat's socket as uid 0. Both
verbs check what the broker can (the job, its state), then ask the root daemon,
the only process that can read a job dir and the matter, by a marker in the
drafting queue (``.finish-<job>-<key>.json``), and wait for its answer
(``.finished-<job>-<key>.json``): the ``drafting_additions`` split, for the
same reason.

* ``drafting_job_finish_inputs {job_id}``: ``{ok, job_id, kind, request_text,
  asks, base {name, docx_b64}, blocks [{n, text}], sources [{file, text}]}``.
* ``drafting_job_finish {job_id, edits, asks?}``: ``asks`` the email's own
  lines the agent treats as requests, each ``{i, quote}`` (verbatim); accepted
  ``{ok, accepted: true, ...}``; refused ``{ok, accepted: false, reasons
  [{code, edit, detail}]}``; anything else ``{ok: false, error, message}``.
* ``drafting_job_finish_resume {job_id}``: no edits. Finishes a filing in
  flight from the daemon's own record (``finisher/flight.py``): one that sent
  nothing is handed back as it was; one that sent is filed (no file twice),
  recorded and replied to once. The only way past ``finisher_partial``.

The gate, the filing and the reply are the daemon's. A finish answers once per
(job, edits); a wait that ends before the daemon answers says ``finish_pending``
and the same call made again gets the daemon's kept answer. A delivered job's
finish still reaches the daemon, which gives the kept answer of the call that
delivered it, or ``already_delivered``.

No audit row of its own: an accepted finish is recorded by the lane's own
records (DELIVERY_PROVEN, DRAFTING_JOB_DELIVERED, with ``finished_by``).
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from pathlib import Path
from typing import Any

from .drafting_ledger import DraftingLedger

#: The file names ``finisher/serve.py`` reads and writes (a test pins the two together).
MARKER_PREFIX = ".finish-"
ANSWER_PREFIX = ".finished-"
#: Reading the base from the matter takes seconds; filing and reading back two
#: new versions takes minutes (``revise/versions``: up to 16 polls of 15 s).
INPUTS_WAIT_SECONDS = 180.0
FINISH_WAIT_SECONDS = 540.0
POLL_SECONDS = 0.25
#: A finish reaches the daemon from these; a delivered job's reaches it only for a kept answer.
FINISHABLE = ("held", "failed", "delivered")
INPUTS_FROM = ("held", "failed")
MAX_EDITS = 400
MAX_ASKS = 200
#: The ledger states a flight may hold a job in: ``running`` while it files.
RESUMABLE = ("held", "failed", "running")


#: ``drafting/outcome.py``'s code for a finisher filing that sent and did not record.
FINISHER_PARTIAL = "finisher_partial"


def refuse_partial(job_id: str, row: dict[str, Any]) -> None:
    """``drafting_job_resume``'s refusal of a ``finisher_partial`` job: a new
    version is on the matter, and the lane run again would file a second one
    and send a second reply."""
    if str(row.get("reason") or "").startswith(f"{FINISHER_PARTIAL}:"):
        raise ValueError(
            f"job {job_id} has a finisher filing on the matter that is not recorded; "
            "run drafting_job_finish_resume, never drafting_job_resume"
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


def _job(db: DraftingLedger, request: dict[str, Any], states: tuple[str, ...]) -> tuple[str, dict[str, Any] | None]:
    job_id = str(request.get("job_id") or "").strip()
    if not job_id:
        return job_id, _err("bad_request", "job_id is required")
    row = db.read(job_id)
    if row is None:
        return job_id, _err("no_such_job", f"there is no drafting job {job_id}")
    if row["state"] not in states:
        if row["state"] == "delivered":
            return job_id, _err("already_delivered", f"job {job_id} is already delivered; nothing was filed")
        return job_id, _err("not_eligible", f"job {job_id} is {row['state']}; only a held or failed job is finished")
    return job_id, None


def inputs(db: DraftingLedger, request: dict[str, Any], *, wait: float = INPUTS_WAIT_SECONDS) -> dict[str, Any]:
    job_id, bad = _job(db, request, INPUTS_FROM)
    if bad is not None:
        return bad
    key = hashlib.sha256(f"{job_id}\ninputs\n{time.time_ns()}".encode("utf-8")).hexdigest()[:32]
    got = ask_daemon(db.queue_dir, job_id, key, {"op": "inputs", "job_id": job_id, "key": key}, wait)
    return got if got is not None else _err("inputs_pending", "the daemon did not answer in time; call again")


def finish(db: DraftingLedger, request: dict[str, Any], *, wait: float = FINISH_WAIT_SECONDS) -> dict[str, Any]:
    job_id, bad = _job(db, request, FINISHABLE)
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
        return _err("finish_pending", "the daemon is still filing or checking; call again with the same edits")
    return got


def resume(db: DraftingLedger, request: dict[str, Any], *, wait: float = FINISH_WAIT_SECONDS) -> dict[str, Any]:
    """Finish a filing in flight from the daemon's record; the daemon answers
    ``no_flight`` when there is none."""
    job_id, bad = _job(db, request, RESUMABLE)
    if bad is not None:
        return bad
    key = hashlib.sha256(f"{job_id}\nresume\n{time.time_ns()}".encode("utf-8")).hexdigest()[:32]
    got = ask_daemon(db.queue_dir, job_id, key, {"op": "resume", "job_id": job_id, "key": key}, wait)
    if got is None:
        return _err("finish_pending", "the daemon is still filing; call drafting_job_finish_resume again")
    return got


VERBS = ("drafting_job_finish_inputs", "drafting_job_finish", "drafting_job_finish_resume")


def handle(verbs: Any, action: str, request: dict[str, Any]) -> dict[str, Any]:
    """The two verbs on the broker's drafting ledger. A test may shorten the
    waits on the verbs object (``finish_inputs_wait``, ``finish_wait``)."""
    if action == "drafting_job_finish_inputs":
        return inputs(verbs._db, request, wait=getattr(verbs, "finish_inputs_wait", INPUTS_WAIT_SECONDS))
    if action == "drafting_job_finish_resume":
        return resume(verbs._db, request, wait=getattr(verbs, "finish_wait", FINISH_WAIT_SECONDS))
    return finish(verbs._db, request, wait=getattr(verbs, "finish_wait", FINISH_WAIT_SECONDS))


def take_finished_by(state: str, fields: dict[str, Any]) -> dict[str, str]:
    """Who finished a delivered job, taken out of the ledger fields for its audit
    row only: ``{"finished_by": "operator"}`` when the finisher filed it, and
    ``{"by": "smd:<who>"}`` when a person at SMD filed it by hand
    (``deliver_by_smd --by``)."""
    by = fields.pop("finished_by", None)
    who = fields.pop("by", None)
    out = {"finished_by": "operator"} if state == "delivered" and by == "operator" else {}
    if state == "delivered" and isinstance(who, str) and _SMD_WHO.fullmatch(who):
        out["by"] = who
    return out


def who(request: dict[str, Any], what: str) -> str:
    """The person a root act names (``by``), or ValueError: a step SMD took is
    never recorded as the attorney's request, or as nobody's (2026-12-02)."""
    by = str(request.get("by") or "").strip()
    if not by:
        raise ValueError(f"{what} requires by: who at SMD took this step")
    return by[:120]


def smd_started(request: dict[str, Any], revise_of: str, peer_uid: int | None, released: bool) -> str:
    """``smd:<who>`` for root's ``revise_of`` (SMD's redo of a delivered draft),
    "" for the attorney's own request (and the broker's release of one that waited)."""
    if not revise_of or peer_uid != 0 or released:
        return ""
    return f"smd:{who(request, 'drafting_job_submit with revise_of')}"


#: ``smd:`` and a short name or address, nothing else (the audit row carries no text).
_SMD_WHO = re.compile(r"smd:[\w.@+-][\w .@+-]{0,119}")


__all__ = [
    "VERBS",
    "handle",
    "take_finished_by",
    "smd_started",
    "who",
    "ANSWER_PREFIX",
    "FINISH_WAIT_SECONDS",
    "INPUTS_WAIT_SECONDS",
    "MARKER_PREFIX",
    "finish",
    "inputs",
    "FINISHER_PARTIAL",
    "key_of",
    "refuse_partial",
    "resume",
]
